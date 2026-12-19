import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Gauge,
  Layers,
  Plug,
  Plus,
  Sparkles,
  SquarePlus,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  cancelActiveJob,
  clearActivityError,
  formatElapsed,
  formatProgressPercent,
  getActivity,
  mediaUrl,
  normalizeProgressSectionEtas,
  normalizeProgressSections,
  pipelineProgress,
  setActivityError,
  subscribeActivity,
  type AccessStatus,
  type AmbientAudioSource,
  type AmbientAudioSourceOption,
  type AudioOption,
  type Niche,
  type ProgressSectionEtas,
  type ProgressSections,
  type ResearchPreview,
  type RunPayload,
  type SceneOption,
  type ThumbOption,
  type YouTubePrepare,
  type YouTubePublishResult,
} from "./api";
import { canCommitPromptBlurSave } from "./promptSaveGuard";
import { formatPublishStatus, youtubeStatusLine } from "./publishStatus";

const DEFAULT_AMBIENT_AUDIO_SOURCE: AmbientAudioSource = "ffmpeg_piano";

const AMBIENT_SOURCE_FALLBACK: AmbientAudioSourceOption[] = [
  {
    id: "ffmpeg_piano",
    label: "Klavier-Ambiente",
    available: true,
  },
  {
    id: "seedance_clip",
    label: "Seedance-Clip (Video-Tonspur)",
    available: true,
  },
  {
    id: "higgsfield_seed_audio",
    label: "Higgsfield Seed Audio",
    available: false,
  },
];

function normalizeAmbientSource(
  value: string | null | undefined,
): AmbientAudioSource {
  if (
    value === "seedance_clip" ||
    value === "higgsfield_seed_audio" ||
    value === "ffmpeg_piano"
  ) {
    return value;
  }
  return DEFAULT_AMBIENT_AUDIO_SOURCE;
}


function PromptReviewPanel({
  review,
}: {
  review:
    | {
        ok?: boolean;
        passed?: boolean;
        verdict?: string;
        notes?: string[];
        error?: string | null;
      }
    | null
    | undefined;
}) {
  if (!review) return null;
  const notes = Array.isArray(review.notes) ? review.notes.filter(Boolean) : [];
  const hasContent =
    Boolean(review.verdict) ||
    notes.length > 0 ||
    Boolean(review.error) ||
    review.ok === true ||
    review.passed === true ||
    review.passed === false;
  if (!hasContent) return null;
  const passed = review.passed === true && review.ok !== false;
  return (
    <div
      className={
        passed
          ? "space-y-2 rounded-md border border-mist/20 bg-panel/40 p-4 text-sm text-mist"
          : "space-y-2 rounded-md border border-ember/35 bg-ember/10 p-4 text-sm text-mist"
      }
      data-testid="prompt-review"
      role="status"
    >
      <p className="text-xs uppercase tracking-[0.18em] text-ash">
        Prompt-Kontrolle (KI)
      </p>
      <p className="font-medium text-mist">
        {passed ? "Bestanden" : "Bemerkungen"}
        {review.verdict ? ` — ${review.verdict}` : ""}
      </p>
      {notes.length > 0 ? (
        <ul className="list-disc space-y-1 pl-5 text-ash">
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}
      {review.error ? (
        <p className="text-xs text-ember">{review.error}</p>
      ) : null}
      <p className="text-xs text-ash/80">
        Nur Kontrollblick — Prompts werden nicht automatisch geändert.
      </p>
    </div>
  );
}

function ambientSourceBlurb(source: AmbientAudioSource): string {
  if (source === "seedance_clip") {
    return "Umgebungston aus dem Seedance-Video (plus Musiksample).";
  }
  if (source === "higgsfield_seed_audio") {
    return "Umgebungston über Higgsfield Seed Audio.";
  }
  return "Umgebungston = Klavier-Ambiente.";
}
import { ActivityLog } from "./chrome/ActivityLog";
import { CollapsibleCard } from "./chrome/CollapsibleCard";
import { JobProgressPanel } from "./JobProgress";
import {
  AUTO_RESUME_PREFERRED_RUN,
  SKIP_PREFERRED_RESUME_KEY,
  WIZARD_RUN_FIELDS,
  WIZARD_STAGES,
  WIZARD_STEP_MAX,
  WIZARD_STEP_MIN,
  panelCanNext,
  stepUnlockedByConfig,
  wizardGet,
  wizardGetBool,
  wizardGetString,
} from "./wizardConfig";
import { ActiveWizardPanel } from "./wizard/ActiveWizardPanel";

/** Sleep/ambient topic chips for step 1 — fill „Dein Thema“. */
const TOPIC_SUGGESTIONS = [
  "Warum das Meer nachts leuchtet",
  "Regen auf dem Dach bei Sturm",
  "Tiefsee-Glühen",
] as const;

function clampWizardStep(raw: unknown): number {
  const n = Math.floor(Number(raw));
  if (!Number.isFinite(n)) return WIZARD_STEP_MIN;
  return Math.min(WIZARD_STEP_MAX, Math.max(WIZARD_STEP_MIN, n));
}

/** Seedance / draft gate: raw loop must exist after scene pick. */
function runHasLoop(run: RunPayload | null | undefined): boolean {
  if (!run) return false;
  if (run.status?.has_loop) return true;
  if (run.urls?.loop) return true;
  if (run.assets?.loop) return true;
  return false;
}

/** Stepper unlock — gates from config/wizard.json. */
function stepUnlocked(stepId: number, run: RunPayload | null): boolean {
  return stepUnlockedByConfig(stepId, run);
}

/** Clamp resume/nav target to the furthest unlocked step. */
function clampToUnlockedStep(
  wanted: number,
  run: RunPayload | null,
): number {
  const target = clampWizardStep(wanted);
  for (let s = target; s >= 1; s -= 1) {
    if (stepUnlocked(s, run)) return s;
  }
  return 1;
}

function nicheIdFromRun(run: RunPayload): string | null {
  const w = (run.wizard ?? {}) as Record<string, unknown>;
  const fromWizard = wizardGetString(w, "nicheId").trim();
  if (fromWizard) return fromWizard;
  const niche = (run.niche ?? {}) as Record<string, unknown>;
  const matched = String(niche[WIZARD_RUN_FIELDS.matchedNicheId] || "").trim();
  if (matched) return matched;
  const recommended = String(
    niche[WIZARD_RUN_FIELDS.recommendedNicheId] || "",
  ).trim();
  return recommended || null;
}

/** Format YouTube contentDetails.duration (ISO-8601 PT…) for the list. */
function formatYtDuration(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const m = /^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/i.exec(iso.trim());
  if (!m) return iso;
  const h = Number(m[1] || 0);
  const min = Number(m[2] || 0);
  const s = Number(m[3] || 0);
  if (h > 0) {
    return `${h}:${String(min).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${min}:${String(s).padStart(2, "0")}`;
}

/** Map mix gain_db (−∞…0) to HTMLMediaElement.volume (0…1). */
function dbToLinearVolume(db: number): number {
  if (!Number.isFinite(db)) return 1;
  if (db <= -60) return 0;
  return Math.min(1, Math.max(0, Math.pow(10, db / 20)));
}

/** Map backend draft/Seedance errors to a clear German line for creators. */
function friendlyDraftError(raw: string): string {
  const msg = raw.trim();
  if (
    /raw\/loop\.mp4|Video-Loop|Videoloop|Seedance-Videoloop fehlt/i.test(msg)
  ) {
    return (
      "Seedance-Videoclip fehlt — oft MCP-Timeout oder Higgsfield nicht verbunden. " +
      "Unter Verbindungen MCP autorisieren, dann „Umgebungston erzeugen“ erneut — " +
      "oder Testmodus mit Beispielclip."
    );
  }
  if (/MCP-Job .+ Timeout|MCP-Timeout|mcp_inbox/i.test(msg)) {
    return (
      "Seedance per MCP abgelaufen (Timeout/Inbox). " +
      "Higgsfield-MCP verbinden oder Inbox-Result ablegen."
    );
  }
  return msg.replace(/^Audio ok,\s*/i, "");
}

/** Human labels for audio option rows coming from the API. */
function audioOptionLabel(opt: { label?: string; kind?: string }): string {
  const raw = (opt.label || "").trim();
  if (/piano-layer|klavier-layer/i.test(raw) || raw === "Klavier-Layer") {
    return raw.replace(/Piano-Layer|Klavier-Layer/gi, "Klavier-Ambiente");
  }
  if (opt.kind === "music" && /unter Ambient/i.test(raw)) {
    return "Klavier-Ambiente";
  }
  return raw || (opt.kind === "music" ? "Klavier-Ambiente" : "Audio");
}

/** <audio> whose volume tracks a live gain_db (preview only; mix still uses API). */
function LiveGainAudio({
  src,
  gainDb,
  className = "mt-3 w-full",
  showLoopToggle = true,
}: {
  src: string;
  gainDb: number;
  className?: string;
  /** Toggle seamless-ish loop so the end→start join is audible. */
  showLoopToggle?: boolean;
}) {
  const ref = useRef<HTMLAudioElement | null>(null);
  const [loopOn, setLoopOn] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.volume = dbToLinearVolume(gainDb);
    el.loop = loopOn;
  }, [gainDb, src, loopOn]);
  return (
    <div className={className}>
      <audio
        ref={ref}
        className="w-full"
        controls
        preload="metadata"
        src={src}
        loop={loopOn}
        onLoadedMetadata={(e) => {
          e.currentTarget.volume = dbToLinearVolume(gainDb);
          e.currentTarget.loop = loopOn;
        }}
        onPlay={(e) => {
          e.currentTarget.volume = dbToLinearVolume(gainDb);
          e.currentTarget.loop = loopOn;
        }}
        onEnded={(e) => {
          // Hard fallback if loop attr races: jump to start immediately.
          if (!loopOn) return;
          const el = e.currentTarget;
          el.currentTime = 0;
          void el.play().catch(() => undefined);
        }}
      />
      {showLoopToggle ? (
        <button
          type="button"
          className={
            loopOn
              ? "mt-2 rounded-md border border-ember/50 bg-ember/15 px-3 py-1.5 text-xs text-mist"
              : "mt-2 rounded-md border border-mist/25 px-3 py-1.5 text-xs text-ash hover:border-mist/40"
          }
          aria-pressed={loopOn}
          onClick={() => {
            setLoopOn((v) => {
              const next = !v;
              const el = ref.current;
              if (el) {
                el.loop = next;
                if (next && el.paused) {
                  void el.play().catch(() => undefined);
                }
              }
              return next;
            });
          }}
        >
          {loopOn
            ? "Wiederholen an — Naht Ende→Anfang hörbar"
            : "Wiederholen — Loop-Naht prüfen"}
        </button>
      ) : null}
    </div>
  );
}

function finalizeModeLabel(mode: string): string {
  if (mode === "higgsfield_same_draft") {
    return "natives Higgsfield-Finalize (braucht Open-API Key + ALLOW_HTTP)";
  }
  if (mode === "local_ffmpeg_1080p") {
    return "lokaler FFmpeg-Upscale (explizites Opt-in)";
  }
  const raw = mode.trim();
  return raw ? `${raw} · Unbekannt` : "Unbekannt";
}

export default function App() {
  const activity = useSyncExternalStore(subscribeActivity, getActivity, getActivity);
  const [step, setStep] = useState(1);
  const [topic, setTopic] = useState("");
  const [look, setLook] = useState("");
  const [minutes, setMinutes] = useState<number | null>(null);
  const [niches, setNiches] = useState<Niche[]>([]);
  const [nichesLiveMeta, setNichesLiveMeta] = useState<{
    ok?: boolean;
    live?: boolean;
    quota_exhausted?: boolean;
    error_message?: string | null;
    scored_count?: number;
  } | null>(null);
  const [selectedNicheId, setSelectedNicheId] = useState<string | null>(null);
  const [showCustomNicheForm, setShowCustomNicheForm] = useState(false);
  const [customNicheLabel, setCustomNicheLabel] = useState("");
  const [customNicheLook, setCustomNicheLook] = useState("");
  const [customNicheId, setCustomNicheId] = useState("");
  const [customNicheKeywords, setCustomNicheKeywords] = useState("");
  const [customNicheNotes, setCustomNicheNotes] = useState("");
  const [topicPreview, setTopicPreview] = useState<ResearchPreview | null>(
    null,
  );
  const [ytQuota, setYtQuota] = useState<{
    status: string;
    exhausted: boolean;
    available: boolean;
    message: string;
    key_configured?: boolean;
    used_units?: number;
    limit?: number;
    remaining_units?: number;
    call_count?: number;
    search_cost_units?: number;
    day_pacific?: string;
  } | null>(null);
  const [topicAccepted, setTopicAccepted] = useState(false);
  const [run, setRun] = useState<RunPayload | null>(null);
  const runIdRef = useRef<string | null>(null);
  runIdRef.current = run?.run_id ?? null;
  const [localError, setLocalError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number | null>(null);
  const [jobProgressStep, setJobProgressStep] = useState<string | null>(null);
  const [jobProgressSections, setJobProgressSections] =
    useState<ProgressSections | null>(null);
  const [jobProgressSectionEtas, setJobProgressSectionEtas] =
    useState<ProgressSectionEtas | null>(null);
  /** Server ETA remaining (seconds); UI counts down between polls. */
  const [jobEtaSeconds, setJobEtaSeconds] = useState<number | null>(null);
  const [jobEtaSyncedAt, setJobEtaSyncedAt] = useState<number | null>(null);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobStartedAt, setJobStartedAt] = useState<number | null>(null);
  /** AbortController for the active Langvideo job poll — button can stop it. */
  const jobPollAbortRef = useRef<AbortController | null>(null);
  /** Immediate UI label — set with flushSync on click, before any await. */
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  /** Bust browser cache for scene cards after Szenenbilder erzeugen. */
  const [sceneMediaBust, setSceneMediaBust] = useState(() => Date.now());
  /**
   * Prompt textarea blur → PUT: abort/epoch so a job (e.g. regenerate) cannot
   * be overwritten by a stale blur that fired just before the click, or by a
   * late PUT response after the job refreshed prompts.
   */
  const busyRef = useRef(false);
  const promptPutAbortRef = useRef<AbortController | null>(null);
  const promptPutEpochRef = useRef(0);

  const busy = Boolean(pendingAction) || activity.busy || jobBusy;
  busyRef.current = busy;

  // Live Restzeit: count down from last server eta between polls.
  const [etaTick, setEtaTick] = useState(() => Date.now());
  useEffect(() => {
    if (!busy) return;
    const id = window.setInterval(() => setEtaTick(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [busy]);
  useEffect(() => {
    if (activity.busy && typeof activity.etaSeconds === "number") {
      setJobEtaSeconds(activity.etaSeconds);
      setJobEtaSyncedAt(Date.now());
    } else if (!jobBusy) {
      setJobEtaSeconds(null);
      setJobEtaSyncedAt(null);
    }
  }, [activity.etaSeconds, activity.busy, jobBusy]);
  const displayEtaSeconds = (() => {
    if (!busy) return null;
    if (typeof jobEtaSeconds !== "number" || !Number.isFinite(jobEtaSeconds)) {
      return null;
    }
    if (jobEtaSyncedAt == null) return jobEtaSeconds;
    const drifted = (etaTick - jobEtaSyncedAt) / 1000;
    return Math.max(0, jobEtaSeconds - drifted);
  })();

  const syncJobEta = (job: {
    eta_seconds?: number | null;
    elapsed_seconds?: number | null;
  }) => {
    if (typeof job.eta_seconds === "number") {
      setJobEtaSeconds(job.eta_seconds);
      setJobEtaSyncedAt(Date.now());
    }
  };

  const invalidatePromptPuts = () => {
    promptPutEpochRef.current += 1;
    promptPutAbortRef.current?.abort();
    promptPutAbortRef.current = null;
  };
  const error = localError || activity.lastError;
  const errorStep = activity.lastErrorStep;
  const errorElapsedMs = activity.lastErrorElapsedMs;
  const statusLabel =
    pendingAction ||
    (jobBusy
      ? jobProgressStep ||
        (jobStatus ? `Langvideo… (${jobStatus})` : "Langvideo…")
      : null) ||
    activity.progressStep ||
    activity.label;
  const [output, setOutput] = useState<{
    title: string;
    description: string;
    files: { name: string; size: number; url: string; is_sample?: boolean }[];
    note: string;
    is_sample?: boolean;
    thumbnail_options?: ThumbOption[];
    thumbnail_selected?: string | null;
  } | null>(null);
  const [musicGainDb, setMusicGainDb] = useState<number | null>(null);
  const [ambientAudioSource, setAmbientAudioSource] =
    useState<AmbientAudioSource>(DEFAULT_AMBIENT_AUDIO_SOURCE);
  const [ambientSourceOptions, setAmbientSourceOptions] = useState<
    AmbientAudioSourceOption[]
  >(AMBIENT_SOURCE_FALLBACK);
  const [access, setAccess] = useState<AccessStatus | null>(null);
  const [testMode, setTestMode] = useState(false);
  const [mainPanel, setMainPanel] = useState<"pipeline" | "connections">(
    "pipeline",
  );
  const [servicesOpen, setServicesOpen] = useState(false);
  const [ytQuotaDismissed, setYtQuotaDismissed] = useState(false);
  const [ytOAuth, setYtOAuth] = useState<{
    configured: boolean;
    authorized: boolean;
    redirect_uri: string;
    setup_help?: string | null;
  } | null>(null);
  const [hfOAuth, setHfOAuth] = useState<{
    configured: boolean;
    authorized: boolean;
    access_token_valid?: boolean;
    redirect_uri: string;
    setup_help?: string | null;
  } | null>(null);
  const [ytSetupOpen, setYtSetupOpen] = useState(false);
  const [ytPrivacy, setYtPrivacy] = useState<"private" | "unlisted" | "public">(
    "private",
  );
  const [ytResult, setYtResult] = useState<YouTubePublishResult | null>(null);
  const [ytPrepare, setYtPrepare] = useState<YouTubePrepare | null>(null);
  const [ytTitle, setYtTitle] = useState("");
  const [ytDescription, setYtDescription] = useState("");
  const [ytTags, setYtTags] = useState("");
  const [ytAllowLowQuality, setYtAllowLowQuality] = useState(false);
  const [ytPublishApproved, setYtPublishApproved] = useState(false);
  const [priorRuns, setPriorRuns] = useState<
    {
      run_id: string;
      topic: string;
      stage: string;
      updated_at: string;
      step?: number;
      full_job_status?: string | null;
      has_scene?: boolean;
      has_loop?: boolean;
      has_music?: boolean;
      has_thumbnail?: boolean;
      has_full?: boolean;
    }[]
  >([]);
  const [reuseFromRunId, setReuseFromRunId] = useState<string | null>(null);
  const [publishPlatforms, setPublishPlatforms] = useState<
    {
      target: string;
      label: string;
      approved: boolean;
      publish_status: string;
      external_id?: string | null;
      external_url?: string | null;
      error?: { code?: string; message?: string } | null;
      configured: boolean;
      authorized: boolean;
    }[]
  >([]);

  useEffect(() => {
    api
      .health()
      .then((h) => {
        if (typeof h.full_minutes_default === "number") {
          setMinutes(h.full_minutes_default);
        }
        if (h.access) setAccess(h.access);
        const opts = h.ambient_audio_sources?.options;
        if (Array.isArray(opts) && opts.length > 0) {
          setAmbientSourceOptions(opts);
        }
        // Selected source comes from the run; only keep DEFAULT until resume/create.
      })
      .catch((e: Error) => setLocalError(e.message));
    api.access().then(setAccess).catch(() => {
      /* health may already carry access */
    });
    api
      .listRuns()
      .then((res) => setPriorRuns(res.runs ?? []))
      .catch(() => setPriorRuns([]));
  }, []);

  // Nischen für Schritt 1 (Karten) + Schritt 2 (Auswahl anzeigen)
  useEffect(() => {
    if (niches.length > 0) return;
    api
      .listNiches({ live: false, force: false })
      .then((res) => {
        setNiches(res.niches ?? []);
        setNichesLiveMeta(res.live_scores ?? null);
      })
      .catch((e: Error) => {
        setNiches([]);
        setNichesLiveMeta({
          ok: false,
          error_message:
            e.message ||
            "Nischen konnten nicht geladen werden (API erreichbar?).",
        });
      });
  }, [niches.length]);

  // Quota-Schätzung im Recherche-Schritt (kein search.list)
  useEffect(() => {
    if (step !== 2) return;
    void api.youtubeQuota().then(setYtQuota).catch(() => setYtQuota(null));
  }, [step]);

  const hydrateFromRun = (
    latest: RunPayload,
    opts: { jumpToRunStep: boolean },
  ) => {
    const w = (latest.wizard ?? {}) as Record<string, unknown>;
    const root = latest as unknown as Record<string, unknown>;
    const topicVal = String(root[WIZARD_RUN_FIELDS.topic] || "");
    const lookRoot = String(root[WIZARD_RUN_FIELDS.look] || "");
    setRun(latest);
    setTopic(topicVal);
    setLook(lookRoot || wizardGetString(w, "look"));
    const minutesVal = root[WIZARD_RUN_FIELDS.durationMinutes];
    if (typeof minutesVal === "number") setMinutes(minutesVal);
    setSelectedNicheId(nicheIdFromRun(latest));
    setTopicAccepted(Boolean(topicVal.trim()));
    setTopicPreview(null);
    if (opts.jumpToRunStep) {
      const stepRaw = wizardGet(w, "step");
      setStep(
        clampToUnlockedStep(
          typeof stepRaw === "number" ? stepRaw : WIZARD_STEP_MIN,
          latest,
        ),
      );
    }
    const gain = wizardGet(w, "musicGainDb");
    if (typeof gain === "number") setMusicGainDb(gain);
    setAmbientAudioSource(
      normalizeAmbientSource(wizardGetString(w, "ambientAudioSource")),
    );
  };

  const syncRunQuery = (runId: string | null) => {
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    if (runId) url.searchParams.set("run", runId);
    else url.searchParams.delete("run");
    window.history.replaceState({}, "", url.pathname + url.search + url.hash);
  };

  /** Load an existing run by id and jump to its saved wizard step (no page reload). */
  const openRunById = (runId: string) =>
    wrap(async () => {
      try {
        sessionStorage.removeItem(SKIP_PREFERRED_RESUME_KEY);
      } catch {
        /* ignore */
      }
      const latest = await api.getRun(runId);
      const w = (latest.wizard ?? {}) as Record<string, unknown>;
      const stepRaw = wizardGet(w, "step");
      const resumeStep = clampToUnlockedStep(
        typeof stepRaw === "number" ? stepRaw : WIZARD_STEP_MIN,
        latest,
      );
      hydrateFromRun(latest, { jumpToRunStep: true });
      syncRunQuery(latest.run_id);
      setMainPanel("pipeline");

      const fullJob = wizardGetString(w, "fullJobId");
      if (!fullJob || resumeStep < 6) return;
      const job = await api.job(fullJob);
      if (job.status !== "queued" && job.status !== "running") return;
      setJobId(job.id);
      setJobStatus(job.status);
      setJobBusy(true);
      setJobStartedAt((prev) => prev ?? Date.now());
      const pct =
        typeof job.progress_percent === "number"
          ? job.progress_percent
          : typeof job.progress === "number"
            ? job.progress
            : 60;
      setJobProgress(pct);
      setJobProgressStep(
        job.progress_step || job.step || "Langvideo-Mix läuft",
      );
      setJobProgressSections(
        normalizeProgressSections(job.progress_sections),
      );
      setJobProgressSectionEtas(
        normalizeProgressSectionEtas(job.progress_section_etas),
      );
    }, `Run ${runId} fortsetzen…`);

  /** Explicit preferred resume — not used on cold load unless AUTO_RESUME_PREFERRED_RUN. */
  const resumePreferredRun = () =>
    api
      .preferredRun()
      .then((latest) => openRunById(latest.run_id))
      .catch(() => {
        clearActivityError();
      });

  // Deep-link: ?run=<run_id> opens that run at its saved step (no data wipe).
  useEffect(() => {
    if (typeof window === "undefined") return;
    const id = new URLSearchParams(window.location.search).get("run")?.trim();
    if (!id) return;
    void openRunById(id);
    // Cold load only
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount once
  }, []);

  // Opt-in preferred resume (default off in wizardConfig).
  useEffect(() => {
    if (!AUTO_RESUME_PREFERRED_RUN) return;
    if (typeof window !== "undefined") {
      const fromQuery = new URLSearchParams(window.location.search)
        .get("run")
        ?.trim();
      if (fromQuery) return; // ?run= wins over preferred
    }
    const skipResume =
      typeof sessionStorage !== "undefined" &&
      sessionStorage.getItem(SKIP_PREFERRED_RESUME_KEY) === "1";
    if (skipResume) return;
    void resumePreferredRun();
    // Cold load only
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount once
  }, []);

  const clearForNewRun = () => {
    try {
      sessionStorage.setItem(SKIP_PREFERRED_RESUME_KEY, "1");
    } catch {
      /* private mode / unavailable */
    }
    setRun(null);
    syncRunQuery(null);
    setStep(WIZARD_STEP_MIN);
    setTopic("");
    setLook("");
    setSelectedNicheId(null);
    setTopicAccepted(false);
    setTopicPreview(null);
    setReuseFromRunId(null);
    setJobId(null);
    setJobStatus(null);
    setJobBusy(false);
    setJobProgress(null);
    setJobProgressStep(null);
    setJobProgressSections(null);
    setJobProgressSectionEtas(null);
    setJobEtaSeconds(null);
    setJobEtaSyncedAt(null);
    setJobStartedAt(null);
    setLocalError(null);
    clearActivityError();
    setMainPanel("pipeline");
  };

  const goToStep = (id: number) => {
    if (busy) return;
    if (!stepUnlocked(id, run)) return;
    setStep(id);
    if (!run) {
      // No silent preferred resume — Neuer Run is default.
      setLocalError("Kein aktiver Run — zuerst Schritt 1 starten (Neuer Run).");
    }
  };

  // After step change the panel swaps in place — browser keeps the old scrollY
  // (e.g. "Weiter zu Szenen" from the bottom of research). Scroll to top.
  // Scroll root is document.scrollingElement (html) — no overflow:auto wizard wrapper.
  // index.css sets html{scroll-behavior:smooth}, so scrollTo({behavior:"auto"}) still
  // animates and gets cancelled mid-page when the panel height swaps. Force instant.
  useEffect(() => {
    const root = (document.scrollingElement ??
      document.documentElement) as HTMLElement;
    const html = document.documentElement;
    const prevBehavior = html.style.scrollBehavior;
    html.style.scrollBehavior = "auto";
    (document.activeElement as HTMLElement | null)?.blur?.();
    const jump = () => {
      root.scrollTop = 0;
      root.scrollLeft = 0;
      window.scrollTo(0, 0);
    };
    jump();
    requestAnimationFrame(() => {
      jump();
      html.style.scrollBehavior = prevBehavior;
    });
  }, [step]);

  useEffect(() => {
    if (!jobId) return;
    const ac = new AbortController();
    jobPollAbortRef.current = ac;
    let cancelled = false;
    let timeoutId: number | null = null;
    let transientFails = 0;
    setJobBusy(true);
    setJobStartedAt((prev) => prev ?? Date.now());

    const clearPollTimeout = () => {
      if (timeoutId != null) {
        window.clearTimeout(timeoutId);
        timeoutId = null;
      }
    };

    const schedule = () => {
      clearPollTimeout();
      timeoutId = window.setTimeout(() => {
        timeoutId = null;
        void tick();
      }, 2000);
    };

    const stopPoll = () => {
      setJobBusy(false);
      setJobId(null);
      setJobStartedAt(null);
    };

    const tick = async () => {
      if (cancelled || ac.signal.aborted) return;
      try {
        const job = await api.job(jobId, { signal: ac.signal });
        if (cancelled || ac.signal.aborted) return;
        transientFails = 0;
        setJobStatus(job.status);
        const pct =
          typeof job.progress_percent === "number"
            ? job.progress_percent
            : typeof job.progress === "number"
              ? job.progress
              : null;
        if (pct != null) setJobProgress(Math.max(0, Math.min(100, pct)));
        const stepLabel = job.progress_step || job.step || null;
        if (stepLabel) setJobProgressStep(stepLabel);
        const sections = normalizeProgressSections(job.progress_sections);
        if (sections) setJobProgressSections(sections);
        setJobProgressSectionEtas(
          normalizeProgressSectionEtas(job.progress_section_etas),
        );
        syncJobEta(job);
        if (job.status === "completed") {
          setJobProgress(100);
          setJobProgressStep(stepLabel || "Langvideo fertig");
          setJobEtaSeconds(0);
          setJobEtaSyncedAt(Date.now());
          setJobProgressSections(
            sections ?? {
              warteschlange: 100,
              upload: 100,
              metadaten: 100,
            },
          );
          setJobProgressSectionEtas(
            normalizeProgressSectionEtas(job.progress_section_etas) ?? {
              warteschlange: { eta_seconds: 0, elapsed_seconds: null },
              upload: { eta_seconds: 0, elapsed_seconds: null },
              metadaten: { eta_seconds: 0, elapsed_seconds: null },
            },
          );
          const rid = runIdRef.current;
          if (!rid) {
            stopPoll();
            return;
          }
          const fresh = await api.getRun(rid, { quiet: true });
          if (cancelled || ac.signal.aborted) return;
          const out = await api.output(fresh.run_id, false, { quiet: true });
          if (cancelled || ac.signal.aborted) return;
          setRun(fresh);
          setOutput(out);
          setStep(WIZARD_STEP_MAX);
          stopPoll();
          return;
        }
        if (job.status === "failed") {
          const failStep =
            job.progress_step || job.step || "Langvideo fehlgeschlagen";
          setJobProgressStep(failStep);
          const msg = job.error ?? "Langvideo fehlgeschlagen";
          setLocalError(msg);
          setActivityError(msg, failStep);
          stopPoll();
          return;
        }
        schedule();
      } catch (e) {
        if (cancelled || ac.signal.aborted) return;
        const msg = e instanceof Error ? e.message : String(e);
        if (
          (e instanceof DOMException && e.name === "AbortError") ||
          (e instanceof Error && e.name === "AbortError") ||
          /aborted|abgebrochen/i.test(msg)
        ) {
          return;
        }
        const blip =
          msg.includes("Failed to fetch") ||
          msg.includes("Keine Verbindung") ||
          msg.includes("NetworkError") ||
          msg.includes("Load failed");
        if (blip && transientFails < 20) {
          transientFails += 1;
          schedule();
          return;
        }
        setLocalError(msg);
        stopPoll();
      }
    };
    void tick();
    return () => {
      cancelled = true;
      clearPollTimeout();
      ac.abort();
      if (jobPollAbortRef.current === ac) jobPollAbortRef.current = null;
    };
  }, [jobId]);

  const abortFullJobPoll = () => {
    const id = jobId;
    if (id) {
      void api.cancelJob(id).catch(() => undefined);
    }
    jobPollAbortRef.current?.abort();
    jobPollAbortRef.current = null;
    setJobBusy(false);
    setJobId(null);
    setJobStatus(null);
    setJobStartedAt(null);
    setJobProgressStep("Abgebrochen");
    setJobProgressSections(null);
    setJobProgressSectionEtas(null);
    setJobEtaSeconds(null);
    setJobEtaSyncedAt(null);
  };

  const abortPipelineJob = () => {
    void cancelActiveJob().catch(() => undefined);
  };

  // Resume Langvideo progress if the run already has a full_job_id
  useEffect(() => {
    if (step !== 6 || !run?.run_id) return;
    const existing = run.wizard?.full_job_id;
    if (!existing || jobId) return;
    let cancelled = false;
    void api
      .job(existing)
      .then((job) => {
        if (cancelled) return;
        if (job.status === "queued" || job.status === "running") {
          setJobId(job.id);
          setJobStatus(job.status);
          setJobBusy(true);
          setJobStartedAt((prev) => prev ?? Date.now());
          const pct =
            typeof job.progress_percent === "number"
              ? job.progress_percent
              : typeof job.progress === "number"
                ? job.progress
                : 60;
          setJobProgress(pct);
          setJobProgressStep(
            job.progress_step || job.step || "Langvideo-Mix läuft",
          );
          setJobProgressSections(
            normalizeProgressSections(job.progress_sections),
          );
          setJobProgressSectionEtas(
            normalizeProgressSectionEtas(job.progress_section_etas),
          );
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [step, run?.run_id, run?.wizard?.full_job_id, jobId]);

  // Step 7: load export + OAuth status (OAuth panel is always shown; output may be gated)
  useEffect(() => {
    if (step !== 7 || !run?.run_id) return;
    let cancelled = false;
    void api
      .youtubeOAuthStatus()
      .then((s) => {
        if (!cancelled) setYtOAuth(s);
      })
      .catch(() => {
        /* optional */
      });
    void api
      .youtubePrepare(run.run_id, ytAllowLowQuality)
      .then((prep) => {
        if (cancelled) return;
        setYtPrepare(prep);
        if (prep.oauth) setYtOAuth(prep.oauth);
        setYtTitle(prep.title || "");
        setYtDescription(prep.description || "");
        setYtTags((prep.tags || []).join(", "));
      })
      .catch(() => {
        /* prepare optional until run has assets */
      });
    if (run.wizard?.is_sample_run && !run.wizard?.allow_sample_export) {
      return () => {
        cancelled = true;
      };
    }
    void api
      .output(run.run_id, Boolean(run.wizard?.allow_sample_export))
      .then((out) => {
        if (!cancelled) setOutput(out);
      })
      .catch((e: Error) => {
        if (!cancelled) setLocalError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [
    step,
    run?.run_id,
    run?.wizard?.allow_sample_export,
    run?.wizard?.is_sample_run,
    ytAllowLowQuality,
  ]);

  useEffect(() => {
    setYtPublishApproved(Boolean(run?.wizard?.youtube_publish_approved));
  }, [run?.run_id, run?.wizard?.youtube_publish_approved]);

  useEffect(() => {
    if (step !== 7 || !run?.run_id) return;
    let cancelled = false;
    void api
      .publishStatus(run.run_id)
      .then((s) => {
        if (!cancelled) setPublishPlatforms(s.platforms ?? []);
      })
      .catch(() => {
        /* optional */
      });
    return () => {
      cancelled = true;
    };
  }, [step, run?.run_id, ytResult?.video_id]);

  useEffect(() => {
    const onMsg = (ev: MessageEvent) => {
      if (ev.data?.type === "loop-youtube-oauth" && ev.data?.ok) {
        void api
          .youtubeOAuthStatus()
          .then(setYtOAuth)
          .catch(() => undefined);
      }
      if (ev.data?.type === "loop-higgsfield-mcp-oauth" && ev.data?.ok) {
        void api
          .higgsfieldOAuthStatus()
          .then(setHfOAuth)
          .catch(() => undefined);
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, []);

  // After Google redirects back via callback → /?youtube_oauth=ok
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("youtube_oauth") !== "ok") return;
    void api
      .youtubeOAuthStatus()
      .then((s) => {
        setYtOAuth(s);
        if (s.authorized) setLocalError(null);
      })
      .catch(() => undefined)
      .finally(() => {
        params.delete("youtube_oauth");
        const next = `${window.location.pathname}${
          params.toString() ? `?${params}` : ""
        }${window.location.hash}`;
        window.history.replaceState({}, "", next);
      });
  }, []);

  // After Higgsfield MCP OAuth callback → /?higgsfield_oauth=ok
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("higgsfield_oauth") !== "ok") return;
    setMainPanel("connections");
    void api
      .higgsfieldOAuthStatus()
      .then((s) => {
        setHfOAuth(s);
        if (s.authorized) setLocalError(null);
      })
      .catch(() => undefined)
      .finally(() => {
        params.delete("higgsfield_oauth");
        const next = `${window.location.pathname}${
          params.toString() ? `?${params}` : ""
        }${window.location.hash}`;
        window.history.replaceState({}, "", next);
      });
  }, []);

  // Connections panel: always refresh both OAuth statuses when opened
  useEffect(() => {
    if (mainPanel !== "connections") return;
    let cancelled = false;
    void api
      .youtubeOAuthStatus()
      .then((s) => {
        if (!cancelled) setYtOAuth(s);
      })
      .catch(() => undefined);
    void api
      .higgsfieldOAuthStatus()
      .then((s) => {
        if (!cancelled) setHfOAuth(s);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [mainPanel]);

  const connectYouTube = () =>
    wrap(async () => {
      const status = await api.youtubeOAuthStatus();
      setYtOAuth(status);
      if (!status.configured) {
        setYtSetupOpen(true);
        setLocalError(
          "YouTube-OAuth nicht konfiguriert — Client-ID/Secret in .env setzen.",
        );
        return;
      }
      const start = await api.youtubeOAuthStart();
      if (!start.ok || !start.auth_url) {
        setYtSetupOpen(true);
        setLocalError(
          start.error || start.setup_help || "OAuth-Start fehlgeschlagen",
        );
        return;
      }
      // Normal tab (no window features) so login is not a popup
      const tab = window.open(start.auth_url, "_blank");
      if (!tab) {
        window.location.assign(start.auth_url);
      }
    }, "YouTube autorisieren…");

  const connectHiggsfield = () =>
    wrap(async () => {
      const status = await api.higgsfieldOAuthStatus();
      setHfOAuth(status);
      const start = await api.higgsfieldOAuthStart();
      if (!start.ok || !start.auth_url) {
        setLocalError(
          start.error ||
            start.setup_help ||
            "Higgsfield-OAuth-Start fehlgeschlagen",
        );
        return;
      }
      const tab = window.open(start.auth_url, "_blank");
      if (!tab) {
        window.location.assign(start.auth_url);
      }
    }, "Higgsfield autorisieren…");

  const publishToYouTube = () =>
    wrap(async () => {
      if (!run) return;
      if (!ytPublishApproved) {
        setLocalError(
          "Zuerst Upload freigeben (Ja) — ohne Freigabe kein YouTube-Upload.",
        );
        return;
      }
      const status = await api.youtubeOAuthStatus();
      setYtOAuth(status);
      if (!status.configured) {
        setYtSetupOpen(true);
        setLocalError(
          "YouTube-OAuth nicht konfiguriert — Setup-Hinweis unten öffnen.",
        );
        return;
      }
      if (!status.authorized) {
        setLocalError(
          "Zuerst „Mit YouTube verbinden“ — dann erneut veröffentlichen.",
        );
        return;
      }
      const tags = ytTags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const res = await api.youtubePublish(run.run_id, {
        privacy_status: ytPrivacy,
        title: ytTitle.trim() || output?.title?.trim() || undefined,
        description:
          ytDescription.trim() || output?.description?.trim() || undefined,
        tags,
        allow_low_quality: ytAllowLowQuality,
        confirmed: true,
      });
      if (res.run) setRun(res.run);
      if (res.youtube) {
        setYtResult(res.youtube);
        if (res.youtube.thumbnail_set === false && res.youtube.thumbnail_error) {
          setLocalError(
            `Upload ok, Titelbild fehlgeschlagen: ${res.youtube.thumbnail_error}`,
          );
        } else {
          setLocalError(null);
        }
      } else {
        setLocalError(null);
      }
    }, "Auf YouTube hochladen…");

  const milestones = useMemo(
    () => pipelineProgress(run, step),
    [run, step],
  );

  const wizardBag = (run?.wizard ?? {}) as Record<string, unknown>;
  const sceneOptions: SceneOption[] =
    (wizardGet(wizardBag, "sceneOptions") as SceneOption[] | undefined) ?? [];
  const audioOptions: AudioOption[] =
    (wizardGet(wizardBag, "audioOptions") as AudioOption[] | undefined) ?? [];
  const thumbOptions: ThumbOption[] =
    (wizardGet(wizardBag, "thumbnailOptions") as ThumbOption[] | undefined) ??
    output?.thumbnail_options ??
    [];
  const selectedThumbId =
    (wizardGet(wizardBag, "thumbnailSelected") as string | undefined) ??
    output?.thumbnail_selected ??
    null;
  const selectedThumb =
    thumbOptions.find((opt) => opt.id === selectedThumbId) ?? null;
  const youtubeThumbSrc = selectedThumb
    ? mediaUrl(selectedThumb.url, selectedThumb.cache_bust)
    : mediaUrl(
        ytPrepare?.thumbnail_url ?? run?.urls?.thumbnail,
        selectedThumbId ?? sceneMediaBust,
      );

  const hasLoop = runHasLoop(run);

  const canNext = useMemo(
    () => panelCanNext(step, run),
    [run, step],
  );

  async function wrap(fn: () => Promise<void>, label: string) {
    // Paint spinner/label BEFORE the long API call (HF can take minutes).
    // Also drop in-flight / deferred prompt PUTs (blur fires before click).
    flushSync(() => {
      invalidatePromptPuts();
      setPendingAction(label);
      setLocalError(null);
      clearActivityError();
    });
    try {
      await fn();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      const aborted =
        (e instanceof DOMException && e.name === "AbortError") ||
        (e instanceof Error && e.name === "AbortError") ||
        /aborted|abgebrochen/i.test(msg);
      if (!aborted) {
        const step =
          e && typeof e === "object" && "step" in e
            ? String((e as { step?: unknown }).step ?? label)
            : label;
        setLocalError(msg);
        setActivityError(msg, step);
      }
    } finally {
      setPendingAction(null);
    }
  }

  /** Blur-save prompts: defer so button click can set busy first; skip/abort while jobs run. */
  const savePromptsFromBlur = (snapshot: {
    runId: string;
    scene?: string;
    seedance?: string;
    thumbnail?: string;
  }) => {
    if (busyRef.current) return;
    const epoch = promptPutEpochRef.current;
    window.setTimeout(() => {
      if (
        !canCommitPromptBlurSave({
          busy: busyRef.current,
          scheduledEpoch: epoch,
          currentEpoch: promptPutEpochRef.current,
        })
      ) {
        return;
      }
      promptPutAbortRef.current?.abort();
      const ac = new AbortController();
      promptPutAbortRef.current = ac;
      void api
        .updatePrompts(
          snapshot.runId,
          {
            scene: snapshot.scene,
            seedance: snapshot.seedance,
            thumbnail: snapshot.thumbnail,
          },
          { signal: ac.signal },
        )
        .then((updated) => {
          if (ac.signal.aborted) return;
          if (
            !canCommitPromptBlurSave({
              busy: busyRef.current,
              scheduledEpoch: epoch,
              currentEpoch: promptPutEpochRef.current,
            })
          ) {
            return;
          }
          setRun(updated);
        })
        .catch((e) => {
          const aborted =
            (e instanceof DOMException && e.name === "AbortError") ||
            (e instanceof Error && e.name === "AbortError") ||
            /aborted|abgebrochen/i.test(
              e instanceof Error ? e.message : String(e),
            );
          if (aborted) return;
          // request() already painted activity error for non-abort failures
        });
    }, 0);
  };

  function dismissError() {
    setLocalError(null);
    clearActivityError();
  }

  const startRun = (opts?: { topicOverride?: string }) =>
    wrap(async () => {
      const duration = minutes ?? 60;
      const topicValue = (opts?.topicOverride ?? topic).trim();
      if (!selectedNicheId) {
        throw new Error("Zuerst eine Nische wählen.");
      }
      if (!topicValue) {
        throw new Error("Zuerst Thema eingeben und nehmen.");
      }
      const niche =
        niches.find((n) => n.id === selectedNicheId) ?? null;
      const lookValue =
        look.trim() ||
        niche?.default_look ||
        "cinematic sleep ambient, soft night light";
      if (niche?.default_look && !look.trim()) {
        setLook(niche.default_look);
      }
      // Nischen-Match ist informativ — blockiert den Run-Start nicht mehr.
      const created = await api.createRun({
        topic: topicValue,
        look: lookValue,
        minutes: duration,
        niche_id: selectedNicheId,
        // Live-Recherche optional; bei vorhandenem Preview Cache nicht nochmal ziehen
        skip_research: Boolean(topicPreview),
        allow_niche_warning: true,
        reuse_assets_from: reuseFromRunId
          ? `runs/${reuseFromRunId}`
          : undefined,
      });
      try {
        sessionStorage.removeItem(SKIP_PREFERRED_RESUME_KEY);
      } catch {
        /* ignore */
      }
      setRun(created);
      setReuseFromRunId(null);
      setStep(2);
      void api
        .listRuns()
        .then((res) => setPriorRuns(res.runs ?? []))
        .catch(() => undefined);
    }, "POST /api/runs — Run anlegen");

  const genScenes = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateScenes(run.run_id, {
        test_mode: testMode,
        force: true,
      });
      setSceneMediaBust(Date.now());
      setRun(updated);
    }, testMode
      ? "POST …/scenes/generate — Beispielbilder"
      : "POST …/scenes/generate — Higgsfield Szenen ×3");

  const regenPrompts = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.regeneratePrompts(run.run_id);
      // Drop any PUT that raced the job; then paint disk-fresh prompts.
      invalidatePromptPuts();
      const fresh = await api.getRun(run.run_id);
      setRun(fresh.run_id ? fresh : updated);
    }, "POST …/prompts/regenerate — OpenRouter");

  const pickScene = (id: string) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.selectScene(run.run_id, id);
      setRun(updated);
    }, "POST …/scenes/select — Szene speichern");

  const genLoop = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateLoop(run.run_id);
      setSceneMediaBust(Date.now());
      setRun(updated);
    }, "POST …/loop/generate — Seedance → raw/loop.mp4");

  const pickAmbientSource = (source: AmbientAudioSource) =>
    wrap(async () => {
      if (!run) return;
      setAmbientAudioSource(source);
      const updated = await api.setAmbientAudioSource(run.run_id, source);
      setRun(updated);
      setAmbientAudioSource(
        normalizeAmbientSource(updated.wizard?.ambient_audio_source ?? source),
      );
    }, "POST …/audio/source — Tonquelle speichern");

  const genAudio = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateAudio(run.run_id, {
        ambient_source: ambientAudioSource,
      });
      setRun(updated);
      setAmbientAudioSource(
        normalizeAmbientSource(updated.wizard?.ambient_audio_source),
      );
      const gain = (updated.wizard as { music_gain_db?: number }).music_gain_db;
      if (typeof gain === "number") setMusicGainDb(gain);
      else {
        const musicOpt = (updated.wizard.audio_options ?? []).find(
          (o) => o.kind === "music" && typeof o.gain_db === "number",
        );
        if (musicOpt && typeof musicOpt.gain_db === "number") {
          setMusicGainDb(musicOpt.gain_db);
        }
      }
    }, "POST …/audio/generate — Umgebungston");

  const decideAudio = (approved: boolean) =>
    wrap(async () => {
      if (!run) return;
      try {
        const updated = await api.approveAudio(
          run.run_id,
          approved,
          musicGainDb ?? undefined,
        );
        setRun(updated);
        if (!approved) {
          setLocalError("Audio abgelehnt — Schritt bleibt offen.");
          return;
        }
        if (updated.urls.draft || updated.urls.preview) setStep(5);
      } catch (e) {
        const raw = e instanceof Error ? e.message : String(e);
        throw new Error(friendlyDraftError(raw));
      }
    }, approved
      ? "POST …/audio/approve — ffmpeg draft_30s"
      : "POST …/audio/approve — ablehnen");

  const makePreview = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.draft(run.run_id);
      setRun(updated);
    }, "POST …/draft — ffmpeg Kurzvorschau");

  const decidePreview = (approved: boolean) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.approvePreview(run.run_id, approved);
      setRun(updated);
      if (!approved) {
        setLocalError("Kurzvorschau abgelehnt — Schritt bleibt offen.");
        return;
      }
      setStep(6);
    }, approved
      ? "POST …/preview/approve — freigeben"
      : "POST …/preview/approve — ablehnen");

  const makeFinalLoop = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.finalLoop(run.run_id);
      setRun(updated);
    }, "POST …/final-loop — ffmpeg 1080p");

  const decideFinalLoop = (approved: boolean) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.approveFinalLoop(run.run_id, approved);
      setRun(updated);
      if (!approved)
        setLocalError("1080p-Clip abgelehnt — Schritt bleibt offen.");
    }, approved
      ? "POST …/final-loop/approve — freigeben"
      : "POST …/final-loop/approve — ablehnen");

  const startFull = () =>
    wrap(async () => {
      if (!run) return;
      const res = await api.full(run.run_id);
      setRun(res.run);
      setJobId(res.job.id);
      setJobStatus(res.job.status);
      setJobBusy(true);
      setJobStartedAt(Date.now());
      const pct =
        typeof res.job.progress_percent === "number"
          ? res.job.progress_percent
          : typeof res.job.progress === "number"
            ? res.job.progress
            : 60;
      setJobProgress(pct);
      setJobProgressStep(
        res.job.progress_step || "POST …/full — ffmpeg build_full",
      );
      setJobProgressSections(
        normalizeProgressSections(res.job.progress_sections),
      );
      setJobProgressSectionEtas(
        normalizeProgressSectionEtas(res.job.progress_section_etas),
      );
    }, "POST …/full — Langvideo (ffmpeg build_full)");

  const pickThumb = (id: string) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.selectThumbnail(run.run_id, id);
      setRun(updated);
      try {
        const prep = await api.youtubePrepare(run.run_id, ytAllowLowQuality);
        setYtPrepare(prep);
      } catch {
        /* preview refresh optional */
      }
    }, "POST …/thumbnails/select — Titelbild");

  const genThumbs = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateThumbnails(run.run_id);
      setRun(updated);
      setStep(WIZARD_STEP_MAX);
      try {
        const prep = await api.youtubePrepare(run.run_id, ytAllowLowQuality);
        setYtPrepare(prep);
      } catch {
        /* preview refresh optional */
      }
    }, "POST …/thumbnails/generate — Titelbild");

  const uploadOwn = (kind: "scene" | "loop" | "music" | "thumbnail" | "sfx") => {
    if (!run) {
      setLocalError("Zuerst Run starten oder einen vorhandenen fortsetzen.");
      return;
    }
    const input = document.createElement("input");
    input.type = "file";
    input.accept =
      kind === "loop"
        ? "video/mp4,video/webm,video/quicktime"
        : kind === "music" || kind === "sfx"
          ? "audio/*,.wav,.mp3,.m4a"
          : "image/png,image/jpeg,image/webp";
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return;
      void wrap(async () => {
        const updated = await api.uploadAsset(run.run_id, kind, file);
        setRun(updated);
        if (kind === "thumbnail") setStep(WIZARD_STEP_MAX);
      }, `Upload ${kind}…`);
    };
    input.click();
  };

  const ytQuotaFresh =
    Boolean(access?.youtube_api && access.youtube_api.ok === false) &&
    Number(access?.youtube_api?.http_status) === 429 &&
    !ytQuotaDismissed;

  return (
    <div
      className={`studio-shell ${busy ? "app-job-focus" : ""}`}
    >
      {busy ? <div className="progress-bar" aria-hidden><i /></div> : null}
      <header className="border-b border-mist/15 bg-panel/40">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-3 px-4 py-3 md:px-4 lg:px-6">
          <div className="min-w-0">
            <button
              type="button"
              data-testid="nav-pipeline"
              disabled={busy}
              onClick={() => setMainPanel("pipeline")}
              className="text-left disabled:opacity-40"
            >
              <p className="font-heading text-sm font-semibold tracking-tight md:text-base">
                Loop{" "}
                <span className="ml-1 align-middle rounded-full bg-panel px-2 py-0.5 text-[10px] font-medium text-ash ring-1 ring-mist/15">
                  Live
                </span>
              </p>
            </button>
            {busy && statusLabel ? (
              <p className="mt-1 truncate text-xs text-ash">
                Fokus: <span className="text-mist">{statusLabel}</span>
              </p>
            ) : (
              <p className="truncate text-xs text-ash">
                Sleep-Video Pipeline · ein linearer Workflow
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            {run ? (
              <span className="hidden font-mono text-xs text-ash ring-1 ring-mist/15 rounded-full px-2 py-0.5 sm:inline-flex">
                {run.run_id}
              </span>
            ) : null}
            <button
              type="button"
              data-testid="new-run-btn"
              disabled={busy}
              onClick={() => clearForNewRun()}
              title="Neuer Run"
              aria-label="Neuer Run"
              className="inline-flex items-center justify-center rounded-lg bg-panel p-2 text-ash ring-1 ring-mist/15 transition hover:text-mist disabled:opacity-40"
            >
              <SquarePlus className="size-4" aria-hidden />
              <span className="sr-only">Neuer Run</span>
            </button>
            <ServicesMenu
              access={access}
              open={servicesOpen}
              onToggle={() => setServicesOpen((v) => !v)}
              ytQuotaFresh={ytQuotaFresh}
              onDismissYtQuota={() => setYtQuotaDismissed(true)}
            />
            <button
              type="button"
              data-testid="nav-connections"
              disabled={busy}
              onClick={() => {
                setServicesOpen(false);
                setMainPanel("connections");
              }}
              title="Verbindungen"
              aria-label="Verbindungen"
              className={`inline-flex items-center justify-center rounded-lg p-2 transition disabled:opacity-40 ${
                mainPanel === "connections"
                  ? "bg-ember text-ink"
                  : "bg-panel text-ash ring-1 ring-mist/15 hover:text-mist"
              }`}
            >
              <Plug className="size-4" aria-hidden />
              <span className="sr-only">Verbindungen</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-4 px-4 py-4 md:px-4 md:py-4 lg:px-6 lg:py-6">
        {mainPanel === "pipeline" ? (
          <section
            className="rounded-lg border border-mist/15 bg-panel/50 p-4"
            data-testid="pipeline-stepper"
          >
            {/* Pad inside overflow so active ring isn’t clipped */}
            <div className="-m-1 overflow-x-auto p-1">
              <ol className="stage-rail flex min-w-0 gap-2">
                {WIZARD_STAGES.map((s) => {
                  const isCurrent = step === s.id;
                  const gateDone =
                    s.milestone != null
                      ? milestones.done.has(s.milestone)
                      : Boolean(
                          run?.urls?.full || run?.wizard?.thumbnail_selected,
                        );
                  return (
                    <li
                      key={s.id}
                      className={`min-w-0 flex-1 basis-0 ${
                        isCurrent ? "stage-rail-current" : ""
                      }`}
                    >
                      <button
                        type="button"
                        disabled={busy || !stepUnlocked(s.id, run)}
                        aria-current={isCurrent ? "step" : undefined}
                        title={
                          stepUnlocked(s.id, run)
                            ? undefined
                            : s.id === 4
                              ? "Zuerst Szene wählen und Videoclip erzeugen"
                              : "Vorherigen Schritt abschließen"
                        }
                        onClick={() => {
                          setMainPanel("pipeline");
                          goToStep(s.id);
                        }}
                        className={`flex w-full flex-col items-center gap-1 rounded-lg px-2 py-2 text-center text-xs font-medium transition disabled:opacity-40 ${
                          isCurrent
                            ? "bg-ember/15 text-mist ring-2 ring-ember/50"
                            : gateDone
                              ? "text-mist/80 hover:bg-mist/5"
                              : "text-ash hover:bg-mist/5 hover:text-mist"
                        }`}
                      >
                        <span
                          className={`flex size-7 items-center justify-center rounded-full text-[11px] font-semibold ${
                            isCurrent
                              ? "bg-ember text-ink"
                              : gateDone
                                ? "bg-ember/20 text-ember"
                                : "bg-panel ring-1 ring-mist/15"
                          }`}
                        >
                          {gateDone && !isCurrent ? "✓" : s.id}
                        </span>
                        <span className="max-w-full truncate">{s.title}</span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </div>
            <p className="mt-3 text-center text-xs tabular-nums text-ash">
              Schritt {step} / {WIZARD_STAGES.length}
              {run?.wizard?.is_sample_run ? (
                <span className="ml-2 text-ember">Beispieldaten</span>
              ) : null}
            </p>
          </section>
        ) : null}

        <div className="flex min-w-0 flex-col gap-4" data-testid="step-flow">
          <div
            className="flex min-w-0 flex-col gap-3"
            data-testid="step-content"
          >
        {mainPanel === "connections" ? (
          <section
            className="animate-rise space-y-8"
            data-testid="connections-panel"
          >
            <div>
              <h1 className="font-display text-4xl text-glow">Verbindungen</h1>
              <p className="mt-2 max-w-2xl text-ash">
                OAuth für Higgsfield-MCP (Plan-Credits) und YouTube-Upload —
                einmal verbinden, danach nutzt die Pipeline die Tokens
                automatisch.
              </p>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <article className="space-y-4 rounded-md border border-mist/15 bg-panel/40 p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="font-display text-2xl text-mist">
                      Higgsfield
                    </h2>
                    <p className="mt-1 text-sm text-ash">
                      MCP Plan-Credits · Bearer für direkten MCP-HTTP
                    </p>
                  </div>
                  <span
                    data-testid="higgsfield-oauth-status"
                    className={`shrink-0 rounded-md border px-2.5 py-1 text-xs ${
                      hfOAuth?.authorized
                        ? "border-ember/50 bg-ember/15 text-ember"
                        : "border-mist/20 text-ash"
                    }`}
                  >
                    {hfOAuth == null
                      ? "Status…"
                      : hfOAuth.authorized
                        ? "verbunden"
                        : "nicht verbunden"}
                  </span>
                </div>
                <button
                  type="button"
                  data-testid="higgsfield-connect-btn"
                  disabled={busy || hfOAuth?.authorized === true}
                  onClick={() => void connectHiggsfield()}
                  className="rounded-md border border-mist/30 bg-mist/10 px-4 py-2 text-sm text-mist hover:border-mist/50 hover:bg-mist/15 disabled:opacity-40"
                >
                  {busy && statusLabel?.includes("Higgsfield")
                    ? statusLabel
                    : hfOAuth?.authorized
                      ? "Higgsfield verbunden"
                      : "Higgsfield verbinden"}
                </button>
                {hfOAuth?.authorized ? (
                  <button
                    type="button"
                    disabled={busy}
                    className="ml-2 rounded-md border border-mist/25 px-3 py-1.5 text-xs text-ash"
                    onClick={() =>
                      wrap(async () => {
                        await api.higgsfieldOAuthDisconnect();
                        setHfOAuth(await api.higgsfieldOAuthStatus());
                      }, "Higgsfield trennen…")
                    }
                  >
                    Trennen
                  </button>
                ) : null}
                {hfOAuth ? (
                  <p className="text-xs text-ash">
                    {hfOAuth.authorized
                      ? "Access-Token aktiv (HIGGSFIELD_MCP_BEARER / cache)."
                      : "Noch kein Token — Button öffnet den Higgsfield-Login."}
                    {" · "}Redirect: {hfOAuth.redirect_uri}
                  </p>
                ) : null}
              </article>

              <article className="space-y-4 rounded-md border border-mist/15 bg-panel/40 p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="font-display text-2xl text-mist">YouTube</h2>
                    <p className="mt-1 text-sm text-ash">
                      Upload-OAuth · getrennt vom YouTube Data API-Key
                    </p>
                  </div>
                  <span
                    data-testid="youtube-oauth-status"
                    className={`shrink-0 rounded-md border px-2.5 py-1 text-xs ${
                      ytOAuth?.authorized
                        ? "border-ember/50 bg-ember/15 text-ember"
                        : "border-mist/20 text-ash"
                    }`}
                  >
                    {ytOAuth == null
                      ? "Status…"
                      : ytOAuth.authorized
                        ? "verbunden"
                        : "nicht verbunden"}
                  </span>
                </div>
                <button
                  type="button"
                  data-testid="youtube-connect-btn-connections"
                  disabled={busy || ytOAuth?.authorized === true}
                  onClick={() => void connectYouTube()}
                  className="rounded-md border border-mist/30 bg-mist/10 px-4 py-2 text-sm text-mist hover:border-mist/50 hover:bg-mist/15 disabled:opacity-40"
                >
                  {busy && statusLabel?.includes("YouTube autorisieren")
                    ? statusLabel
                    : ytOAuth?.authorized
                      ? "YouTube verbunden"
                      : "YouTube verbinden"}
                </button>
                {ytOAuth?.authorized ? (
                  <button
                    type="button"
                    disabled={busy}
                    className="ml-2 rounded-md border border-mist/25 px-3 py-1.5 text-xs text-ash"
                    onClick={() =>
                      wrap(async () => {
                        await api.youtubeOAuthDisconnect();
                        setYtOAuth(await api.youtubeOAuthStatus());
                      }, "YouTube trennen…")
                    }
                  >
                    Trennen
                  </button>
                ) : null}
                {ytOAuth ? (
                  <p className="text-xs text-ash">
                    {ytOAuth.authorized
                      ? "Konto autorisiert — Refresh-Token lokal unter cache/youtube_oauth/"
                      : ytOAuth.configured
                        ? "Client gesetzt — noch nicht autorisiert."
                        : "Kein OAuth-Client — YOUTUBE_OAUTH_CLIENT_ID/SECRET in .env."}
                    {" · "}Redirect: {ytOAuth.redirect_uri}
                  </p>
                ) : null}
              </article>
            </div>
          </section>
        ) : null}
        {mainPanel === "pipeline" ? (
          <ActiveWizardPanel
            step={step}
            run={run}
                        statusFor={(panel) => {
              switch (panel.componentType) {
                case "topicNiche":
                  return (
                    run
                      ? "Run gestartet"
                      : selectedNicheId && topic.trim()
                        ? topicAccepted
                          ? "Bereit"
                          : "Thema gesetzt"
                        : selectedNicheId
                          ? "Nische gewählt"
                          : "Offen"
                  );
                case "research":
                  return run
                    ? (run.research?.items?.length
                        ? `${(run.research.items ?? []).length} Treffer`
                        : "Offen")
                    : "Offen";
                case "scene":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "sceneSelected",
                    )
                    ? "Szene gewählt"
                    : "Offen";
                case "audio":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "audioApproved",
                    )
                    ? "Freigegeben"
                    : audioOptions.length > 0
                      ? "Prüfen"
                      : "Offen";
                case "preview":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "previewApproved",
                    )
                    ? "Freigegeben"
                    : run?.urls?.draft || run?.urls?.preview
                      ? "Vorschau da"
                      : "Offen";
                case "render":
                  return run &&
                    wizardGetBool(
                      (run.wizard ?? {}) as Record<string, unknown>,
                      "loopFinalApproved",
                    )
                    ? "Freigegeben"
                    : run?.urls?.full
                      ? "Langvideo da"
                      : run?.urls?.final_loop
                        ? "1080p-Clip da"
                        : "Offen";
                case "output":
                  return (
                    (run &&
                      wizardGetBool(
                        (run.wizard ?? {}) as Record<string, unknown>,
                        "thumbnailSelected",
                      )) ||
                    run?.urls?.full
                      ? "Bereit"
                      : "Offen"
                  );
                default:
                  return run ? "Aktiv" : "Offen";
              }
            }}
            renderShell={({ panel, status, children }) => (
              <StepShell
                stepId={panel.id}
                title={panel.title}
                description={panel.description}
                status={status}
                testId={panel.testId}
              >
                {children}
              </StepShell>
            )}
            widgets={{
              topicNichePanel: (_panel, _run) => (
<>
{error ? (
              <div className="job-error" role="alert">
                <p className="text-sm text-red-100">{error}</p>
                <button
                  type="button"
                  className="mt-2 text-xs text-red-200 underline"
                  onClick={dismissError}
                >
                  Schließen
                </button>
              </div>
            ) : null}

            {!run && priorRuns.length > 0 ? (
              <div
                className="mb-4 space-y-2 rounded-xl border border-mist/15 bg-panel/40 p-4"
                data-testid="resume-runs"
              >
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Run fortsetzen
                </p>
                <ul className="space-y-2">
                  {priorRuns.slice(0, 8).map((r) => (
                    <li key={r.run_id}>
                      <button
                        type="button"
                        disabled={busy}
                        data-testid={`resume-run-${r.run_id}`}
                        onClick={() => void openRunById(r.run_id)}
                        className="flex w-full flex-col gap-0.5 rounded-lg border border-mist/15 bg-ink/40 px-3 py-2 text-left transition hover:border-ember/50 disabled:opacity-40"
                      >
                        <span className="truncate text-sm text-mist">
                          {r.topic || r.run_id}
                        </span>
                        <span className="font-mono text-[11px] text-ash">
                          {r.run_id}
                          {typeof r.step === "number"
                            ? ` · Schritt ${r.step}`
                            : ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {/* Catalog + custom niches beside theme — not a separate pipeline step */}
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] lg:items-start">
              <div className="space-y-3" data-testid="niche-select">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs uppercase tracking-[0.18em] text-ash">
                    Nische
                  </p>
                  <button
                    type="button"
                    data-testid="add-custom-niche-btn"
                    disabled={busy}
                    onClick={() => setShowCustomNicheForm((v) => !v)}
                    title={
                      showCustomNicheForm
                        ? "Formular schließen"
                        : "Eigene Nische"
                    }
                    aria-label={
                      showCustomNicheForm
                        ? "Formular schließen"
                        : "Eigene Nische"
                    }
                    aria-pressed={showCustomNicheForm}
                    className="inline-flex items-center gap-1.5 rounded-md border border-ember/40 bg-ember/10 px-2.5 py-1.5 text-xs text-mist hover:border-ember/60 disabled:opacity-40"
                  >
                    {showCustomNicheForm ? (
                      <X className="size-3.5 shrink-0" aria-hidden />
                    ) : (
                      <Plus className="size-3.5 shrink-0" aria-hidden />
                    )}
                    <span className="hidden sm:inline">
                      {showCustomNicheForm
                        ? "Schließen"
                        : "Eigene Nische"}
                    </span>
                  </button>
                </div>
                {showCustomNicheForm ? (
                  <form
                    className="space-y-3 rounded-xl border border-mist/15 bg-panel/40 p-4"
                    data-testid="custom-niche-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const label = customNicheLabel.trim();
                      const lookValue = customNicheLook.trim();
                      if (!label || !lookValue) return;
                      void wrap(async () => {
                        const kw = customNicheKeywords
                          .split(/[,;\n]+/)
                          .map((s) => s.trim())
                          .filter(Boolean);
                        const created = await api.createNiche({
                          id: customNicheId.trim() || undefined,
                          label_de: label,
                          default_look: lookValue,
                          keywords: kw.length ? kw : undefined,
                          notes_de: customNicheNotes.trim() || undefined,
                        });
                        const niche = created.niche;
                        setNiches((prev) => {
                          const without = prev.filter((n) => n.id !== niche.id);
                          return [...without, niche];
                        });
                        setSelectedNicheId(niche.id);
                        setLook(niche.default_look || lookValue);
                        setTopicAccepted(false);
                        setShowCustomNicheForm(false);
                        setCustomNicheLabel("");
                        setCustomNicheLook("");
                        setCustomNicheId("");
                        setCustomNicheKeywords("");
                        setCustomNicheNotes("");
                      }, "Eigene Nische speichern…");
                    }}
                  >
                    <label className="block space-y-1.5">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Name
                      </span>
                      <input
                        className="w-full rounded-lg border border-mist/15 bg-panel px-3 py-2 text-sm text-mist outline-none focus:border-ember"
                        value={customNicheLabel}
                        data-testid="custom-niche-label"
                        placeholder="z. B. Nordlicht Cabin"
                        required
                        onChange={(e) => setCustomNicheLabel(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="flex items-center justify-between gap-2">
                        <span className="text-xs uppercase tracking-[0.18em] text-ash">
                          Look
                        </span>
                        <button
                          type="button"
                          data-testid="custom-niche-complete-look"
                          disabled={busy || !customNicheLook.trim()}
                          className="rounded-md border border-mist/20 px-2 py-0.5 text-[11px] font-medium text-mist disabled:opacity-40"
                          onClick={() => {
                            const keywords = customNicheLook.trim();
                            if (!keywords) return;
                            const nameNow = customNicheLabel.trim();
                            const knownNicheName = niches.some(
                              (n) =>
                                (n.label_de || "").trim().toLowerCase() ===
                                nameNow.toLowerCase(),
                            );
                            const fillName = !nameNow || !knownNicheName;
                            void wrap(async () => {
                              const res = await api.completeNicheLook({
                                keywords,
                                name: fillName ? undefined : nameNow,
                                fill_name: fillName,
                              });
                              if (!res.ok || !res.look?.trim()) {
                                throw new Error(
                                  res.error ||
                                    "Look-Vervollständigung fehlgeschlagen",
                                );
                              }
                              setCustomNicheLook(res.look.trim());
                              if (
                                fillName &&
                                res.label_de &&
                                res.label_de.trim()
                              ) {
                                setCustomNicheLabel(res.label_de.trim());
                              }
                              const kwText = (
                                res.keywords_text ||
                                (res.keywords || []).join(", ")
                              ).trim();
                              if (kwText && !customNicheKeywords.trim()) {
                                setCustomNicheKeywords(kwText);
                              }
                              if (
                                res.notes_de?.trim() &&
                                !customNicheNotes.trim()
                              ) {
                                setCustomNicheNotes(res.notes_de.trim());
                              }
                            }, "Look vervollständigen…");
                          }}
                        >
                          Vervollständigen
                        </button>
                      </span>
                      <textarea
                        className="min-h-[4.5rem] w-full rounded-lg border border-mist/15 bg-panel px-3 py-2 text-sm text-mist outline-none focus:border-ember"
                        value={customNicheLook}
                        data-testid="custom-niche-look"
                        placeholder="Stichworte, z. B. Regen am Fenster, Kaminfeuer"
                        required
                        onChange={(e) => setCustomNicheLook(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Id (optional)
                      </span>
                      <input
                        className="w-full rounded-lg border border-mist/15 bg-panel px-3 py-2 text-sm text-mist outline-none focus:border-ember"
                        value={customNicheId}
                        data-testid="custom-niche-id"
                        placeholder="auto aus Name"
                        onChange={(e) => setCustomNicheId(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Keywords (optional)
                      </span>
                      <input
                        className="w-full rounded-lg border border-mist/15 bg-panel px-3 py-2 text-sm text-mist outline-none focus:border-ember"
                        value={customNicheKeywords}
                        data-testid="custom-niche-keywords"
                        placeholder="kommagetrennt"
                        onChange={(e) => setCustomNicheKeywords(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Notiz (optional)
                      </span>
                      <input
                        className="w-full rounded-lg border border-mist/15 bg-panel px-3 py-2 text-sm text-mist outline-none focus:border-ember"
                        value={customNicheNotes}
                        data-testid="custom-niche-notes"
                        placeholder="Kurznotiz für die Karte"
                        onChange={(e) => setCustomNicheNotes(e.target.value)}
                      />
                    </label>
                    <button
                      type="submit"
                      data-testid="custom-niche-submit"
                      disabled={
                        busy ||
                        !customNicheLabel.trim() ||
                        !customNicheLook.trim()
                      }
                      className="w-full rounded-lg bg-ember px-4 py-2.5 text-sm font-semibold text-ink disabled:opacity-40"
                    >
                      Speichern & wählen
                    </button>
                  </form>
                ) : null}
                {niches.length === 0 ? (
                  <p className="text-sm text-ash">
                    {nichesLiveMeta?.error_message || "Nischen werden geladen…"}
                  </p>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    {niches.map((n) => {
                      const active = selectedNicheId === n.id;
                      const isCustom = Boolean(n.custom || n.source === "custom");
                      const lookLine = (n.default_look || "").trim();
                      return (
                        <div
                          key={n.id}
                          className={`relative min-h-[6.5rem] rounded-xl border transition ${
                            active
                              ? "border-ember bg-ember/15 ring-2 ring-ember/40"
                              : "border-mist/15 bg-panel/50 hover:border-ember/40"
                          }`}
                        >
                          <button
                            type="button"
                            data-testid={`niche-card-${n.id}`}
                            disabled={busy}
                            aria-pressed={active}
                            onClick={() => {
                              setSelectedNicheId(n.id);
                              if (n.default_look) setLook(n.default_look);
                              const nicheTopic = (n.default_topic || "").trim();
                              if (nicheTopic) {
                                setTopic(nicheTopic);
                                setTopicPreview(null);
                              }
                              setTopicAccepted(false);
                            }}
                            className="w-full rounded-xl px-4 py-4 text-left disabled:opacity-40"
                          >
                            <span className="flex items-start justify-between gap-2">
                              <span className="flex min-w-0 items-start gap-2">
                                {isCustom ? (
                                  <Sparkles
                                    className="mt-0.5 size-4 shrink-0 text-ember"
                                    aria-hidden
                                  />
                                ) : (
                                  <Layers
                                    className="mt-0.5 size-4 shrink-0 text-ash"
                                    aria-hidden
                                  />
                                )}
                                <span className="block font-heading text-base font-semibold text-mist sm:text-lg">
                                  {n.label_de}
                                </span>
                              </span>
                              {isCustom ? (
                                <span
                                  className="shrink-0 pr-7 text-[10px] uppercase tracking-[0.14em] text-ash"
                                  title="Eigene Nische"
                                >
                                  Eigen
                                </span>
                              ) : null}
                            </span>
                            {n.notes_de?.trim() ? (
                              <span className="mt-2 block line-clamp-2 text-sm leading-snug text-ash">
                                {n.notes_de.trim()}
                              </span>
                            ) : lookLine ? (
                              <span className="mt-2 block line-clamp-2 text-sm leading-snug text-ash">
                                {lookLine}
                              </span>
                            ) : null}
                          </button>
                          {isCustom ? (
                            <button
                              type="button"
                              data-testid={`niche-delete-${n.id}`}
                              disabled={busy}
                              title="Eigene Nische löschen"
                              aria-label={`Nische ${n.label_de} löschen`}
                              className="absolute right-2 top-2 rounded-md p-1.5 text-ash hover:bg-mist/10 hover:text-ember disabled:opacity-40"
                              onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                void wrap(async () => {
                                  await api.deleteCustomNiche(n.id);
                                  setNiches((prev) =>
                                    prev.filter((x) => x.id !== n.id),
                                  );
                                  if (selectedNicheId === n.id) {
                                    setSelectedNicheId(null);
                                  }
                                }, "Eigene Nische löschen…");
                              }}
                            >
                              <Trash2 className="size-3.5" aria-hidden />
                            </button>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div
                className="space-y-4 rounded-xl border border-mist/15 bg-panel/40 p-5 lg:sticky lg:top-4"
                data-testid="theme-section"
              >
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Thema
                </p>
                <div
                  className="flex flex-wrap gap-2"
                  data-testid="topic-suggestions"
                  role="group"
                  aria-label="Themen-Vorschläge"
                >
                  {TOPIC_SUGGESTIONS.map((suggestion) => {
                    const active = topic.trim() === suggestion;
                    return (
                      <button
                        key={suggestion}
                        type="button"
                        disabled={busy}
                        data-testid={`topic-chip-${suggestion.slice(0, 12)}`}
                        onClick={() => {
                          setTopic(suggestion);
                          setTopicAccepted(false);
                          setTopicPreview(null);
                        }}
                        className={`rounded-full border px-3 py-1.5 text-left text-xs transition disabled:opacity-40 ${
                          active
                            ? "border-ember bg-ember/15 text-ember"
                            : "border-mist/20 bg-panel/60 text-mist hover:border-ember/50"
                        }`}
                      >
                        {suggestion}
                      </button>
                    );
                  })}
                </div>
                <label className="block space-y-2">
                  <span className="text-xs uppercase tracking-[0.18em] text-ash">
                    Dein Thema
                  </span>
                  <input
                    className="w-full rounded-lg border border-mist/15 bg-panel px-4 py-3 text-mist outline-none focus:border-ember"
                    value={topic}
                    placeholder="z. B. Regen und Kaminfeuer zum Schlafen"
                    data-testid="topic-input"
                    onChange={(e) => {
                      setTopic(e.target.value);
                      setTopicAccepted(false);
                      setTopicPreview(null);
                    }}
                  />
                </label>
                {selectedNicheId && look.trim() ? (
                  <p className="text-xs text-ash" data-testid="look-from-niche">
                    Look aus Nische:{" "}
                    <span className="text-mist">{look.trim()}</span>
                  </p>
                ) : null}
                <button
                  type="button"
                  data-testid="accept-topic-btn"
                  disabled={busy || !topic.trim() || !selectedNicheId}
                  onClick={() => {
                    const t = topic.trim();
                    if (!t || !selectedNicheId) return;
                    setTopicAccepted(true);
                    setLocalError(null);
                    clearActivityError();
                    startRun({ topicOverride: t });
                  }}
                  className={`w-full rounded-lg px-4 py-3 text-sm font-semibold disabled:opacity-40 ${
                    topicAccepted
                      ? "border border-ember/60 bg-ember/20 text-ember"
                      : "bg-ember text-ink"
                  }`}
                >
                  {busy && statusLabel?.includes("Run starten")
                    ? statusLabel
                    : "Thema nehmen"}
                </button>
              </div>
            </div>
</>
              ),
              researchPanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            {(() => {
              const nicheFromRun =
                niches.find((n) => n.id === (selectedNicheId || nicheIdFromRun(run))) ??
                null;
              const nicheLabel =
                nicheFromRun?.label_de ||
                run.niche?.matched_label_de ||
                run.niche?.recommended_label_de ||
                selectedNicheId ||
                "—";
              const topicLine = (run.topic || topic || "").trim() || "—";
              const lookLine = (
                run.look ||
                look ||
                nicheFromRun?.default_look ||
                ""
              ).trim();
              return (
                <div
                  className="space-y-3 rounded-xl border border-mist/15 bg-panel/50 p-4"
                  data-testid="research-confirm-preview"
                >
                  <p className="text-xs uppercase tracking-[0.18em] text-ash">
                    Vorschau — bitte bestätigen
                  </p>
                  <dl className="grid gap-2 text-sm sm:grid-cols-3">
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.14em] text-ash">
                        Nische
                      </dt>
                      <dd className="mt-0.5 font-medium text-mist">{nicheLabel}</dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.14em] text-ash">
                        Thema
                      </dt>
                      <dd className="mt-0.5 text-mist">{topicLine}</dd>
                    </div>
                    <div className="sm:col-span-1">
                      <dt className="text-[11px] uppercase tracking-[0.14em] text-ash">
                        Look
                      </dt>
                      <dd className="mt-0.5 line-clamp-2 text-ash">
                        {lookLine || "—"}
                      </dd>
                    </div>
                  </dl>
                  <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    data-testid="live-research-btn"
                    disabled={busy || !run.topic.trim()}
                    onClick={() =>
                      wrap(async () => {
                        const q = run.topic.trim();
                        if (!q) {
                          throw new Error("Thema fehlt für die Live-Recherche.");
                        }
                        // Manual click = force refresh (ignore topic cache).
                        const updated = await api.research(run.run_id, {
                          force: true,
                        });
                        setRun(updated);
                        const items = updated.research?.items ?? [];
                        const summary = updated.research?.summary;
                        setTopicPreview({
                          ok: Boolean(updated.research?.ok ?? items.length > 0),
                          topic: updated.topic || q,
                          summary: summary ?? {
                            keyword: updated.topic || q,
                            video_count: items.length,
                            videos_with_views: items.filter(
                              (i) => i.views != null,
                            ).length,
                            avg_views: null,
                            median_views: null,
                            newest_uploads: [],
                            competition_0_100: null,
                            competition_label: null,
                            trend_interest_0_100: null,
                            absolute_volume: false,
                            live: !updated.research?.from_cache,
                            from_cache: Boolean(updated.research?.from_cache),
                            ok: Boolean(updated.research?.ok),
                            missing: [],
                          },
                          items,
                          notes: updated.research?.notes ?? [],
                          source: updated.research?.source,
                          source_label: updated.research?.source_label,
                          from_cache: updated.research?.from_cache,
                          fetched_at: updated.research?.cached_at ?? null,
                          error_message: updated.research?.error_message,
                          live_attempted: !updated.research?.from_cache,
                          cache_fallback: Boolean(updated.research?.from_cache),
                          decision_hint:
                            "Thema nehmen und Run starten, oder anderes Keyword wählen.",
                        });
                        const quotaHit = /429|quota|rate.?limit/i.test(
                          String(
                            updated.research?.error_message ||
                              updated.research?.notes?.join(" ") ||
                              "",
                          ),
                        );
                        if (quotaHit) {
                          setYtQuotaDismissed(false);
                        }
                        if (
                          updated.research?.error_message &&
                          !updated.research?.ok &&
                          items.length === 0 &&
                          !quotaHit
                        ) {
                          setLocalError(updated.research.error_message);
                        }
                        void api
                          .youtubeQuota()
                          .then(setYtQuota)
                          .catch(() => undefined);
                      }, "Recherche starten…")
                    }
                    className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-ember px-4 py-2.5 text-sm font-semibold text-ink disabled:opacity-40 sm:w-auto"
                  >
                    {busy && statusLabel?.includes("Recherche") ? (
                      <>
                        <span className="spinner" aria-hidden />
                        <span>{statusLabel}</span>
                      </>
                    ) : (
                      "Recherche starten"
                    )}
                  </button>
                  <button
                    type="button"
                    data-testid="clear-research-cache-btn"
                    disabled={busy || !run.topic.trim()}
                    onClick={() =>
                      wrap(async () => {
                        const res = await api.clearResearchCache(run.run_id);
                        if (!res.ok) {
                          throw new Error(
                            res.message || "Cache konnte nicht geleert werden.",
                          );
                        }
                        setLocalError(null);
                        // Keep results on screen; next "Recherche starten" hits YouTube.
                        void api
                          .youtubeQuota()
                          .then(setYtQuota)
                          .catch(() => undefined);
                      }, "Recherche-Cache leeren…")
                    }
                    className="inline-flex min-h-11 w-full items-center justify-center rounded-lg border border-mist/25 px-4 py-2.5 text-sm text-mist disabled:opacity-40 sm:w-auto"
                    title="Datei-Cache für dieses Thema löschen"
                  >
                    Cache leeren
                  </button>
                  </div>
                </div>
              );
            })()}
            {ytQuota ? (
              <div
                className={`rounded-lg border px-4 py-3 text-sm ${
                  ytQuota.exhausted
                    ? "border-ember/40 bg-ember/10 text-mist"
                    : "border-mist/15 bg-panel/60 text-ash"
                }`}
                data-testid="youtube-quota-banner"
                role="status"
              >
                <p className="font-medium text-mist">
                  {typeof ytQuota.remaining_units === "number" &&
                  typeof ytQuota.limit === "number"
                    ? `YouTube-Quota heute: ${ytQuota.remaining_units.toLocaleString("de-DE")} / ${ytQuota.limit.toLocaleString("de-DE")} Units übrig`
                    : ytQuota.message}
                </p>
                <p className="mt-1 text-xs text-ash">
                  {typeof ytQuota.used_units === "number"
                    ? `${ytQuota.used_units.toLocaleString("de-DE")} heute verbraucht (Summe aller Calls)`
                    : null}
                  {typeof ytQuota.search_cost_units === "number"
                    ? ` · Suche kostet ~${ytQuota.search_cost_units} Units`
                    : null}
                  {ytQuota.day_pacific
                    ? ` · Tag (Pacific): ${ytQuota.day_pacific}`
                    : null}
                  {ytQuota.exhausted ? " · aufgebraucht" : null}
                </p>
              </div>
            ) : null}
            <div
              className="space-y-4 rounded-xl border border-mist/15 bg-panel/50 p-5"
              data-testid="live-research-panel"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-heading text-xl text-mist">
                    Ergebnisse
                  </h2>
                  <p className="mt-1 text-sm text-ash">
                    Nach „Recherche starten“ erscheinen Kennzahlen und Treffer.
                  </p>
                </div>
              </div>

              {(() => {
                // Prefer run payload; fall back to topicPreview so cache/preview
                // hits still paint the list if setRun lagged or was empty.
                const items =
                  (run.research?.items?.length ?? 0) > 0
                    ? (run.research?.items ?? [])
                    : (topicPreview?.items ?? []);
                const views = items
                  .map((i) => i.views)
                  .filter((v): v is number => v != null && Number.isFinite(v));
                const avgFromItems =
                  views.length > 0
                    ? Math.round(
                        views.reduce((a, b) => a + Number(b), 0) / views.length,
                      )
                    : null;
                const summary = topicPreview?.summary ?? run.research?.summary;
                const avgViews = summary?.avg_views ?? avgFromItems;
                const competition = summary?.competition_label ?? null;
                const videoCount = summary?.video_count ?? items.length;
                const keyword = summary?.keyword || run.topic;
                const hasMetrics =
                  Boolean(topicPreview) || items.length > 0;
                if (!hasMetrics) {
                  return (
                    <p className="text-sm text-ash">
                      Noch keine Ergebnisse — „Live-Recherche starten“.
                    </p>
                  );
                }
                return (
                  <dl
                    className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
                    data-testid="research-metrics"
                  >
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Keyword
                      </dt>
                      <dd className="mt-1 text-sm text-mist">{keyword}</dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Video-Anzahl
                      </dt>
                      <dd className="mt-1 font-heading text-xl text-mist">
                        {videoCount}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Ø Views
                      </dt>
                      <dd className="mt-1 font-heading text-xl text-mist">
                        {avgViews != null
                          ? avgViews.toLocaleString("de-DE")
                          : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Konkurrenz
                      </dt>
                      <dd className="mt-1 text-sm text-mist">
                        {competition ?? "—"}
                      </dd>
                    </div>
                  </dl>
                );
              })()}
              {(() => {
                const items =
                  (run.research?.items?.length ?? 0) > 0
                    ? (run.research?.items ?? [])
                    : (topicPreview?.items ?? []);
                const noViews =
                  items.length > 0 &&
                  items.every((i) => i.views == null) &&
                  (topicPreview?.summary?.avg_views == null &&
                    run.research?.summary?.avg_views == null);
                if (!noViews) return null;
                return (
                  <p className="text-xs text-ash" role="status">
                    Views/Konkurrenz leer — oft Cache/HTML ohne Data-API-Stats.
                    Pipeline läuft trotzdem weiter.
                  </p>
                );
              })()}

              {run.research?.error_message &&
              !/quota|kontingent|rate.?limit|429/i.test(
                run.research.error_message,
              ) ? (
                <p className="rounded-lg border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist">
                  {run.research.error_message}
                </p>
              ) : null}

              <ul className="space-y-3" data-testid="research-results">
                {(() => {
                  const items =
                    (run.research?.items?.length ?? 0) > 0
                      ? (run.research?.items ?? [])
                      : (topicPreview?.items ?? []);
                  if (items.length === 0) {
                    return (
                  <li className="text-sm text-ash">
                    {(run.research?.notes ?? topicPreview?.notes ?? []).map((n) => (
                      <div key={n}>{n}</div>
                    ))}
                  </li>
                    );
                  }
                  return items.map((item) => (
                    <li
                      key={`${item.video_id ?? item.title}-${item.uploaded ?? ""}`}
                      className="flex gap-4 rounded-lg border border-mist/10 bg-panel/40 p-3 text-mist"
                    >
                      {item.thumbnail ? (
                        <img
                          src={item.thumbnail}
                          alt=""
                          className="h-20 w-36 shrink-0 rounded-md object-cover"
                          loading="lazy"
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <div
                          className="flex h-20 w-36 shrink-0 items-center justify-center rounded-md border border-mist/10 bg-panel text-[11px] text-ash"
                          aria-hidden
                        >
                          Kein Bild
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="font-medium leading-snug">{item.title}</p>
                        <dl className="mt-2 grid gap-1 text-xs text-ash sm:grid-cols-2 lg:grid-cols-3">
                          <div>
                            <dt className="inline text-ash/70">Kanal: </dt>
                            <dd className="inline text-mist">
                              {item.channel || "—"}
                            </dd>
                          </div>
                          <div>
                            <dt className="inline text-ash/70">Upload: </dt>
                            <dd className="inline text-mist">
                              {item.uploaded
                                ? String(item.uploaded).slice(0, 10)
                                : "—"}
                            </dd>
                          </div>
                          <div>
                            <dt className="inline text-ash/70">Dauer: </dt>
                            <dd className="inline text-mist">
                              {formatYtDuration(item.duration) || "—"}
                            </dd>
                          </div>
                          <div>
                            <dt className="inline text-ash/70">Aufrufe: </dt>
                            <dd className="inline text-mist">
                              {item.views != null
                                ? Number(item.views).toLocaleString("de-DE")
                                : "—"}
                            </dd>
                          </div>
                          <div>
                            <dt className="inline text-ash/70">Likes: </dt>
                            <dd className="inline text-mist">
                              {item.likes != null
                                ? Number(item.likes).toLocaleString("de-DE")
                                : "—"}
                            </dd>
                          </div>
                          {item.is_sample ? (
                            <div className="text-ember">Beispiel</div>
                          ) : null}
                        </dl>
                      </div>
                    </li>
                  ));
                })()}
              </ul>
            </div>

            <PromptReviewPanel review={run?.wizard?.prompt_review} />

            <Nav
              busy={busy}
              onBack={() => setStep(1)}
              onNext={() => setStep(3)}
              nextLabel="Weiter zu Szenen"
            />
</>
              
                );
              },
              scenePanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            <label className="flex items-start gap-2 text-sm text-ash">
              <input
                type="checkbox"
                className="mt-1"
                checked={testMode}
                onChange={(e) => setTestMode(e.target.checked)}
              />
              <span>
                Testmodus: lokale Beispielbilder statt Higgsfield — nur zum
                Durchklicken, nicht für Produktion.
              </span>
            </label>
            <PromptReviewPanel review={run.wizard.prompt_review} />

            <div className="space-y-4 rounded-md border border-mist/15 bg-panel/60 p-4">
              <p className="text-xs uppercase tracking-[0.18em] text-ash">
                Prompts für diesen Lauf
                {run.wizard.prompt_source ? (
                  <span className="ml-2 normal-case tracking-normal text-mist/70">
                    ({run.wizard.prompt_source}
                    {run.wizard.prompts_edited ? ", bearbeitet" : ""})
                  </span>
                ) : null}
              </p>
              {(
                [
                  ["scene", "Szenenbild · Nano Banana 2.1"],
                  ["seedance", "Animation · Seedance"],
                  ["thumbnail", "Titelbild · Banana ×3"],
                ] as const
              ).map(([key, label]) => {
                const value =
                  (run.prompts && run.prompts[key]) ||
                  (run.wizard.prompts && run.wizard.prompts[key]) ||
                  "";
                return (
                  <label key={key} className="block space-y-2">
                    <span className="text-sm text-mist">{label}</span>
                    <textarea
                      className="min-h-[5.5rem] w-full rounded-md border border-mist/20 bg-ink/40 px-3 py-2 text-sm text-mist disabled:opacity-60"
                      value={value}
                      disabled={busy}
                      readOnly={busy}
                      onChange={(e) => {
                        if (busy) return;
                        const next = e.target.value;
                        setRun({
                          ...run,
                          prompts: { ...(run.prompts || {}), [key]: next },
                          wizard: {
                            ...run.wizard,
                            prompts: { ...(run.wizard.prompts || {}), [key]: next },
                          },
                        });
                      }}
                      onBlur={() => {
                        if (!run || busyRef.current) return;
                        savePromptsFromBlur({
                          runId: run.run_id,
                          scene:
                            run.prompts?.scene ?? run.wizard.prompts?.scene,
                          seedance:
                            run.prompts?.seedance ??
                            run.wizard.prompts?.seedance,
                          thumbnail:
                            run.prompts?.thumbnail ??
                            run.wizard.prompts?.thumbnail,
                        });
                      }}
                    />
                  </label>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={genScenes}
                aria-busy={
                  busy &&
                  Boolean(
                    statusLabel?.includes("Szenenbilder") ||
                      statusLabel?.includes("Beispielbilder"),
                  )
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                {testMode ? "Beispielbilder erzeugen" : "Szenenbilder erzeugen"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={regenPrompts}
                aria-busy={
                  busy && Boolean(statusLabel?.includes("Prompts neu erzeugen"))
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                Prompts neu erzeugen
              </button>
            </div>
            <div className="-m-1 overflow-x-auto p-1">
              <div className="mx-auto grid max-w-3xl grid-cols-3 gap-2 sm:gap-3">
                {sceneOptions.map((opt) => {
                  const selected = wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected") === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      disabled={busy}
                      onClick={() => pickScene(opt.id)}
                      className={`rounded-lg p-0.5 text-left transition disabled:opacity-40 ${
                        selected
                          ? "bg-ember/10 ring-2 ring-ember/40"
                          : "hover:bg-mist/5"
                      }`}
                    >
                      <div
                        className={`overflow-hidden rounded-md border bg-panel/40 ${
                          selected ? "border-ember/50" : "border-mist/15"
                        }`}
                      >
                        <img
                          key={`${opt.id}-${opt.cache_bust ?? sceneMediaBust}`}
                          src={mediaUrl(
                            opt.url,
                            opt.cache_bust ?? sceneMediaBust,
                          )}
                          alt={opt.label}
                          className="aspect-video w-full object-cover"
                        />
                        <div className="px-1.5 py-1.5 sm:px-2 sm:py-2">
                          <p className="truncate text-[11px] font-medium leading-snug text-mist sm:text-xs">
                            {opt.label}
                          </p>
                          {opt.notes_de?.trim() ? (
                            <p className="mt-0.5 line-clamp-2 text-[10px] leading-snug text-ash">
                              {opt.notes_de.trim()}
                            </p>
                          ) : opt.sample ? (
                            <p className="mt-0.5 text-[10px] text-ash">Beispiel</p>
                          ) : null}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
            {wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected") && !hasLoop ? (
              <div
                className="space-y-3 rounded-md border border-ember/40 bg-ember/10 px-4 py-3"
                role="status"
              >
                <p className="text-sm text-mist">
                  Szene gewählt — Seedance-Clip fehlt. Audio und Kurzvorschau
                  brauchen ein Video mit Tonspur. Der alte Clip wurde beim
                  Szenenwechsel verworfen.
                </p>
                <button
                  type="button"
                  disabled={busy}
                  onClick={genLoop}
                  aria-busy={
                    busy && Boolean(statusLabel?.includes("Seedance-Clip"))
                  }
                  className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
                >
                  Seedance-Clip erzeugen
                </button>
              </div>
            ) : null}
            {wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected") && hasLoop ? (
              <div className="space-y-2 rounded-md border border-mist/15 bg-panel/60 p-4">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Seedance-Clip vorhanden
                </p>
                {run.urls.loop ? (
                  <video
                    key={`loop-${sceneMediaBust}`}
                    className="aspect-video w-full rounded-md bg-black object-cover"
                    controls
                    src={mediaUrl(run.urls.loop, sceneMediaBust)}
                    poster={mediaUrl(run.urls.thumbnail, sceneMediaBust)}
                  />
                ) : (
                  <p className="text-sm text-mist">Videoclip liegt unter raw/</p>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={genLoop}
                  className="rounded-md border border-mist/25 px-4 py-2 text-sm disabled:opacity-40"
                >
                  Seedance-Clip neu erzeugen
                </button>
              </div>
            ) : null}
            {!canNext ? (
              <p className="text-xs text-ash" role="status">
                {sceneOptions.length === 0
                  ? "Weiter gesperrt — zuerst Szenenbilder erzeugen (oder Testmodus)."
                  : !wizardGet((run.wizard ?? {}) as Record<string, unknown>, "sceneSelected")
                    ? "Weiter gesperrt — eine Szenen-Karte auswählen."
                    : "Weiter gesperrt — zuerst Seedance-Clip erzeugen."}
              </p>
            ) : null}
            <Nav
              busy={busy}
              disabledNext={!canNext}
              onBack={() => setStep(2)}
              onNext={() => setStep(4)}
              nextLabel="Weiter zu Audio"
            />
</>
              
                );
              },
              audioPanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            <fieldset className="space-y-2">
              <legend className="text-xs uppercase tracking-[0.18em] text-ash">
                Tonquelle
              </legend>
              <div
                className="flex flex-wrap gap-2"
                role="radiogroup"
                aria-label="Tonquelle"
              >
                {ambientSourceOptions
                  .filter((opt) => opt.available)
                  .map((opt) => {
                    const active = ambientAudioSource === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        role="radio"
                        aria-checked={active}
                        disabled={busy}
                        onClick={() => {
                          if (active) return;
                          void pickAmbientSource(opt.id);
                        }}
                        className={
                          active
                            ? "rounded-md border border-ember/50 bg-ember/10 px-3 py-2 text-sm text-mist"
                            : "rounded-md border border-mist/20 px-3 py-2 text-sm text-ash hover:border-ember/40 disabled:opacity-40"
                        }
                      >
                        {opt.label}
                      </button>
                    );
                  })}
              </div>
              <p className="text-xs text-ash">
                {ambientSourceBlurb(ambientAudioSource)}
              </p>
            </fieldset>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={genAudio}
                aria-busy={
                  busy && Boolean(statusLabel?.includes("Umgebungston"))
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                Umgebungston erzeugen
              </button>
            </div>
            {audioOptions.length === 0 ? (
              <p className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist">
                Noch keine Audiodateien — zuerst „Umgebungston erzeugen“.
              </p>
            ) : null}
            <ul className="space-y-5">
              {audioOptions.map((opt) => {
                const playUrl =
                  mediaUrl(opt.preview_url || opt.url) ||
                  (opt.kind === "music" ? mediaUrl(run.urls.music) : undefined);
                const liveGainDb =
                  opt.kind === "music"
                    ? (musicGainDb ??
                      (typeof opt.gain_db === "number" ? opt.gain_db : -18))
                    : opt.kind === "clip"
                      ? typeof wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb") === "number"
                        ? Number(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb"))
                        : -3
                      : typeof opt.gain_db === "number"
                        ? opt.gain_db
                        : 0;
                return (
                <li key={opt.id} className="rounded-md border border-mist/10 bg-panel p-4">
                  <p className="font-medium text-mist">
                    {audioOptionLabel(opt)}{" "}
                    <span className="text-xs text-ash">
                      (
                      {opt.kind === "music"
                        ? "Musik"
                        : opt.kind === "clip"
                          ? "Ton aus Video"
                          : opt.kind === "ambience"
                            ? "Umgebungston"
                            : opt.kind}
                      )
                    </span>
                    {opt.is_sample || opt.sample ? (
                      <span className="ml-2 text-xs text-ember">Beispieldaten</span>
                    ) : null}
                  </p>
                  {opt.kind === "music" ? (
                    <p className="mt-1 text-xs text-ash">
                      Musik unter dem Umgebungston (eigene Spur, Lautstärke separat).
                    </p>
                  ) : null}
                  {playUrl ? (
                    <LiveGainAudio src={playUrl} gainDb={liveGainDb} />
                  ) : (
                    <p className="mt-2 text-sm text-ash">{opt.note ?? "Keine Datei"}</p>
                  )}
                  {opt.kind === "music" && musicGainDb != null ? (
                    <label className="mt-4 block space-y-2">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Musik-Lautstärke ({musicGainDb} dB)
                      </span>
                      <input
                        type="range"
                        min={-30}
                        max={0}
                        step={1}
                        value={musicGainDb}
                        onChange={(e) => setMusicGainDb(Number(e.target.value))}
                        onPointerUp={(e) => {
                          if (!run) return;
                          const v = Number((e.target as HTMLInputElement).value);
                          setMusicGainDb(v);
                          void api.setMusicGain(run.run_id, v).then(setRun);
                        }}
                        onKeyUp={(e) => {
                          if (!run) return;
                          const v = Number((e.target as HTMLInputElement).value);
                          setMusicGainDb(v);
                          void api.setMusicGain(run.run_id, v).then(setRun);
                        }}
                        className="w-full"
                      />
                      {opt.note ? (
                        <p className="text-xs text-ash">{opt.note}</p>
                      ) : null}
                    </label>
                  ) : opt.kind === "music" ? (
                    <p className="mt-3 text-xs text-ash">
                      Lautstärke erscheint nach „Umgebungston erzeugen“.
                    </p>
                  ) : null}
                  {opt.kind === "clip" ? (
                    <label className="mt-4 block space-y-2">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Gesamtlautstärke Clip (
                        {typeof wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb") === "number"
                        ? Number(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb"))
                          : -3}{" "}
                        dB)
                      </span>
                      <input
                        type="range"
                        min={-24}
                        max={0}
                        step={1}
                        value={
                          typeof wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb") === "number"
                        ? Number(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "clipGainDb"))
                            : -3
                        }
                        onChange={(e) => {
                          const v = Number(e.target.value);
                          setRun({
                            ...run,
                            wizard: { ...run.wizard, clip_gain_db: v },
                          });
                        }}
                        onPointerUp={(e) => {
                          if (!run) return;
                          const v = Number((e.target as HTMLInputElement).value);
                          void api.setClipGain(run.run_id, v).then(setRun);
                        }}
                        onKeyUp={(e) => {
                          if (!run) return;
                          const v = Number((e.target as HTMLInputElement).value);
                          void api.setClipGain(run.run_id, v).then(setRun);
                        }}
                        className="w-full"
                      />
                      {opt.note ? (
                        <p className="text-xs text-ash">{opt.note}</p>
                      ) : null}
                    </label>
                  ) : null}
                </li>
              );
              })}
            </ul>
            {!audioOptions.some((o) => o.kind === "music" && (o.url || o.preview_url)) &&
            run.urls.music &&
            mediaUrl(run.urls.music) ? (
              <div className="rounded-md border border-mist/10 bg-panel p-4">
                <p className="font-medium text-mist">Hintergrundmusik</p>
                <LiveGainAudio
                  src={mediaUrl(run.urls.music)!}
                  gainDb={musicGainDb ?? -18}
                />
              </div>
            ) : null}
            {!(
              audioOptions.some((o) => Boolean(o.url || o.preview_url)) ||
              Boolean(run.urls.music)
            ) ? (
              <p className="text-xs text-ash" role="status">
                „Ja“ gesperrt — zuerst „Umgebungston erzeugen“.
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={
                  busy ||
                  !(
                    audioOptions.some((o) => Boolean(o.url || o.preview_url)) ||
                    Boolean(run.urls.music)
                  )
                }
                onClick={() => decideAudio(true)}
                className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-40"
              >
                Ja — Audio passt (Kurzvorschau starten)
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => decideAudio(false)}
                className="rounded-md border border-mist/25 px-5 py-3 text-sm disabled:opacity-40"
              >
                Nein — Schritt bleibt offen
              </button>
            </div>
            {wizardGet((run.wizard ?? {}) as Record<string, unknown>, "draftError") ? (
              <p
                className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist"
                role="alert"
              >
                {friendlyDraftError(String(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "draftError")))}
              </p>
            ) : null}
            <Nav busy={busy} onBack={() => setStep(3)} hideNext />
</>
              
                );
              },
              previewPanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            {(run.generators?.length ?? 0) > 0 ? (
              <p className="text-xs leading-relaxed text-ash">
                Erzeugt mit:{" "}
                {run.generators!
                  .map((g) => `${g.artifact}: ${g.generator}`)
                  .join(" · ")}
              </p>
            ) : (
              <p className="text-xs text-ash">
                Bild/Video: Higgsfield · Musik: music_gen · Schnitt: FFmpeg
              </p>
            )}
            {wizardGet((run.wizard ?? {}) as Record<string, unknown>, "draftError") ? (
              <p
                className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist"
                role="alert"
              >
                {friendlyDraftError(String(wizardGet((run.wizard ?? {}) as Record<string, unknown>, "draftError")))}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={makePreview}
                aria-busy={
                  busy && Boolean(statusLabel?.includes("Kurzvorschau"))
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Kurzvorschau erneut rendern
              </button>
            </div>
            {(run.urls.draft_seam || run.urls.draft || run.urls.preview) ? (
              <div className="space-y-2" data-testid="media-canvas">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Nahtprüfung (≥2 Loop-Übergänge, 480p)
                </p>
                <div className="media-canvas-frame">
                  <div className="media-canvas-inner">
                    <video
                      className="aspect-video w-full bg-black object-cover"
                      controls
                      src={mediaUrl(
                        run.urls.draft_seam || run.urls.draft || run.urls.preview,
                      )}
                      poster={mediaUrl(run.urls.thumbnail)}
                    />
                  </div>
                </div>
              </div>
            ) : null}
            {run.urls.music_seam ? (
              <div className="rounded-md border border-mist/10 bg-panel p-4">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Musik-Übergang (Ende zum Anfang der 3-Min-Spur)
                </p>
                <LiveGainAudio
                  src={mediaUrl(run.urls.music_seam)!}
                  gainDb={0}
                  className="mt-3 w-full"
                />
                {typeof (run.qc as { music_seam?: { message?: string } } | null)
                  ?.music_seam?.message === "string" ? (
                  <p className="mt-2 text-xs text-ash">
                    {(run.qc as { music_seam: { message: string } }).music_seam
                      .message}
                  </p>
                ) : null}
              </div>
            ) : null}
            {run.qc && Object.keys(run.qc).length > 0 ? (
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Stat label="Prüfung" value={String(run.qc.passed)} />
                <Stat label="Dauer" value={`${Number(run.qc.duration_seconds ?? 0).toFixed(1)}s`} />
                <Stat label="Standbild" value={String(run.qc.freeze_events ?? "—")} />
                <Stat label="Stille" value={String(run.qc.silence_events ?? "—")} />
              </dl>
            ) : null}
            {!(run.urls.draft_seam || run.urls.draft || run.urls.preview) ? (
              <p className="text-xs text-ash" role="status">
                „Ja“ gesperrt — zuerst Kurzvorschau rendern (oder Audio freigeben,
                das die Vorschau mitbaut).
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={
                  busy ||
                  !(run.urls.draft_seam || run.urls.draft || run.urls.preview)
                }
                onClick={() => decidePreview(true)}
                className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Ja — Kurzvorschau freigeben
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => decidePreview(false)}
                className="rounded-md border border-mist/25 px-5 py-3 text-sm disabled:opacity-40"
              >
                Nein — Schritt bleibt offen
              </button>
            </div>
            <Nav busy={busy} onBack={() => setStep(4)} hideNext />
</>
              
                );
              },
              renderPanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            {!wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "previewApproved") ? (
              <p className="text-xs text-ash" role="status">
                1080p-Clip gesperrt — zuerst Kurzvorschau freigeben (Schritt 5).
              </p>
            ) : null}
            <p className="text-xs text-ash" data-testid="final-loop-hint">
              480p-Draft wird zum 1080p-Endclip. Voraussetzung: Kurzvorschau
              freigegeben. Erneutes Rendern ersetzt den bisherigen 1080p-Clip
              und setzt die Freigabe zurück.
            </p>
            <p className="text-xs text-ash" data-testid="final-loop-mode">
              Modus:{" "}
              {finalizeModeLabel(
                wizardGetString(
                  (run.wizard ?? {}) as Record<string, unknown>,
                  "finalizeMode",
                ) ||
                  run.status?.finalize_mode ||
                  "higgsfield_same_draft",
              )}
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy || !wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "previewApproved")}
                onClick={makeFinalLoop}
                aria-busy={
                  busy && Boolean(statusLabel?.includes("1080p-Clip"))
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-50"
              >
                {busy && statusLabel?.includes("1080p-Clip") ? (
                  <>
                    <span className="spinner" aria-hidden />
                    <span>{statusLabel}</span>
                  </>
                ) : run.urls.final_loop ? (
                  "1080p-Clip neu rendern"
                ) : (
                  "1080p-Clip rendern"
                )}
              </button>
            </div>
            {(run.urls.final_loop_seam || run.urls.final_loop) ? (
              <div className="space-y-2">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Nahtprüfung 1080p (≥2×)
                </p>
                <video
                  className="aspect-video w-full rounded-md bg-black object-cover"
                  controls
                  src={mediaUrl(run.urls.final_loop_seam || run.urls.final_loop)}
                />
              </div>
            ) : null}
            {jobBusy ? (
              <p className="text-sm text-ash" data-testid="full-job-progress">
                Fortschritt oben im Job-Panel — Prozent, Schritte und Zeit.
              </p>
            ) : null}
            {!run.urls.final_loop ? (
              <p className="text-xs text-ash" role="status">
                „Ja“ gesperrt — zuerst „1080p-Clip rendern“.
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy || !run.urls.final_loop}
                onClick={() => decideFinalLoop(true)}
                className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Ja — 1080p-Clip freigeben
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => decideFinalLoop(false)}
                className="rounded-md border border-mist/25 px-5 py-3 text-sm disabled:opacity-40"
              >
                Nein — Schritt bleibt offen
              </button>
            </div>
            {!wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "loopFinalApproved") ? (
              <p className="text-xs text-ash" role="status">
                Langvideo gesperrt — zuerst 1080p-Clip freigeben.
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={
                  busy ||
                  jobBusy ||
                  !wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "loopFinalApproved")
                }
                onClick={startFull}
                aria-busy={busy && Boolean(statusLabel?.includes("Langvideo"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Langvideo starten
              </button>
            </div>
            <Nav busy={busy} onBack={() => setStep(5)} hideNext />
</>
              
                );
              },
              outputPanel: (_panel, run) => {
                if (!run) return null;
                return (

<>
            <div
              className="space-y-4 rounded-md border border-ember/35 bg-ember/10 px-4 py-4"
              data-testid="title-image-section"
            >
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-[0.18em] text-ember">
                    Titelbild
                  </p>
                  <p className="mt-1 text-sm text-mist">
                    Drei Varianten mit Nano Banana 2.1 vom Szenen-Still —
                    Stil und Komposition im Prompt, kurzer Text (2–4 Wörter)
                    aus Nische/Thema.
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={genThumbs}
                    className="rounded-md bg-ember px-4 py-2 text-sm font-semibold text-ink disabled:opacity-50"
                  >
                    Titelbild erzeugen
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => uploadOwn("thumbnail")}
                    className="rounded-md border border-mist/25 px-4 py-2 text-sm disabled:opacity-40"
                  >
                    Eigenes Titelbild
                  </button>
                </div>
              </div>
              {thumbOptions.length > 0 ? (
                <div className="grid gap-4 sm:grid-cols-3">
                  {thumbOptions.map((opt) => {
                    const selected =
                      (wizardGet((run.wizard ?? {}) as Record<string, unknown>, "thumbnailSelected") ??
                        output?.thumbnail_selected) === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => pickThumb(opt.id)}
                        className={`overflow-hidden rounded-md border text-left transition ${
                          selected
                            ? "border-ember"
                            : "border-mist/15 hover:border-mist/40"
                        }`}
                      >
                        <img
                          key={`${opt.id}-${opt.cache_bust ?? ""}`}
                          src={mediaUrl(opt.url, opt.cache_bust)}
                          alt={opt.label}
                          className="aspect-video w-full object-cover"
                        />
                        <div className="px-3 py-3">
                          <p className="font-medium text-mist">{opt.label}</p>
                          {opt.is_sample ? (
                            <p className="mt-1 text-xs text-ember">
                              Beispieldaten
                            </p>
                          ) : null}
                        </div>
                      </button>
                    );
                  })}
                </div>
              ) : run.urls.thumbnail ? (
                <img
                  src={mediaUrl(run.urls.thumbnail)}
                  alt="Aktuelles Titelbild"
                  className="aspect-video w-full max-w-xl rounded-md object-cover"
                />
              ) : (
                <p className="text-sm text-ash">
                  Noch kein Titelbild — „Titelbild erzeugen“ oder eigenes
                  hochladen.
                </p>
              )}
            </div>
            {wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "isSampleRun") && !wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "allowSampleExport") ? (
              <div className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm">
                <p className="text-mist">
                  Dieser Run enthält Beispieldaten. Export nur nach bewusster Testlauf-Freigabe.
                </p>
                <button
                  type="button"
                  disabled={busy}
                  className="mt-3 rounded-md border border-mist/25 px-4 py-2 text-sm"
                  onClick={() =>
                    wrap(async () => {
                      const updated = await api.allowSampleExport(run.run_id, true);
                      setRun(updated);
                      const out = await api.output(run.run_id, true);
                      setOutput(out);
                    }, "Testlauf-Export freigeben…")
                  }
                >
                  Testlauf-Export freigeben
                </button>
              </div>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  wrap(async () => {
                    const out = await api.output(
                      run.run_id,
                      Boolean(wizardGetBool((run.wizard ?? {}) as Record<string, unknown>, "allowSampleExport")),
                    );
                    setOutput(out);
                  }, "Ausgabe laden…")
                }
                className="inline-flex items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm disabled:opacity-40"
              >
                {busy && statusLabel?.includes("Ausgabe") ? (
                  <>
                    <span className="spinner" aria-hidden />
                    {statusLabel}
                  </>
                ) : (
                  "Ausgabe aktualisieren"
                )}
              </button>
            )}
            {output ? (
              <div className="space-y-4">
                {output.is_sample ? (
                  <p className="text-xs uppercase tracking-[0.18em] text-ember">
                    Beispieldaten-Export
                  </p>
                ) : null}
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <h2 className="text-xs uppercase tracking-[0.18em] text-ash">Titel</h2>
                    <p className="mt-1 font-display text-2xl text-glow">{output.title}</p>
                  </div>
                  <button
                    type="button"
                    className="rounded-md border border-mist/25 px-3 py-1.5 text-xs text-mist hover:border-mist/50"
                    onClick={() =>
                      void navigator.clipboard.writeText(output.title.trim())
                    }
                  >
                    Titel kopieren
                  </button>
                </div>
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-xs uppercase tracking-[0.18em] text-ash">
                      Beschreibung
                    </h2>
                    <button
                      type="button"
                      className="rounded-md border border-mist/25 px-3 py-1.5 text-xs text-mist hover:border-mist/50"
                      onClick={() =>
                        void navigator.clipboard.writeText(output.description.trim())
                      }
                    >
                      Beschreibung kopieren
                    </button>
                  </div>
                  <pre className="mt-2 whitespace-pre-wrap font-sans text-sm text-mist">
                    {output.description}
                  </pre>
                </div>
                <div>
                  <h2 className="mb-2 text-xs uppercase tracking-[0.18em] text-ash">
                    Dateien herunterladen
                  </h2>
                  <ul className="space-y-2">
                    {output.files.map((f) => (
                      <li
                        key={f.name}
                        className="flex flex-wrap items-center justify-between gap-3 border border-mist/10 px-3 py-2"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-mist">{f.name}</p>
                          <p className="text-xs text-ash">
                            {f.size >= 1024 * 1024
                              ? `${(f.size / (1024 * 1024)).toFixed(1)} MB`
                              : `${Math.round(f.size / 1024)} KB`}
                          </p>
                        </div>
                        <a
                          className="shrink-0 rounded-md border border-ember/50 bg-ember/15 px-3 py-1.5 text-sm text-ember hover:bg-ember/25"
                          href={mediaUrl(f.url)}
                          download={f.name}
                        >
                          Herunterladen
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>

                <p className="text-sm text-ash">{output.note}</p>
              </div>
            ) : (
              <p className="text-ash">Ausgabe wird geladen…</p>
            )}

            {/* Always visible on step 7 — not gated on output load */}
            <div
              data-testid="youtube-publish-panel"
              className="space-y-4 border border-mist/15 bg-panel/40 px-4 py-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-xs uppercase tracking-[0.18em] text-ash">
                  YouTube veröffentlichen
                </h2>
                <span
                  className={`rounded-md border px-2.5 py-1 text-xs ${
                    ytOAuth?.authorized
                      ? "border-ember/50 bg-ember/15 text-ember"
                      : ytOAuth?.configured
                        ? "border-mist/25 text-mist"
                        : "border-ash/40 text-ash"
                  }`}
                >
                  {!ytOAuth
                    ? "Status wird geladen…"
                    : ytOAuth.authorized
                      ? "Verbunden · Refresh-Token gespeichert"
                      : ytOAuth.configured
                        ? "Nicht verbunden · Autorisierung nötig"
                        : "OAuth-Client fehlt"}
                </span>
              </div>
              <p
                className="text-sm text-mist"
                role="status"
                data-testid="youtube-publish-status"
              >
                {youtubeStatusLine({
                  oauth: ytOAuth,
                  approved: ytPublishApproved,
                  busy,
                  statusLabel,
                  resultUrl: ytResult?.url,
                  platformStatus: publishPlatforms.find(
                    (p) => p.target === "youtube",
                  )?.publish_status,
                  platformError: publishPlatforms.find(
                    (p) => p.target === "youtube",
                  )?.error?.message,
                  errorText: error,
                })}
              </p>

              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  <p className="text-xs uppercase tracking-[0.18em] text-ash">
                    Video-Vorschau
                  </p>
                  {ytPrepare?.video_url ? (
                    <video
                      key={ytPrepare.video_url}
                      className="aspect-video w-full rounded border border-mist/15 bg-ink object-cover"
                      controls
                      preload="metadata"
                      src={mediaUrl(ytPrepare.video_url)}
                    />
                  ) : (
                    <div className="flex aspect-video items-center justify-center rounded border border-dashed border-mist/20 text-sm text-ash">
                      Kein 1080p-Video — Endclip oder Langvideo erzeugen
                    </div>
                  )}
                  <p className="text-xs text-ash">
                    {ytPrepare?.video
                      ? `${ytPrepare.video.name ?? "—"} · ${
                          ytPrepare.video.quality ?? "?"
                        }${
                          ytPrepare.video.height
                            ? ` · ${ytPrepare.video.height}p`
                            : ""
                        }${
                          ytPrepare.video.acceptable
                            ? " · Upload-Qualität ok"
                            : " · niedrige Qualität"
                        }`
                      : "Keine Upload-Datei gewählt"}
                  </p>
                </div>
                <div className="space-y-2">
                  <p className="text-xs uppercase tracking-[0.18em] text-ash">
                    Titelbild
                  </p>
                  {youtubeThumbSrc ? (
                    <img
                      key={youtubeThumbSrc}
                      src={youtubeThumbSrc}
                      alt="YouTube-Titelbild"
                      className="aspect-video w-full rounded border border-mist/15 object-cover"
                    />
                  ) : (
                    <div className="flex aspect-video items-center justify-center rounded border border-dashed border-mist/20 text-sm text-ash">
                      Kein Titelbild
                    </div>
                  )}
                </div>
              </div>

              {(ytPrepare?.warnings?.length ?? 0) > 0 ? (
                <ul className="space-y-1 rounded border border-ember/25 bg-ember/5 px-3 py-2 text-xs text-mist">
                  {ytPrepare!.warnings.map((w) => (
                    <li key={w.slice(0, 48)}>· {w}</li>
                  ))}
                </ul>
              ) : null}

              <div className="space-y-3">
                <label className="block text-xs text-ash">
                  Titel
                  <input
                    className="mt-1 w-full rounded border border-mist/20 bg-ink px-3 py-2 text-sm text-mist"
                    value={ytTitle}
                    maxLength={100}
                    onChange={(e) => setYtTitle(e.target.value)}
                  />
                </label>
                <label className="block text-xs text-ash">
                  Beschreibung
                  <textarea
                    className="mt-1 min-h-28 w-full rounded border border-mist/20 bg-ink px-3 py-2 text-sm text-mist"
                    value={ytDescription}
                    onChange={(e) => setYtDescription(e.target.value)}
                  />
                </label>
                <label className="block text-xs text-ash">
                  Tags (Komma-getrennt)
                  <input
                    className="mt-1 w-full rounded border border-mist/20 bg-ink px-3 py-2 text-sm text-mist"
                    value={ytTags}
                    onChange={(e) => setYtTags(e.target.value)}
                    placeholder="sleep, ambient, rain"
                  />
                </label>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  data-testid="youtube-connect-btn"
                  disabled={busy || ytOAuth?.authorized === true}
                  onClick={() => void connectYouTube()}
                  className="rounded-md border border-mist/30 bg-mist/10 px-4 py-2 text-sm text-mist hover:border-mist/50 hover:bg-mist/15 disabled:opacity-40"
                >
                  {busy && statusLabel?.includes("autorisieren")
                    ? statusLabel
                    : ytOAuth?.authorized
                      ? "YouTube verbunden"
                      : "YouTube verbinden"}
                </button>
                <label className="text-xs text-ash">
                  Sichtbarkeit{" "}
                  <select
                    className="ml-1 rounded border border-mist/20 bg-ink px-2 py-1 text-mist"
                    value={ytPrivacy}
                    onChange={(e) =>
                      setYtPrivacy(
                        e.target.value as "private" | "unlisted" | "public",
                      )
                    }
                  >
                    <option value="private">Privat</option>
                    <option value="unlisted">Unlisted</option>
                    <option value="public">Öffentlich</option>
                  </select>
                </label>
                <label className="flex items-center gap-2 text-xs text-ash">
                  <input
                    type="checkbox"
                    checked={ytAllowLowQuality}
                    onChange={(e) => setYtAllowLowQuality(e.target.checked)}
                  />
                  Kurzvorschau erlauben (niedrige Qualität)
                </label>
                <div className="flex flex-wrap items-center gap-2 text-sm text-mist">
                  <span className="text-xs uppercase tracking-[0.18em] text-ash">
                    Upload freigeben
                  </span>
                  <button
                    type="button"
                    data-testid="youtube-approve-yes"
                    disabled={busy}
                    onClick={() =>
                      wrap(async () => {
                        if (!run) return;
                        const updated = await api.youtubeApprovePublish(
                          run.run_id,
                          true,
                        );
                        setRun(updated);
                        setYtPublishApproved(true);
                      }, "Upload-Freigabe…")
                    }
                    className={`rounded-md border px-3 py-1.5 text-sm ${
                      ytPublishApproved
                        ? "border-ember/60 bg-ember/20 text-ember"
                        : "border-mist/25 text-mist hover:border-ember/40"
                    }`}
                  >
                    Ja
                  </button>
                  <button
                    type="button"
                    data-testid="youtube-approve-no"
                    disabled={busy}
                    onClick={() =>
                      wrap(async () => {
                        if (!run) return;
                        const updated = await api.youtubeApprovePublish(
                          run.run_id,
                          false,
                        );
                        setRun(updated);
                        setYtPublishApproved(false);
                      }, "Freigabe zurücknehmen…")
                    }
                    className={`rounded-md border px-3 py-1.5 text-sm ${
                      !ytPublishApproved
                        ? "border-mist/40 text-mist"
                        : "border-mist/25 text-ash hover:border-mist/40"
                    }`}
                  >
                    Nein
                  </button>
                  <span className="text-xs text-ash">
                    {ytPublishApproved
                      ? "Freigegeben — Upload erlaubt"
                      : "Ohne Ja kein Upload"}
                  </span>
                </div>
                {!ytOAuth?.authorized ? (
                  <p
                    className="w-full text-xs text-ember"
                    role="status"
                    data-testid="youtube-oauth-blocked"
                  >
                    Upload gesperrt —{" "}
                    {!ytOAuth || ytOAuth.configured === false
                      ? "OAuth-Client fehlt (YOUTUBE_OAUTH_CLIENT_ID / SECRET). Kein Fake-Publish."
                      : "YouTube verbinden (OAuth). Kein Fake-Publish."}
                  </p>
                ) : null}
                <button
                  type="button"
                  data-testid="youtube-publish-btn"
                  disabled={
                    busy ||
                    !ytPublishApproved ||
                    !ytOAuth?.authorized ||
                    (!ytPrepare?.video?.acceptable && !ytAllowLowQuality)
                  }
                  onClick={() => void publishToYouTube()}
                  className="rounded-md border border-ember/60 bg-ember/20 px-4 py-2 text-sm text-ember hover:bg-ember/30 disabled:opacity-40"
                >
                  {busy && statusLabel?.includes("hochladen")
                    ? statusLabel
                    : "Auf YouTube veröffentlichen"}
                </button>
                {ytOAuth?.authorized ? (
                  <button
                    type="button"
                    disabled={busy}
                    className="rounded-md border border-mist/25 px-3 py-1.5 text-xs text-ash"
                    onClick={() =>
                      wrap(async () => {
                        await api.youtubeOAuthDisconnect();
                        setYtOAuth(await api.youtubeOAuthStatus());
                        setYtResult(null);
                      }, "YouTube trennen…")
                    }
                  >
                    Trennen
                  </button>
                ) : null}
                <button
                  type="button"
                  className="rounded-md border border-mist/25 px-3 py-1.5 text-xs text-mist"
                  onClick={() => setYtSetupOpen((v) => !v)}
                >
                  {ytSetupOpen ? "Setup ausblenden" : "OAuth-Setup zeigen"}
                </button>
              </div>

              {ytOAuth ? (
                <p className="text-xs text-ash">
                  {ytOAuth.authorized
                    ? "Konto autorisiert — Refresh-Token lokal unter cache/youtube_oauth/"
                    : ytOAuth.configured
                      ? "Client gesetzt — noch kein Refresh-Token (Button „Mit YouTube verbinden“)."
                      : "Kein OAuth-Client — Publish/Verbinden blockiert."}
                  {" · "}Redirect: {ytOAuth.redirect_uri}
                </p>
              ) : null}
              {(ytSetupOpen || (ytOAuth && !ytOAuth.configured)) && (
                <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded border border-ember/30 bg-ink/80 p-3 text-xs text-mist">
                  {ytOAuth?.setup_help ||
                    `YouTube-Upload braucht OAuth-Client-ID und -Secret in .env
(YOUTUBE_OAUTH_CLIENT_ID / YOUTUBE_OAUTH_CLIENT_SECRET).
Redirect URI: ${ytOAuth?.redirect_uri ?? "http://127.0.0.1:4317/api/youtube/oauth/callback"}
Scope: youtube.upload — getrennt vom Recherche-API-Key (YOUTUBE_API_KEY).`}
                </pre>
              )}
              {ytResult?.url ? (
                <div className="space-y-1 rounded border border-mist/15 px-3 py-2 text-sm text-mist">
                  <p>
                    Hochgeladen:{" "}
                    <a
                      className="text-ember underline"
                      href={ytResult.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {ytResult.url}
                    </a>
                    {ytResult.studio_url ? (
                      <>
                        {" · "}
                        <a
                          className="text-ember underline"
                          href={ytResult.studio_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Studio
                        </a>
                      </>
                    ) : null}
                  </p>
                  <p className="text-xs text-ash">
                    {[
                      ytResult.privacy_status,
                      ytResult.quality || ytResult.source_quality,
                      ytResult.file_name,
                      ytResult.thumbnail_set === true
                        ? "Titelbild gesetzt"
                        : ytResult.thumbnail_set === false
                          ? `Titelbild fehlgeschlagen${
                              ytResult.thumbnail_error
                                ? `: ${ytResult.thumbnail_error}`
                                : ""
                            }`
                          : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
              ) : null}
            </div>

            <div
              data-testid="multi-publish-panel"
              className="space-y-4 border border-mist/15 bg-panel/40 px-4 py-4"
            >
              <h2 className="text-xs uppercase tracking-[0.18em] text-ash">
                Weitere Plattformen
              </h2>
              <p className="text-sm text-ash">
                Instagram, TikTok, Spotify und Shopify — jeweils erst
                Ja-Freigabe, dann Publish. IG/TikTok bekommen automatisch 9:16.
                Tokens in .env; ohne Config bleibt der Button inaktiv.
              </p>
              <div className="space-y-3">
                {publishPlatforms
                  .filter((p) => p.target !== "youtube")
                  .map((p) => (
                    <div
                      key={p.target}
                      className="flex flex-wrap items-center gap-3 border-b border-mist/10 pb-3"
                    >
                      <div className="min-w-[8rem]">
                        <p className="font-medium text-mist">{p.label}</p>
                        <p className="text-xs text-ash">
                          {(() => {
                            const st = formatPublishStatus(p.publish_status);
                            return (
                              <>
                                Status: {st.text}
                                {st.known ? ` · ${st.code}` : ""}
                                {!p.configured ? " · nicht konfiguriert" : ""}
                                {p.external_id ? ` · ID ${p.external_id}` : ""}
                              </>
                            );
                          })()}
                        </p>
                        {p.external_url ? (
                          <a
                            className="text-xs text-ember underline"
                            href={p.external_url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            Öffnen
                          </a>
                        ) : null}
                        {p.error?.message ? (
                          <p className="text-xs text-ember">{p.error.message}</p>
                        ) : null}
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          wrap(async () => {
                            if (!run) return;
                            const s = await api.publishApprove(
                              run.run_id,
                              p.target,
                              true,
                            );
                            setPublishPlatforms(s.platforms ?? []);
                          }, `${p.label} freigeben…`)
                        }
                        className={`rounded-md border px-3 py-1.5 text-sm ${
                          p.approved
                            ? "border-ember/60 bg-ember/20 text-ember"
                            : "border-mist/25 text-mist"
                        }`}
                      >
                        Ja
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          wrap(async () => {
                            if (!run) return;
                            const s = await api.publishApprove(
                              run.run_id,
                              p.target,
                              false,
                            );
                            setPublishPlatforms(s.platforms ?? []);
                          }, `${p.label} Freigabe zurück…`)
                        }
                        className="rounded-md border border-mist/25 px-3 py-1.5 text-sm text-ash"
                      >
                        Nein
                      </button>
                      <button
                        type="button"
                        disabled={
                          busy ||
                          !p.approved ||
                          !p.configured ||
                          p.publish_status === "publishing" ||
                          p.publish_status === "queued"
                        }
                        onClick={() =>
                          wrap(async () => {
                            if (!run) return;
                            const res = await api.publishPlatform(
                              run.run_id,
                              p.target,
                              {
                                confirmed: true,
                                title: ytTitle.trim() || undefined,
                                description: ytDescription.trim() || undefined,
                                allow_low_quality: ytAllowLowQuality,
                              },
                            );
                            if (res.run) setRun(res.run);
                            if (res.status && typeof res.status === "object") {
                              const st = res.status as {
                                platforms?: typeof publishPlatforms;
                              };
                              if (st.platforms) setPublishPlatforms(st.platforms);
                            } else {
                              const fresh = await api.publishStatus(run.run_id);
                              setPublishPlatforms(fresh.platforms ?? []);
                            }
                          }, `${p.label} publish…`)
                        }
                        className="rounded-md border border-ember/50 bg-ember/15 px-3 py-1.5 text-sm text-ember disabled:opacity-40"
                      >
                        Veröffentlichen
                      </button>
                    </div>
                  ))}
                {publishPlatforms.filter((p) => p.target !== "youtube").length ===
                0 ? (
                  <p className="text-sm text-ash">Status wird geladen…</p>
                ) : null}
              </div>
            </div>

            <Nav busy={busy} onBack={() => setStep(6)} hideNext />
</>
              
                );
              }
            }}
          />
        ) : null}
          </div>

          {mainPanel === "pipeline" ? (
            <div
              className="flex min-w-0 flex-col gap-3"
              data-testid="step-tools"
            >
              <CollapsibleCard
                title="Job Progress"
                description={(() => {
                  if (error && !busy) {
                    return errorStep
                      ? `Fehler · ${errorStep}`
                      : "Fehler — aufklappen für Details";
                  }
                  if (!busy) {
                    return "Bereit — Start über die Schritt-Aktionen";
                  }
                  const step =
                    statusLabel ||
                    jobProgressStep ||
                    activity.progressStep ||
                    activity.label ||
                    "Job läuft";
                  const pct =
                    jobBusy && typeof jobProgress === "number"
                      ? jobProgress
                      : activity.progressPercent;
                  const pctLabel =
                    typeof pct === "number" && Number.isFinite(pct) && pct > 0
                      ? ` · ${formatProgressPercent(pct)}`
                      : "";
                  return `${step}${pctLabel}`;
                })()}
                defaultOpen={false}
                data-testid="job-progress-card"
                headerActions={
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs tabular-nums ${
                      busy
                        ? "bg-ember text-ink"
                        : error
                          ? "bg-red-500/80 text-ink"
                          : "bg-panel text-ash ring-1 ring-mist/15"
                    }`}
                  >
                    {busy
                      ? (() => {
                          const pct =
                            jobBusy && typeof jobProgress === "number"
                              ? jobProgress
                              : activity.progressPercent;
                          return typeof pct === "number" &&
                            Number.isFinite(pct) &&
                            pct > 0
                            ? formatProgressPercent(pct)
                            : "läuft";
                        })()
                      : error
                        ? "fehler"
                        : formatProgressPercent(
                            ((Math.max(1, Math.min(7, step)) - 1) / 7) * 100 +
                              100 / 14,
                          )}
                  </span>
                }
              >
                <div className="p-4">
                  <JobProgressPanel
                    activity={activity}
                    pendingAction={pendingAction}
                    fullJob={
                      jobBusy || jobId
                        ? {
                            busy: jobBusy,
                            status: jobStatus,
                            progress: jobProgress,
                            step: jobProgressStep,
                            jobId,
                            startedAt: jobStartedAt,
                            onAbort: abortFullJobPoll,
                          }
                        : null
                    }
                    progressSections={
                      jobBusy
                        ? jobProgressSections || activity.progressSections
                        : activity.progressSections
                    }
                    progressSectionEtas={
                      jobBusy
                        ? jobProgressSectionEtas || activity.progressSectionEtas
                        : activity.progressSectionEtas
                    }
                    etaSeconds={displayEtaSeconds}
                    onCancelJob={
                      activity.busy && activity.jobId
                        ? abortPipelineJob
                        : undefined
                    }
                    error={error}
                    errorStep={errorStep}
                    errorElapsedMs={errorElapsedMs}
                    onDismissError={dismissError}
                  />
                  {!busy && !error ? (
                    <p className="text-sm text-ash">
                      Kein aktiver Job. Pipeline-Aktionen starten den Fortschritt.
                    </p>
                  ) : null}
                </div>
              </CollapsibleCard>

              <ActivityLog
                activity={activity}
                pendingAction={pendingAction}
                jobBusy={jobBusy}
                jobStatus={jobStatus}
                jobProgressStep={jobProgressStep}
                jobProgress={jobProgress}
                error={error}
              />
            </div>
          ) : null}
        </div>
      </main>
    </div>
  );
}


function ServicesMenu({
  access,
  open,
  onToggle,
  ytQuotaFresh,
  onDismissYtQuota,
}: {
  access: AccessStatus | null;
  open: boolean;
  onToggle: () => void;
  ytQuotaFresh: boolean;
  onDismissYtQuota: () => void;
}) {
  const missingRequired = access?.missing_required?.length ?? 0;
  const ytErr = access?.youtube_api?.ok === false ? access.youtube_api : null;
  const isQuota =
    Number(ytErr?.http_status) === 429 ||
    /quota|rate.?limit/i.test(String(ytErr?.error_reason || ytErr?.message || ""));

  let summary = "Dienste…";
  let summaryTone = "bg-panel text-ash hover:text-mist";
  let StatusIcon = Gauge;
  if (access) {
    if (missingRequired > 0) {
      summary = `${missingRequired} fehlen`;
      summaryTone = "bg-ember/15 text-ember hover:bg-ember/25";
      StatusIcon = AlertTriangle;
    } else if (ytQuotaFresh) {
      summary = "YT Quota";
      summaryTone = "bg-panel text-ash hover:text-mist";
      StatusIcon = Gauge;
    } else if (access.all_required_set) {
      summary = "Dienste ok";
      summaryTone = "bg-panel text-mist/80 hover:text-mist";
      StatusIcon = CheckCircle2;
    } else {
      summary = "Dienste";
      StatusIcon = Gauge;
    }
  }

  return (
    <div className="relative">
      <button
        type="button"
        data-testid="services-menu-toggle"
        aria-expanded={open}
        onClick={onToggle}
        title={summary}
        aria-label={summary}
        className={`inline-flex items-center justify-center rounded-md p-2 text-xs font-medium transition ${summaryTone}`}
      >
        <StatusIcon className="size-4" aria-hidden />
        <span className="sr-only">{summary}</span>
      </button>
      {open ? (
        <div
          className="absolute right-0 z-30 mt-2 w-[min(22rem,calc(100vw-2rem))] rounded-md border border-mist/15 bg-ink p-3 shadow-lg"
          role="status"
          data-testid="services-menu"
        >
          {!access ? (
            <p className="text-xs text-ash">Zugänge werden geprüft…</p>
          ) : (
            <ul className="space-y-1.5">
              {access.items.map((item) => {
                const isYt = item.id === "youtube_api" || /youtube data/i.test(item.name);
                const ytSoft =
                  isYt && ytErr && isQuota
                    ? ytQuotaFresh
                      ? "Quota heute"
                      : "ok*"
                    : null;
                const ok = item.set && !(isYt && ytErr && !isQuota);
                return (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-3 text-xs"
                    title={item.detail}
                  >
                    <span className="text-mist">{item.name}</span>
                    <span
                      className={
                        ytSoft === "Quota heute"
                          ? "text-ash"
                          : ok || ytSoft === "ok*"
                            ? "text-mist/70"
                            : item.required
                              ? "text-ember"
                              : "text-ash"
                      }
                    >
                      {ytSoft ?? (item.set ? "ok" : "fehlt")}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          {ytQuotaFresh ? (
            <div className="mt-3 border-t border-mist/10 pt-2">
              <p className="text-[11px] text-ash">
                YouTube Data API: Tagesquota (HTTP 429). Recherche später erneut —
                Upload-OAuth ist getrennt.
              </p>
              <button
                type="button"
                className="mt-1.5 text-[11px] text-mist underline"
                onClick={onDismissYtQuota}
              >
                Hinweis ausblenden
              </button>
            </div>
          ) : null}
          {access && missingRequired > 0 ? (
            <p className="mt-2 text-[11px] text-ash">
              Pflichtzugänge fehlen — siehe .env / Verbindungen.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function Nav({
  onBack,
  onNext,
  nextLabel,
  hideNext,
  disabledNext,
  busy,
}: {
  onBack?: () => void;
  onNext?: () => void;
  nextLabel?: string;
  hideNext?: boolean;
  disabledNext?: boolean;
  busy?: boolean;
}) {
  return (
    <div className="flex flex-wrap gap-3 pt-4">
      {onBack ? (
        <button
          type="button"
          disabled={busy}
          onClick={onBack}
          className="rounded-md border border-mist/20 px-4 py-2 text-sm"
        >
          Zurück
        </button>
      ) : null}
      {!hideNext && onNext ? (
        <button
          type="button"
          disabled={busy || disabledNext}
          onClick={onNext}
          className="rounded-md bg-ember px-4 py-2 text-sm font-semibold text-ink disabled:opacity-40"
        >
          {nextLabel ?? "Weiter"}
        </button>
      ) : null}
    </div>
  );
}

/** Einheitliche Schritt-Hülle: volle Breite, Titel links, Status rechts. */
function StepShell({
  stepId,
  title,
  description,
  status,
  testId,
  children,
}: {
  stepId: number;
  title: string;
  description?: string;
  status: string;
  testId?: string;
  children: ReactNode;
}) {
  return (
    <section
      className="w-full animate-rise space-y-6"
      data-testid={testId}
      data-step={stepId}
    >
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-mist/10 pb-4">
        <div className="min-w-0 flex-1">
          <h1 className="font-heading text-3xl font-semibold tracking-tight text-mist">
            {stepId} · {title}
          </h1>
          {description ? (
            <p className="mt-2 max-w-3xl text-sm text-ash">{description}</p>
          ) : null}
        </div>
        <p
          className="shrink-0 rounded-md border border-mist/15 bg-panel/60 px-3 py-1.5 text-xs uppercase tracking-[0.14em] text-ash"
          data-testid={`step-${stepId}-status`}
        >
          {status}
        </p>
      </header>
      {children}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-[0.18em] text-ash">{label}</dt>
      <dd className="mt-1 font-display text-xl text-mist">{value}</dd>
    </div>
  );
}
