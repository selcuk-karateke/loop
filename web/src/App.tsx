import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { flushSync } from "react-dom";
import {
  api,
  clearActivityError,
  getActivity,
  mediaUrl,
  pipelineProgress,
  setActivityError,
  subscribeActivity,
  type AccessStatus,
  type AudioOption,
  type Niche,
  type NicheCheck,
  type ResearchPreview,
  type RunPayload,
  type SceneOption,
  type ThumbOption,
  type YouTubePrepare,
  type YouTubePublishResult,
} from "./api";
import { ActivityLog } from "./chrome/ActivityLog";
import { CollapsibleCard } from "./chrome/CollapsibleCard";
import { StartHereZone } from "./chrome/StartHereZone";
import { STAGE_COPY } from "./chrome/stageCopy";
import { JobProgressPanel } from "./JobProgress";

const STAGES = [
  { id: 1, title: "Thema & Look" },
  { id: 2, title: "Recherche" },
  { id: 3, title: "Szene wählen" },
  { id: 4, title: "Audio prüfen" },
  { id: 5, title: "30s-Draft" },
  { id: 6, title: "Final + Full" },
  { id: 7, title: "Ausgabe" },
] as const;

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
      "Seedance-Videoloop fehlt — meist MCP-Timeout (Inbox wartet auf Result) " +
      "oder Higgsfield nicht verbunden. Unter Verbindungen MCP autorisieren, " +
      "dann „Ambiente-Audio erzeugen“ erneut — oder Testmodus für Sample-Loop."
    );
  }
  if (/MCP-Job .+ Timeout|MCP-Timeout|mcp_inbox/i.test(msg)) {
    return (
      "Seedance per MCP abgelaufen (Timeout/Inbox). " +
      "Kein reiner UI-Fehler — Higgsfield-MCP verbinden oder Inbox-Result ablegen."
    );
  }
  return msg.replace(/^Audio ok,\s*/i, "");
}

/** Human labels for audio option rows coming from the API. */
function audioOptionLabel(opt: { label?: string; kind?: string }): string {
  const raw = (opt.label || "").trim();
  if (/piano-layer/i.test(raw) || raw === "Klavier-Layer") {
    return raw.replace(/Piano-Layer/i, "Klavier-Layer");
  }
  if (opt.kind === "music" && /unter Ambient/i.test(raw)) {
    return "Klavier-Layer";
  }
  return raw || (opt.kind === "music" ? "Klavier-Layer" : "Audio");
}

/** <audio> whose volume tracks a live gain_db (preview only; mix still uses API). */
function LiveGainAudio({
  src,
  gainDb,
  className = "mt-3 w-full",
}: {
  src: string;
  gainDb: number;
  className?: string;
}) {
  const ref = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.volume = dbToLinearVolume(gainDb);
  }, [gainDb, src]);
  return (
    <audio
      ref={ref}
      className={className}
      controls
      preload="metadata"
      src={src}
      onLoadedMetadata={(e) => {
        e.currentTarget.volume = dbToLinearVolume(gainDb);
      }}
      onPlay={(e) => {
        e.currentTarget.volume = dbToLinearVolume(gainDb);
      }}
    />
  );
}

export default function App() {
  const activity = useSyncExternalStore(subscribeActivity, getActivity, getActivity);
  const [step, setStep] = useState(1);
  const [lookOptions, setLookOptions] = useState<string[]>([]);
  const [looksSource, setLooksSource] = useState<string | null>(null);
  const [lookSuggestionsOpen, setLookSuggestionsOpen] = useState(false);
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
  const [nicheCheck, setNicheCheck] = useState<NicheCheck | null>(null);
  const [topicPreview, setTopicPreview] = useState<ResearchPreview | null>(
    null,
  );
  const [topicAccepted, setTopicAccepted] = useState(false);
  const [run, setRun] = useState<RunPayload | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number | null>(null);
  const [jobProgressStep, setJobProgressStep] = useState<string | null>(null);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobStartedAt, setJobStartedAt] = useState<number | null>(null);
  /** AbortController for the active Langvideo job poll — button can stop it. */
  const jobPollAbortRef = useRef<AbortController | null>(null);
  /** Immediate UI label — set with flushSync on click, before any await. */
  const [pendingAction, setPendingAction] = useState<string | null>(null);

  const busy = Boolean(pendingAction) || activity.busy || jobBusy;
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
  const [uploadsOpen, setUploadsOpen] = useState(false);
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
      })
      .catch((e: Error) => setLocalError(e.message));
    api.access().then(setAccess).catch(() => {
      /* health may already carry access */
    });
    // Struktur zuerst (kein YouTube-Quota-Hang) — Live-Scores nur auf Knopfdruck
    api
      .listNiches({ live: false, force: false })
      .then((res) => {
        setNiches(res.niches ?? []);
        setNichesLiveMeta(res.live_scores ?? null);
      })
      .catch(() => {
        setNiches([]);
        setNichesLiveMeta({
          ok: false,
          error_message: "Nischen konnten nicht geladen werden.",
        });
      });
    const applyRun = (latest: Awaited<ReturnType<typeof api.preferredRun>>) => {
      setRun(latest);
      const gain = (latest.wizard as { music_gain_db?: number } | undefined)
        ?.music_gain_db;
      if (typeof gain === "number") setMusicGainDb(gain);
      setTopic(latest.topic || "");
      setLook(latest.look || "");
      if (latest.duration_minutes) setMinutes(latest.duration_minutes);
      const wizStep = Number(
        (latest.wizard as { step?: number } | undefined)?.step,
      );
      if (Number.isFinite(wizStep) && wizStep >= 1 && wizStep <= 7) {
        setStep(Math.floor(wizStep));
      }
      // Langvideo-Job fortsetzen, auch wenn wizard.step schon 7 ist
      const fullJob = (latest.wizard as { full_job_id?: string } | undefined)
        ?.full_job_id;
      if (fullJob && Math.floor(wizStep) >= 6) {
        void api
          .job(fullJob)
          .then((job) => {
            if (job.status === "queued" || job.status === "running") {
              setStep(6);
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
                job.progress_step || job.step || "Final-Mix läuft",
              );
            }
          })
          .catch(() => undefined);
      }
    };
    api
      .preferredRun()
      .then(applyRun)
      .catch(() => {
        /* no prior run — fine */
      });
    api
      .listRuns()
      .then((res) => setPriorRuns(res.runs ?? []))
      .catch(() => setPriorRuns([]));
  }, []);

  const runNicheCheck = async (chosenTopic: string) => {
    const t = chosenTopic.trim();
    if (!t) {
      setNicheCheck(null);
            return null;
    }
    try {
      const check = await api.checkNiche({ topic: t });
      setNicheCheck(check);
            if (check.matched_niche_id) {
        setSelectedNicheId(check.matched_niche_id);
      }
      return check;
    } catch (e) {
      setLocalError(e instanceof Error ? e.message : String(e));
      return null;
    }
  };

  const loadLooksForTopic = async (chosenTopic: string, seedLook?: string) => {
    const t = chosenTopic.trim();
    if (!t) {
      setLookOptions([]);
      setLooksSource(null);
      return;
    }
    try {
      clearActivityError();
      setLocalError(null);
      // Max. 1 Vorschlag — keine Chip-Leiste mit vielen Looks
      const res = await api.generateLooks({ topic: t, count: 1 });
      const first = (res.looks ?? []).map((l) => l.trim()).find(Boolean);
      const seed = seedLook?.trim() || "";
      const chosen = first || seed;
      setLookOptions(chosen ? [chosen] : []);
      setLooksSource(res.source ?? null);
      setLookSuggestionsOpen(Boolean(chosen));
      if (!look.trim() && chosen) setLook(chosen);
      if (res.error) setLocalError(res.error);
    } catch (e) {
      setLookOptions(seedLook?.trim() ? [seedLook.trim()] : []);
      setLooksSource("error");
      setLocalError(e instanceof Error ? e.message : String(e));
    }
  };

  const goToStep = (id: number) => {
    if (busy) return;
    setStep(id);
    if (!run) {
      void api
        .preferredRun()
        .then((latest) => {
          setRun(latest);
          const gain = (latest.wizard as { music_gain_db?: number } | undefined)
            ?.music_gain_db;
          if (typeof gain === "number") setMusicGainDb(gain);
        })
        .catch(() =>
          setLocalError("Kein vorhandener Run — zuerst Schritt 1 starten."),
        );
    }
  };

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
        if (job.status === "completed") {
          setJobProgress(100);
          setJobProgressStep(stepLabel || "Langvideo fertig");
          const fresh = await api.getRun(run!.run_id);
          if (cancelled || ac.signal.aborted) return;
          setRun(fresh);
          const out = await api.output(fresh.run_id);
          if (cancelled || ac.signal.aborted) return;
          setOutput(out);
          setStep(7);
          stopPoll();
          return;
        }
        if (job.status === "failed") {
          const failStep =
            job.progress_step || job.step || "Langvideo fehlgeschlagen";
          setJobProgressStep(failStep);
          const msg = job.error ?? "Full-Render fehlgeschlagen";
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
  }, [jobId, run]);

  const abortFullJobPoll = () => {
    jobPollAbortRef.current?.abort();
    jobPollAbortRef.current = null;
    setJobBusy(false);
    setJobId(null);
    setJobStatus(null);
    setJobStartedAt(null);
    setJobProgressStep("Abgebrochen");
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
            job.progress_step || job.step || "Final-Mix läuft",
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
            `Upload ok, Thumbnail fehlgeschlagen: ${res.youtube.thumbnail_error}`,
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

  const sceneOptions: SceneOption[] = run?.wizard?.scene_options ?? [];
  const audioOptions: AudioOption[] = run?.wizard?.audio_options ?? [];
  const thumbOptions: ThumbOption[] =
    run?.wizard?.thumbnail_options ?? output?.thumbnail_options ?? [];

  const canNext = useMemo(() => {
    if (!run) return step === 1;
    const w = run.wizard ?? {};
    if (step === 3) return Boolean(w.scene_selected);
    if (step === 4) return w.audio_approved === true;
    if (step === 5) return w.preview_approved === true;
    if (step === 6) return w.loop_final_approved === true;
    return true;
  }, [run, step]);

  async function wrap(fn: () => Promise<void>, label: string) {
    // Paint spinner/label BEFORE the long API call (HF can take minutes)
    flushSync(() => {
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

  function dismissError() {
    setLocalError(null);
    clearActivityError();
  }

  const runLiveResearch = (nextTopic?: string) =>
    wrap(async () => {
      const q = (nextTopic ?? topic).trim();
      if (!q) {
        throw new Error("Thema fehlt für die Live-Recherche.");
      }
      // Recherche optional — „Thema nehmen“ bleibt bestehen
      const preview = await api.researchPreview({ topic: q, force: true });
      setTopicPreview(preview);
      if (
        /429|quota|rate.?limit/i.test(
          String(preview.error_message || preview.summary?.missing?.join(" ") || ""),
        )
      ) {
        setYtQuotaDismissed(false);
        void api.access().then(setAccess).catch(() => undefined);
      }
      if (preview.error_message && !preview.summary?.ok) {
        setLocalError(preview.error_message);
      }
    }, "Live-Recherche…");

  const resumeRun = (runId: string) =>
    wrap(async () => {
      const latest = await api.getRun(runId);
      setRun(latest);
      const gain = (latest.wizard as { music_gain_db?: number } | undefined)
        ?.music_gain_db;
      if (typeof gain === "number") setMusicGainDb(gain);
      setTopic(latest.topic || "");
      setLook(latest.look || "");
      if (latest.duration_minutes) setMinutes(latest.duration_minutes);
      const wizStep = Number(
        (latest.wizard as { step?: number } | undefined)?.step,
      );
      const stepTo = Number.isFinite(wizStep)
        ? Math.min(7, Math.max(1, Math.floor(wizStep)))
        : 1;
      setStep(stepTo);
      setTopicAccepted(true);
      const fullJob = (latest.wizard as { full_job_id?: string } | undefined)
        ?.full_job_id;
      if (fullJob && stepTo >= 6) {
        try {
          const job = await api.job(fullJob);
          if (job.status === "queued" || job.status === "running") {
            setStep(6);
            setJobId(job.id);
            setJobStatus(job.status);
            setJobBusy(true);
            const pct =
              typeof job.progress_percent === "number"
                ? job.progress_percent
                : typeof job.progress === "number"
                  ? job.progress
                  : 60;
            setJobProgress(pct);
            setJobProgressStep(
              job.progress_step || job.step || "Final-Mix läuft",
            );
          }
        } catch {
          /* job may be gone */
        }
      }
    }, "Run fortsetzen…");

  const startRun = () =>
    wrap(async () => {
      if (minutes == null) {
        throw new Error("Ziellänge noch nicht von der API geladen.");
      }
      if (!topicAccepted) {
        throw new Error("Zuerst „Thema nehmen“ — dann Run starten.");
      }
      // Nischen-Check ist informativ — blockiert den Run-Start nicht mehr.
      const created = await api.createRun({
        topic,
        look,
        minutes,
        // Live-Recherche optional; bei vorhandenem Preview Cache nicht nochmal ziehen
        skip_research: Boolean(topicPreview),
        allow_niche_warning: true,
        reuse_assets_from: reuseFromRunId
          ? `runs/${reuseFromRunId}`
          : undefined,
      });
      setRun(created);
      setReuseFromRunId(null);
      setStep(3);
      void api
        .listRuns()
        .then((res) => setPriorRuns(res.runs ?? []))
        .catch(() => undefined);
    }, "Run starten…");

  const doResearch = () =>
    wrap(async () => {
      if (!run) return;
      // Intentional refresh: bypass 7-day search cache (uses API quota).
      const updated = await api.research(run.run_id, { force: true });
      setRun(updated);
    }, "YouTube-Recherche…");

  const genScenes = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateScenes(run.run_id, {
        test_mode: testMode,
        force: true,
      });
      setRun(updated);
    }, testMode ? "Sample-Option erzeugen…" : "Option generieren…");

  const pickScene = (id: string) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.selectScene(run.run_id, id);
      setRun(updated);
    }, "Szene speichern…");

  const genAudio = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateAudio(run.run_id);
      setRun(updated);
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
    }, "Ambiente-Audio erzeugen…");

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
    }, approved ? "Audio freigeben & Draft bauen…" : "Audio ablehnen…");

  const makePreview = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.draft(run.run_id);
      setRun(updated);
    }, "30s-Draft rendern…");

  const decidePreview = (approved: boolean) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.approvePreview(run.run_id, approved);
      setRun(updated);
      if (!approved) {
        setLocalError("Draft abgelehnt — Schritt bleibt offen.");
        return;
      }
      setStep(6);
    }, approved ? "Draft freigeben…" : "Draft ablehnen…");

  const makeFinalLoop = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.finalLoop(run.run_id);
      setRun(updated);
    }, "Final-Loop 1080p rendern…");

  const decideFinalLoop = (approved: boolean) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.approveFinalLoop(run.run_id, approved);
      setRun(updated);
      if (!approved)
        setLocalError("Final-Loop abgelehnt — Schritt bleibt offen.");
    }, approved ? "Final-Loop freigeben…" : "Final-Loop ablehnen…");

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
      setJobProgressStep(res.job.progress_step || "Final-Mix vorbereiten");
    }, "Langvideo starten…");

  const pickThumb = (id: string) =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.selectThumbnail(run.run_id, id);
      setRun(updated);
    }, "Titelbild wählen…");

  const genThumbs = () =>
    wrap(async () => {
      if (!run) return;
      const updated = await api.generateThumbnails(run.run_id);
      setRun(updated);
      setStep(7);
    }, "Titelbild erzeugen…");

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
        if (kind === "thumbnail") setStep(7);
      }, `Upload ${kind}…`);
    };
    input.click();
  };

  const ytQuotaFresh =
    Boolean(access?.youtube_api && access.youtube_api.ok === false) &&
    Number(access?.youtube_api?.http_status) === 429 &&
    !ytQuotaDismissed;

  const stageMeta = STAGES.find((s) => s.id === step) ?? STAGES[0];
  const stageCopy = STAGE_COPY[step] ?? STAGE_COPY[1];
  const projectTitle = (run?.topic || topic || "Loop Studio").trim() || "Loop Studio";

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
                Loop Studio{" "}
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
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:opacity-40 ${
                mainPanel === "connections"
                  ? "bg-ember text-ink"
                  : "bg-panel text-ash ring-1 ring-mist/15 hover:text-mist"
              }`}
            >
              Verbindungen
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-4 px-4 py-4 md:px-4 md:py-4 lg:px-6 lg:py-6">
        {mainPanel === "pipeline" ? (
          <>
            <section className="rounded-lg border border-mist/15 bg-panel/50 p-4">
              <h1 className="font-heading text-lg font-semibold tracking-tight md:text-xl">
                {projectTitle}
              </h1>
              <p className="mb-3 text-sm text-ash">
                {stageMeta.title} · {stageCopy.description}
                {run?.wizard?.is_sample_run ? (
                  <span className="ml-2 text-ember">Beispieldaten</span>
                ) : null}
              </p>
              <ol className="stage-rail flex gap-2 overflow-x-auto pb-1">
                {STAGES.map((s) => {
                  const isCurrent = step === s.id;
                  const gateDone =
                    (s.id === 1 && milestones.done.has("topic")) ||
                    (s.id === 2 && milestones.done.has("research")) ||
                    (s.id === 3 && milestones.done.has("scene")) ||
                    (s.id === 4 && milestones.done.has("audio")) ||
                    (s.id === 5 && milestones.done.has("preview")) ||
                    (s.id === 6 && milestones.done.has("render")) ||
                    (s.id === 7 &&
                      Boolean(
                        run?.urls?.full || run?.wizard?.thumbnail_selected,
                      ));
                  return (
                    <li
                      key={s.id}
                      className={`min-w-0 flex-1 basis-0 ${
                        isCurrent ? "stage-rail-current" : ""
                      }`}
                    >
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setMainPanel("pipeline");
                          goToStep(s.id);
                        }}
                        className={`flex w-full flex-col items-center gap-1 rounded-lg px-2 py-2 text-center text-xs font-medium transition disabled:opacity-40 ${
                          isCurrent
                            ? "bg-ember/15 text-mist ring-1 ring-ember/40"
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
              <div className="mt-3 flex items-center justify-between gap-2">
                {step > 1 ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => goToStep(step - 1)}
                    className="rounded-lg border border-mist/20 px-3 py-1.5 text-sm disabled:opacity-40"
                  >
                    Zurück
                  </button>
                ) : (
                  <span className="inline-block min-w-24" aria-hidden />
                )}
                <p className="text-xs tabular-nums text-ash">
                  Schritt {step} / {STAGES.length}
                </p>
                <button
                  type="button"
                  disabled={busy || step >= STAGES.length || !canNext}
                  onClick={() => goToStep(Math.min(7, step + 1))}
                  className="rounded-lg border border-mist/20 px-3 py-1.5 text-sm disabled:opacity-40"
                >
                  Nächster Schritt
                </button>
              </div>
            </section>

            <StartHereZone
              step={step}
              total={STAGES.length}
              title={stageMeta.title}
              description={stageCopy.description}
              whatNow={stageCopy.whatNow}
              nextHint={stageCopy.nextHint}
              busy={busy}
              canAdvance={canNext && step < 7}
              onAdvance={() => goToStep(Math.min(7, step + 1))}
            />
          </>
        ) : null}

        <div className="flex min-w-0 flex-col gap-4" data-testid="step-flow">
          <CollapsibleCard
            title="Job Progress"
            description={
              busy
                ? statusLabel || "Job läuft"
                : "Bereit — Start über die Schritt-Aktionen"
            }
            defaultOpen={busy || Boolean(error)}
            data-testid="job-progress-card"
            headerActions={
              <span
                className={`rounded-full px-2 py-0.5 text-xs ${
                  busy ? "bg-ember text-ink" : "bg-panel text-ash ring-1 ring-mist/15"
                }`}
              >
                {busy ? "läuft" : "bereit"}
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

          <div className="flex min-w-0 flex-col gap-3">
            <p className="px-0.5 text-xs font-medium tracking-wide text-ash uppercase">
              Schritt-Inhalt
            </p>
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
        {mainPanel === "pipeline" && step === 1 && (
          <section className="animate-rise space-y-8">
            <div>
              <h1 className="font-display text-4xl text-glow">1 · Thema & Look</h1>
              <p className="mt-2 max-w-xl text-ash">
                Thema eingeben und nehmen — Live-Recherche optional danach —
                dann Run starten. Vorhandene oder abgebrochene Runs unten
                fortsetzen; eigene Dateien nach dem Start hochladen.
              </p>
            </div>

            {priorRuns.length > 0 ? (
              <div
                className="space-y-3 rounded-md border border-mist/15 bg-panel/40 px-4 py-4"
                data-testid="prior-runs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs uppercase tracking-[0.18em] text-ash">
                    Angefangene / abgebrochene Runs
                  </p>
                  <button
                    type="button"
                    disabled={busy}
                    className="text-xs text-ash hover:text-mist disabled:opacity-40"
                    onClick={() =>
                      wrap(async () => {
                        const res = await api.listRuns();
                        setPriorRuns(res.runs ?? []);
                      }, "Runs laden…")
                    }
                  >
                    Aktualisieren
                  </button>
                </div>
                <ul className="space-y-2">
                  {priorRuns.slice(0, 8).map((r) => (
                    <li
                      key={r.run_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-mist/10 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm text-mist">
                          {r.topic || r.run_id}
                        </p>
                        <p className="mt-0.5 font-mono text-[11px] text-ash">
                          Schritt {r.step ?? "?"} · {r.stage}
                          {r.full_job_status === "running" ||
                          r.full_job_status === "queued"
                            ? ` · Langvideo ${r.full_job_status}`
                            : ""}
                          {r.has_full ? " · fertig" : ""}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          className="rounded-md border border-mist/25 px-3 py-1.5 text-xs hover:border-ember/50 disabled:opacity-40"
                          onClick={() => resumeRun(r.run_id)}
                        >
                          Fortsetzen
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          className={`rounded-md border px-3 py-1.5 text-xs disabled:opacity-40 ${
                            reuseFromRunId === r.run_id
                              ? "border-ember text-ember"
                              : "border-mist/25 hover:border-ember/50"
                          }`}
                          onClick={() =>
                            setReuseFromRunId((cur) =>
                              cur === r.run_id ? null : r.run_id,
                            )
                          }
                        >
                          {reuseFromRunId === r.run_id
                            ? "Assets übernommen"
                            : "Assets wiederverwenden"}
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
                {reuseFromRunId ? (
                  <p className="text-xs text-ember">
                    Beim nächsten „Run starten“ werden Dateien aus{" "}
                    <span className="font-mono">{reuseFromRunId.slice(0, 18)}…</span>{" "}
                    übernommen.
                  </p>
                ) : null}
              </div>
            ) : null}

            {run ? (
              <div
                className="space-y-3 rounded-md border border-mist/15 bg-panel/40 px-4 py-4"
                data-testid="own-uploads"
              >
                <button
                  type="button"
                  className="flex w-full items-center justify-between text-left"
                  onClick={() => setUploadsOpen((o) => !o)}
                >
                  <span className="text-xs uppercase tracking-[0.18em] text-ash">
                    Eigene Daten hochladen
                  </span>
                  <span className="text-xs text-ash">
                    {uploadsOpen ? "schließen" : "öffnen"}
                  </span>
                </button>
                {uploadsOpen ? (
                  <div className="flex flex-wrap gap-2">
                    {(
                      [
                        ["scene", "Szenenbild"],
                        ["loop", "Seedance-Loop"],
                        ["music", "Musik-Bett"],
                        ["thumbnail", "Titelbild"],
                        ["sfx", "Ambiente-SFX"],
                      ] as const
                    ).map(([kind, label]) => (
                      <button
                        key={kind}
                        type="button"
                        disabled={busy}
                        className="rounded-md border border-mist/25 px-3 py-2 text-xs hover:border-ember/50 disabled:opacity-40"
                        onClick={() => uploadOwn(kind)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                ) : null}
                <p className="text-xs text-ash">
                  Aktiver Run:{" "}
                  <span className="font-mono text-mist">{run.run_id}</span>
                </p>
              </div>
            ) : (
              <p className="text-xs text-ash">
                Eigene Dateien: Run starten oder fortsetzen, dann hier
                hochladen (Szene, Loop, Musik, Titelbild).
              </p>
            )}

            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs uppercase tracking-[0.18em] text-ash">
                  Nischen
                </span>
                <button
                  type="button"
                  disabled={busy}
                  data-testid="niches-live-refresh"
                  onClick={() =>
                    wrap(async () => {
                      const res = await api.listNiches({
                        live: true,
                        force: true,
                      });
                      setNiches(res.niches ?? []);
                      setNichesLiveMeta(res.live_scores ?? null);
                    }, "Nischen live aktualisieren…")
                  }
                  className="rounded-md border border-mist/20 px-3 py-1.5 text-xs text-ash hover:text-mist disabled:opacity-40"
                >
                  Live aktualisieren
                </button>
              </div>
              {nichesLiveMeta?.quota_exhausted ||
              nichesLiveMeta?.error_message ? (
                <p
                  className="text-xs text-ember"
                  role="status"
                  data-testid="niches-live-error"
                >
                  {nichesLiveMeta.quota_exhausted ? "Quota · " : ""}
                  {nichesLiveMeta.error_message}
                </p>
              ) : null}
              <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-3">
                {niches.length === 0 ? (
                  <p className="text-sm text-ash">Nischen werden geladen…</p>
                ) : (
                  niches.map((n) => {
                    const live = n.live;
                    const oneLine = (n.default_topic || "")
                      .replace(/\s+/g, " ")
                      .trim()
                      .slice(0, 56);
                    return (
                      <button
                        key={n.id}
                        type="button"
                        data-testid={`niche-example-${n.id}`}
                        disabled={busy}
                        className={`rounded-md border px-3 py-2.5 text-left disabled:opacity-40 ${
                          selectedNicheId === n.id
                            ? "border-ember bg-ember/10"
                            : "border-mist/15 bg-panel/40 hover:border-ember/50"
                        }`}
                        onClick={() => {
                          setSelectedNicheId(n.id);
                          setTopic(
                            (n.default_topic || "").trim() || n.label_de,
                          );
                          setLook(n.default_look || "");
                                                    setNicheCheck(null);
                          setTopicAccepted(false);
                          setTopicPreview(null);
                          setLookOptions([]);
                          setLooksSource("niche");
                          setLookSuggestionsOpen(false);
                        }}
                      >
                        <span className="block text-sm font-medium text-mist">
                          {n.label_de}
                        </span>
                        <span className="mt-1.5 flex gap-3 font-mono text-[11px] tabular-nums text-ash">
                          <span>
                            V{" "}
                            <span className="text-mist">
                              {live?.available && live.volume_0_100 != null
                                ? live.volume_0_100
                                : "—"}
                            </span>
                          </span>
                          <span>
                            K{" "}
                            <span className="text-mist">
                              {live?.available && live.competition_0_100 != null
                                ? live.competition_0_100
                                : "—"}
                            </span>
                          </span>
                          <span>
                            W{" "}
                            <span className="text-mist">
                              {live?.available && live.growth_0_100 != null
                                ? live.growth_0_100
                                : "—"}
                            </span>
                          </span>
                        </span>
                        {oneLine ? (
                          <span className="mt-1 block truncate text-[11px] text-ash">
                            {oneLine}
                            {(n.default_topic || "").length > 56 ? "…" : ""}
                          </span>
                        ) : null}
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            <div className="space-y-5">
              <label className="block space-y-2">
                <span className="text-xs uppercase tracking-[0.18em] text-ash">
                  Dein Thema
                </span>
                <p className="text-xs text-ash">
                  YouTube-Titelidee / Keyword — was Zuschauer suchen sollen.
                </p>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    className="w-full rounded-md border border-mist/15 bg-panel px-4 py-3 text-mist outline-none focus:border-ember"
                    value={topic}
                    placeholder="z. B. Regen und Kaminfeuer zum Schlafen"
                    onChange={(e) => {
                      setTopic(e.target.value);
                      setSelectedNicheId(null);
                      setNicheCheck(null);
                      setTopicAccepted(false);
                      setTopicPreview(null);
                      setLookOptions([]);
                      setLookSuggestionsOpen(false);
                    }}
                  />
                  <button
                    type="button"
                    data-testid="niche-check-btn"
                    disabled={busy || !topic.trim()}
                    onClick={() =>
                      wrap(async () => {
                        // Nur Nischen-Check — keine Look-Varianten automatisch
                        await runNicheCheck(topic);
                      }, "Nische prüfen…")
                    }
                    className="shrink-0 rounded-md border border-mist/25 px-4 py-3 text-sm text-mist hover:border-mist/50 disabled:opacity-40"
                  >
                    Prüfen
                  </button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    data-testid="accept-topic-btn"
                    disabled={!topic.trim()}
                    onClick={() => {
                      setTopicAccepted(true);
                      setLocalError(null);
                      clearActivityError();
                    }}
                    className={`rounded-md border px-4 py-2 text-sm ${
                      topicAccepted
                        ? "border-ember/60 bg-ember/20 text-ember"
                        : "border-mist/30 bg-mist/10 text-mist hover:border-mist/50"
                    }`}
                  >
                    Thema nehmen
                  </button>
                  {topicAccepted ? (
                    <span className="text-xs text-ember">Thema genommen</span>
                  ) : (
                    <span className="text-xs text-ash">
                      Immer zuerst Thema nehmen — Recherche optional danach.
                    </span>
                  )}
                </div>
              </label>

              {nicheCheck && topic.trim() ? (
                <div
                  className={`rounded-md border px-4 py-3 text-sm ${
                    nicheCheck.ok
                      ? "border-mist/20 bg-panel text-mist"
                      : "border-ember/40 bg-ember/10 text-mist"
                  }`}
                >
                  {nicheCheck.ok ? (
                    <p>
                      Nischen-Check ok
                      {nicheCheck.matched_label_de
                        ? ` — ${nicheCheck.matched_label_de}`
                        : ""}
                      .
                    </p>
                  ) : (
                    <div className="space-y-2">
                      <p className="font-medium">Nischen-Check: Warnung</p>
                      <ul className="list-disc space-y-1 pl-5 text-ash">
                        {nicheCheck.warnings.map((w) => (
                          <li key={w}>{w}</li>
                        ))}
                      </ul>
                      <p className="text-xs text-ash">
                        Hinweis: {nicheCheck.recommended_label_de} — „
                        {nicheCheck.recommended_topic}“ — Run-Start bleibt möglich.
                      </p>
                    </div>
                  )}
                </div>
              ) : null}

              <label className="block space-y-2">
                <span className="text-xs uppercase tracking-[0.18em] text-ash">
                  Look-Beschreibung
                </span>
                <p className="text-xs text-ash">
                  Bildstimmung für Szene und Prompt — Licht, Ort, Atmosphäre.
                </p>
                <textarea
                  className="min-h-24 w-full rounded-md border border-mist/15 bg-panel px-4 py-3 text-mist outline-none focus:border-ember"
                  value={look}
                  placeholder="z. B. warme Kabine, Regen am Fenster, sanftes Kaminfeuer"
                  onChange={(e) => setLook(e.target.value)}
                />
              </label>

              <details
                className="rounded-md border border-mist/10 bg-panel/30 px-4 py-3"
                open={lookSuggestionsOpen}
                onToggle={(e) =>
                  setLookSuggestionsOpen(
                    (e.currentTarget as HTMLDetailsElement).open,
                  )
                }
              >
                <summary className="cursor-pointer text-sm text-ash hover:text-mist">
                  Look-Vorschlag (optional, max. 1)
                </summary>
                <div className="mt-3 space-y-3">
                  <button
                    type="button"
                    disabled={busy || !topic.trim()}
                    onClick={() =>
                      wrap(async () => {
                        await loadLooksForTopic(topic, look || undefined);
                        setLookSuggestionsOpen(true);
                      }, "Look-Vorschlag laden…")
                    }
                    className="rounded-md border border-mist/20 px-3 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
                  >
                    {busy && statusLabel?.includes("Look")
                      ? statusLabel
                      : "Einen Look vorschlagen"}
                  </button>
                  {lookOptions[0] ? (
                    <button
                      type="button"
                      className={`max-w-full rounded-md border px-3 py-2 text-left text-xs leading-snug ${
                        look === lookOptions[0]
                          ? "border-ember text-mist"
                          : "border-mist/15 text-ash hover:border-ember/40"
                      }`}
                      onClick={() => setLook(lookOptions[0])}
                    >
                      {lookOptions[0]}
                    </button>
                  ) : (
                    <p className="text-xs text-ash">
                      Noch kein Vorschlag
                      {looksSource && looksSource !== "idle"
                        ? ` · ${looksSource}`
                        : ""}
                      .
                    </p>
                  )}
                </div>
              </details>
            </div>

            <label className="block max-w-xs space-y-2">
              <span className="text-xs uppercase tracking-[0.18em] text-ash">
                Ziellänge (Minuten, Full-Render · 90–180)
              </span>
              <input
                type="number"
                min={90}
                max={180}
                className="w-full rounded-md border border-mist/15 bg-panel px-4 py-3 text-mist outline-none focus:border-ember"
                value={minutes ?? ""}
                onChange={(e) => {
                  const n = Number(e.target.value);
                  if (!Number.isFinite(n)) {
                    setMinutes(null);
                    return;
                  }
                  setMinutes(Math.min(180, Math.max(90, n)));
                }}
              />
            </label>
            <div
              className="space-y-4 rounded-md border border-mist/15 bg-panel/50 p-5"
              data-testid="live-research-panel"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-2xl text-mist">
                    Live-Recherche
                  </h2>
                  <p className="mt-1 text-sm text-ash">
                    Optional nach „Thema nehmen“ — echte YouTube-Treffer,
                    kein Pflicht-Schritt vor dem Run.
                  </p>
                </div>
                <button
                  type="button"
                  data-testid="live-research-btn"
                  disabled={busy || !topic.trim()}
                  onClick={() => void runLiveResearch()}
                  aria-busy={busy && Boolean(statusLabel?.includes("Live-Recherche"))}
                  className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/30 bg-mist/10 px-4 py-2 text-sm text-mist hover:border-mist/50 disabled:opacity-40"
                >
                  {busy && statusLabel?.includes("Live-Recherche") ? (
                    <>
                      <span className="spinner" aria-hidden />
                      <span>{statusLabel}</span>
                    </>
                  ) : (
                    "Live-Recherche starten"
                  )}
                </button>
              </div>

              {topicPreview ? (
                <>
                  <div className="flex flex-wrap gap-2 text-xs">
                    <span
                      className={`rounded border px-2 py-1 ${
                        topicPreview.summary.live
                          ? "border-mist/30 text-mist"
                          : "border-ember/40 text-ember"
                      }`}
                    >
                      {topicPreview.summary.live ? "Live API" : "Cache"}
                    </span>
                    <span className="rounded border border-mist/20 px-2 py-1 text-ash">
                      {topicPreview.source_label ?? topicPreview.source ?? "YouTube"}
                    </span>
                  </div>

                  <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Keyword
                      </dt>
                      <dd className="mt-1 text-sm text-mist">
                        {topicPreview.summary.keyword || topic}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Video-Anzahl
                      </dt>
                      <dd className="mt-1 font-display text-xl text-mist">
                        {topicPreview.summary.video_count}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Ø Views
                      </dt>
                      <dd className="mt-1 font-display text-xl text-mist">
                        {topicPreview.summary.avg_views != null
                          ? topicPreview.summary.avg_views.toLocaleString("de-DE")
                          : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Konkurrenz
                      </dt>
                      <dd className="mt-1 text-sm text-mist">
                        {topicPreview.summary.competition_label ?? "—"}
                        {topicPreview.summary.competition_0_100 != null
                          ? ` (${topicPreview.summary.competition_0_100}/100)`
                          : ""}
                      </dd>
                    </div>
                  </dl>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <p className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Trendindikator
                      </p>
                      <p className="mt-1 text-sm text-mist">
                        {topicPreview.summary.trend_interest_0_100 != null
                          ? `${topicPreview.summary.trend_interest_0_100}/100 (Google Trends, relativ)`
                          : "nicht verfügbar"}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] uppercase tracking-[0.16em] text-ash">
                        Median Views
                      </p>
                      <p className="mt-1 text-sm text-mist">
                        {topicPreview.summary.median_views != null
                          ? topicPreview.summary.median_views.toLocaleString(
                              "de-DE",
                            )
                          : "—"}
                      </p>
                    </div>
                  </div>

                  {(topicPreview.summary.newest_uploads?.length ?? 0) > 0 ? (
                    <div>
                      <p className="mb-2 text-[11px] uppercase tracking-[0.16em] text-ash">
                        Neueste Uploads
                      </p>
                      <ul className="space-y-2">
                        {topicPreview.summary.newest_uploads.map((u, idx) => (
                          <li
                            key={`${u.video_id ?? u.title ?? idx}`}
                            className="border-t border-mist/10 pt-2 text-sm text-mist"
                          >
                            <span className="font-medium">
                              {u.title || "Ohne Titel"}
                            </span>
                            <span className="mt-0.5 block text-xs text-ash">
                              {u.channel || "?"}
                              {u.uploaded
                                ? ` · ${String(u.uploaded).slice(0, 10)}`
                                : ""}
                              {u.views != null
                                ? ` · ${Number(u.views).toLocaleString("de-DE")} Views`
                                : ""}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {(topicPreview.summary.missing?.length ?? 0) > 0 ? (
                    <ul className="space-y-1 rounded border border-ember/25 bg-ember/5 px-3 py-2 text-xs text-mist">
                      {topicPreview.summary.missing.map((m) => (
                        <li key={m.slice(0, 48)}>· {m}</li>
                      ))}
                    </ul>
                  ) : null}

                  {topicPreview.error_message ? (
                    <p className="text-sm text-ember">
                      {topicPreview.error_message}
                    </p>
                  ) : null}

                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setTopicPreview(null)}
                    className="rounded-md border border-mist/25 px-4 py-2 text-sm text-ash hover:text-mist"
                  >
                    Recherche leeren
                  </button>
                </>
              ) : (
                <p className="text-sm text-ash">
                  Optional — „Live-Recherche starten“ für YouTube-Zahlen.
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={
                  busy ||
                  !topic.trim() ||
                  minutes == null ||
                  !topicAccepted
                }
                onClick={startRun}
                aria-busy={busy && Boolean(statusLabel?.includes("Run starten"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                {busy && statusLabel?.includes("Run starten") ? (
                  <>
                    <span className="spinner" aria-hidden />
                    <span>{statusLabel}</span>
                  </>
                ) : !topicAccepted ? (
                  "Zuerst Thema nehmen"
                ) : (
                  "Run starten"
                )}
              </button>
            </div>
          </section>
        )}

        {step > 1 && !run ? (
          <p className="text-ash">Lade vorhandenen Run… oder starte Schritt 1.</p>
        ) : null}

        {mainPanel === "pipeline" && step === 2 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">2 · Recherche</h1>
            <p className="text-ash">
              Die Live-Entscheidung liegt in Schritt 1. Hier kannst du die
              YouTube-Recherche für den Run nochmal aktualisieren. Quelle:{" "}
              <span className="text-mist">
                {run.research.source_label ?? "YouTube Data API v3 / HTML-Fallback"}
              </span>
              .
            </p>
            {run.research.from_cache ? (
              <p
                className="inline-flex flex-wrap items-center gap-2 rounded-md border border-ember/35 bg-ember/10 px-3 py-2 text-sm text-mist"
                role="status"
              >
                <span className="rounded border border-ember/50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ember">
                  Aus Cache
                </span>
                <span>
                  Kein API-Aufruf
                  {run.research.cache_age_seconds != null
                    ? ` · ${
                        run.research.cache_age_seconds < 3600
                          ? `${Math.max(1, Math.round(run.research.cache_age_seconds / 60))} Min`
                          : run.research.cache_age_seconds < 86400
                            ? `${Math.round(run.research.cache_age_seconds / 3600)} Std`
                            : `${Math.round(run.research.cache_age_seconds / 86400)} Tage`
                      } alt`
                    : ""}
                  {run.research.cache_expires_at
                    ? ` · gültig bis ${String(run.research.cache_expires_at).slice(0, 10)}`
                    : ""}
                  {run.research.cache_origin
                    ? ` · ${run.research.cache_origin === "db" ? "Postgres" : "Datei"}`
                    : ""}
                  {run.research.cache_ttl_days != null
                    ? ` · TTL ${run.research.cache_ttl_days} Tage`
                    : ""}
                </span>
              </p>
            ) : run.research.ok && (run.research.items ?? []).length > 0 ? (
              <p
                className="inline-flex items-center gap-2 rounded-md border border-mist/20 px-3 py-2 text-sm text-ash"
                role="status"
              >
                <span className="rounded border border-mist/30 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-mist">
                  Live API
                </span>
                <span>Frisch von YouTube Data API — Ergebnis wird 7 Tage gecacht</span>
              </p>
            ) : null}
            {run.research.error_message ? (
              <p className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist">
                {run.research.error_message}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={doResearch}
                aria-busy={busy && Boolean(statusLabel?.includes("Recherche"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                {busy && statusLabel?.includes("Recherche") ? (
                  <>
                    <span className="spinner" aria-hidden />
                    <span>{statusLabel}</span>
                  </>
                ) : (
                  "Recherche aktualisieren"
                )}
              </button>
            </div>
            {run.research.trends_proxy ||
            run.research.volume_rank ||
            run.research.competition_score ? (
              <div className="space-y-3 rounded-md border border-mist/15 bg-panel/60 p-4">
                <p className="text-xs uppercase tracking-[0.18em] text-ember">
                  Relativer Proxy, keine absoluten Volumen
                </p>
                {run.research.trends_proxy ? (
                  <p className="text-sm text-ash">
                    {run.research.trends_proxy.disclaimer
                      ?? "Google Trends, Skala 0–100 im Vergleichsset — kein Suchvolumen."}
                    {run.research.trends_proxy.gprop
                      ? ` Quelle: Google Trends (${run.research.trends_proxy.gprop}).`
                      : ""}
                    {run.research.trends_proxy.from_cache
                      ? ` Cache (${run.research.trends_proxy.cache_origin === "db" ? "Postgres" : "Datei"}).`
                      : ""}
                  </p>
                ) : null}
                {run.research.volume_rank ? (
                  <p className="text-sm text-ash">
                    {run.research.volume_rank.disclaimer
                      ?? "Eigenes Ranking aus Cache-Daten, kein echtes Suchvolumen."}
                    {run.research.volume_rank.formula
                      ? ` Formel: ${run.research.volume_rank.formula}.`
                      : ""}
                  </p>
                ) : null}
                {run.research.competition_score ||
                run.research.volume_rank?.competition_disclaimer ? (
                  <p className="text-sm text-ash">
                    {run.research.competition_score?.disclaimer
                      ?? run.research.volume_rank?.competition_disclaimer
                      ?? "Konkurrenz-Score aus Cache-Daten."}{" "}
                    Labels: niedrig (&lt;40), mittel (40–69), hoch (≥70).
                  </p>
                ) : null}
                {run.research.niche_recommendation?.label ||
                run.research.volume_rank?.recommendation?.label ? (
                  <p
                    className="rounded-md border border-ember/40 bg-ember/10 px-3 py-2 text-sm text-mist"
                    role="status"
                  >
                    Empfehlung:{" "}
                    <span className="font-medium">
                      {run.research.niche_recommendation?.label
                        ?? run.research.volume_rank?.recommendation?.label}
                    </span>
                    <span className="ml-2 text-xs text-ash">
                      Volumen &gt; 50, Konkurrenz &lt; 40
                      {run.research.niche_recommendation?.score_0_100 != null
                        ? ` · Vol ${run.research.niche_recommendation.score_0_100}`
                        : ""}
                      {run.research.niche_recommendation?.competition_0_100 !=
                      null
                        ? ` · Konkurrenz ${run.research.niche_recommendation.competition_0_100}`
                        : ""}
                    </span>
                  </p>
                ) : null}
                {run.research.trends_proxy?.error_message ? (
                  <p className="text-sm text-ember">
                    {run.research.trends_proxy.error_message}
                  </p>
                ) : null}
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[42rem] text-left text-sm text-mist">
                    <thead className="text-xs uppercase tracking-wide text-ash">
                      <tr>
                        <th className="py-2 pr-3 font-medium">Keyword</th>
                        <th className="py-2 pr-3 font-medium">Trend 0–100</th>
                        <th className="py-2 pr-3 font-medium">Live-Volumen</th>
                        <th className="py-2 pr-3 font-medium">Konkurrenz</th>
                        <th className="py-2 font-medium">Datum</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(() => {
                        const trendRows = run.research.trends_proxy?.series ?? [];
                        const rankRows = run.research.volume_rank?.series ?? [];
                        const seen = new Set(trendRows.map((r) => r.keyword));
                        const rows = [
                          ...trendRows,
                          ...rankRows.filter((r) => !seen.has(r.keyword)),
                        ];
                        return rows.map((row) => {
                          const rank = rankRows.find(
                            (r) => r.keyword === row.keyword,
                          );
                          const role =
                            ("role" in row ? row.role : undefined) ??
                            rank?.role;
                          const compScore = rank?.competition_0_100;
                          const compLabel = rank?.competition_label;
                          return (
                            <tr
                              key={row.keyword}
                              className="border-t border-mist/10"
                            >
                              <td className="py-2 pr-3">
                                {row.label ?? rank?.label ?? row.keyword}
                                <span className="ml-2 text-[10px] uppercase tracking-wide text-ash">
                                  {role === "overheated"
                                    ? "überhitzt"
                                    : role === "current"
                                      ? "aktuell"
                                      : "Nische"}
                                </span>
                                {rank?.recommended ? (
                                  <span className="ml-2 text-[10px] uppercase tracking-wide text-ember">
                                    Empfehlung
                                  </span>
                                ) : null}
                              </td>
                              <td className="py-2 pr-3 tabular-nums">
                                {"latest" in row && row.latest != null
                                  ? row.latest
                                  : "—"}
                              </td>
                              <td className="py-2 pr-3 tabular-nums">
                                {rank?.available &&
                                rank.score_0_100 != null ? (
                                  <span title="Aus YouTube-Views (kein Snapshot)">
                                    {rank.score_0_100}
                                    {rank.result_count != null ? (
                                      <span className="ml-1 text-xs text-ash">
                                        ({rank.result_count} Videos)
                                      </span>
                                    ) : null}
                                  </span>
                                ) : (
                                  <span className="text-ash">keine Live-Daten</span>
                                )}
                              </td>
                              <td className="py-2 pr-3">
                                {compScore != null && compLabel ? (
                                  <span
                                    className="tabular-nums"
                                    title="Konkurrenz aus Cache: Gini der Aufrufe, Kanäle, ≥100k-Views-Proxy"
                                  >
                                    {compScore}{" "}
                                    <span className="text-xs text-ash">
                                      ({compLabel === "hoch"
                                        ? "Konkurrenz: hoch"
                                        : compLabel === "mittel"
                                          ? "Konkurrenz: mittel"
                                          : "Konkurrenz: niedrig"}
                                      )
                                    </span>
                                  </span>
                                ) : (
                                  <span className="text-ash">kein Cache</span>
                                )}
                              </td>
                              <td className="py-2 text-ash">
                                {"latest_date" in row && row.latest_date
                                  ? row.latest_date
                                  : "—"}
                              </td>
                            </tr>
                          );
                        });
                      })()}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
            <ul className="space-y-3">
              {(run.research.items ?? []).length === 0 ? (
                <li className="text-ash">
                  Keine Treffer.
                  {(run.research.notes ?? []).map((n) => (
                    <div key={n}>{n}</div>
                  ))}
                </li>
              ) : (
                (run.research.items ?? []).map((item) => (
                  <li
                    key={`${item.title}-${item.uploaded ?? ""}`}
                    className="border-b border-mist/10 pb-3 text-mist"
                  >
                    <p className="font-medium">{item.title}</p>
                    <p className="mt-1 text-xs text-ash">
                      {[
                        item.channel,
                        item.uploaded
                          ? `Upload ${String(item.uploaded).slice(0, 10)}`
                          : null,
                        item.views != null
                          ? `${Number(item.views).toLocaleString("de-DE")} Aufrufe`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                      {item.is_sample ? (
                        <span className="ml-2 text-ember">Beispiel</span>
                      ) : null}
                    </p>
                  </li>
                ))
              )}
            </ul>
            <Nav
              busy={busy}
              onBack={() => setStep(1)}
              onNext={() => setStep(3)}
              nextLabel="Weiter zu Szenen"
            />
          </section>
        )}

        {mainPanel === "pipeline" && step === 3 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">3 · Szene wählen</h1>
            <p className="text-ash">
              Prompts prüfen, dann „Option generieren“ — Higgsfield erzeugt
              Szenenbilder. Thumbnail: kurzer Text (2–4 Wörter). Ohne Guthaben
              bleibt der Schritt offen.
            </p>
            <label className="flex items-start gap-2 text-sm text-ash">
              <input
                type="checkbox"
                className="mt-1"
                checked={testMode}
                onChange={(e) => setTestMode(e.target.checked)}
              />
              <span>
                Testmodus: nutzt lokale Sample-Bilder statt Higgsfield — nur zum
                Durchklicken der Pipeline, nicht für echte Produktion.
              </span>
            </label>
            <div className="space-y-4 rounded-md border border-mist/15 bg-panel/60 p-4">
              <p className="text-xs uppercase tracking-[0.18em] text-ash">
                Prompts für diesen Run
                {run.wizard.prompt_source ? (
                  <span className="ml-2 normal-case tracking-normal text-mist/70">
                    ({run.wizard.prompt_source}
                    {run.wizard.prompts_edited ? ", bearbeitet" : ""})
                  </span>
                ) : null}
              </p>
              {(
                [
                  ["scene", "Szenenbild · soul_cinematic"],
                  ["seedance", "Animation · Seedance"],
                  ["thumbnail", "Thumbnail · Text optional, Wärme hoch"],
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
                      className="min-h-[5.5rem] w-full rounded-md border border-mist/20 bg-ink/40 px-3 py-2 text-sm text-mist"
                      value={value}
                      onChange={(e) => {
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
                        if (!run) return;
                        const body = {
                          scene:
                            run.prompts?.scene ?? run.wizard.prompts?.scene,
                          seedance:
                            run.prompts?.seedance ?? run.wizard.prompts?.seedance,
                          thumbnail:
                            run.prompts?.thumbnail ??
                            run.wizard.prompts?.thumbnail,
                        };
                        void api.updatePrompts(run.run_id, body).then(setRun);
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
                    statusLabel?.includes("Option") ||
                      statusLabel?.includes("Sample"),
                  )
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                {testMode ? "Sample-Option erzeugen" : "Option generieren"}
              </button>
            </div>
            <div className="-m-1 overflow-x-auto p-1">
              <div className="grid gap-4 sm:grid-cols-3">
                {sceneOptions.map((opt) => {
                  const selected = run.wizard.scene_selected === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      disabled={busy}
                      onClick={() => pickScene(opt.id)}
                      className={`rounded-xl p-1 text-left transition disabled:opacity-40 ${
                        selected
                          ? "bg-ember/10 ring-2 ring-ember/40"
                          : "hover:bg-mist/5"
                      }`}
                    >
                      <div
                        className={`overflow-hidden rounded-lg border bg-panel/40 ${
                          selected ? "border-ember/50" : "border-mist/15"
                        }`}
                      >
                        <img
                          src={mediaUrl(opt.url)}
                          alt={opt.label}
                          className="aspect-video w-full object-cover"
                        />
                        <div className="px-3 py-3">
                          <p className="font-medium text-mist">{opt.label}</p>
                          {opt.sample ? (
                            <p className="mt-1 text-xs text-ash">Sample-Daten</p>
                          ) : null}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
            <Nav
              busy={busy}
              disabledNext={!canNext}
              onBack={() => setStep(2)}
              onNext={() => setStep(4)}
              nextLabel="Weiter zu Audio"
            />
          </section>
        )}

        {mainPanel === "pipeline" && step === 4 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">4 · Audio prüfen</h1>
            <p className="text-ash">
              {run.wizard.audio_source === "clip"
                ? "Umgebungston kommt aus dem Seedance-Video als eine Spur (nicht einzeln trennbar)."
                : "Getrennte Tonspuren (Ambiente + Musik) — Lautstärke einzeln regelbar."}{" "}
              Fehlt brauchbarer Ton: Testmodus oder erneut erzeugen.
            </p>
            {run.wizard.audio_source ? (
              <p className="text-xs text-ash">
                Audio-Quelle:{" "}
                <span className="text-mist">
                  {run.wizard.audio_source === "clip"
                    ? "eine Spur aus dem Video (nur Gesamtgain vs. Musik)"
                    : "Getrennte Tonspuren (Ambiente + Musik)"}
                </span>
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={genAudio}
                aria-busy={
                  busy && Boolean(statusLabel?.includes("Ambiente-Audio"))
                }
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-40"
              >
                Ambiente-Audio erzeugen
              </button>
            </div>
            {audioOptions.length === 0 ? (
              <p className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist">
                Noch keine Audio-Dateien — zuerst „Ambiente-Audio erzeugen“.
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
                      ? typeof run.wizard.clip_gain_db === "number"
                        ? run.wizard.clip_gain_db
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
                          ? "Ambiente aus Video"
                          : opt.kind === "ambience"
                            ? "Ambiente"
                            : opt.kind}
                      )
                    </span>
                    {opt.is_sample || opt.sample ? (
                      <span className="ml-2 text-xs text-ember">Beispieldaten</span>
                    ) : null}
                  </p>
                  {opt.kind === "music" ? (
                    <p className="mt-1 text-xs text-ash">
                      Leiser Klavier-Akkord unter dem Ambiente (eigene Spur,
                      Lautstärke separat).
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
                      Lautstärke erscheint nach „Ambiente-Audio erzeugen“.
                    </p>
                  ) : null}
                  {opt.kind === "clip" ? (
                    <label className="mt-4 block space-y-2">
                      <span className="text-xs uppercase tracking-[0.18em] text-ash">
                        Clip-Gesamtlautstärke (
                        {typeof run.wizard.clip_gain_db === "number"
                          ? run.wizard.clip_gain_db
                          : -3}{" "}
                        dB)
                      </span>
                      <input
                        type="range"
                        min={-24}
                        max={0}
                        step={1}
                        value={
                          typeof run.wizard.clip_gain_db === "number"
                            ? run.wizard.clip_gain_db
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
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={() => decideAudio(true)}
                className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-40"
              >
                Ja — Audio passt (Draft starten)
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
            {run.wizard.draft_error ? (
              <p
                className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist"
                role="alert"
              >
                {friendlyDraftError(String(run.wizard.draft_error))}
              </p>
            ) : null}
            <Nav busy={busy} onBack={() => setStep(3)} hideNext />
          </section>
        )}

        {mainPanel === "pipeline" && step === 5 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">5 · 30s-Draft</h1>
            <p className="text-ash">
              30s-Draft in 480p mit mindestens zwei sichtbaren Loop-Übergängen (xfade).
              Seam-Check zeigt drei Loops / zwei Übergänge klar (fadeblack, ohne Hochskalierung).
              Musik-Übergang der 3-Minuten-WAV separat prüfen.
            </p>
            {(run.generators?.length ?? 0) > 0 ? (
              <p className="text-xs leading-relaxed text-ash">
                Generatoren:{" "}
                {run.generators!
                  .map((g) => `${g.artifact} → ${g.generator}`)
                  .join(" · ")}
              </p>
            ) : (
              <p className="text-xs text-ash">
                Generatoren: Bild/Video → Higgsfield · Musik → music_gen · Schnitt → FFmpeg
              </p>
            )}
            {run.wizard.draft_error ? (
              <p
                className="rounded-md border border-ember/40 bg-ember/10 px-4 py-3 text-sm text-mist"
                role="alert"
              >
                {friendlyDraftError(String(run.wizard.draft_error))}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={makePreview}
                aria-busy={busy && Boolean(statusLabel?.includes("Draft"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                30s-Draft erneut rendern
              </button>
            </div>
            {(run.urls.draft_seam || run.urls.draft || run.urls.preview) ? (
              <div className="space-y-2" data-testid="media-canvas">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Media Canvas · Seam-Check (≥2 Loop-Übergänge, 480p)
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
                  Musik-Übergang (Ende→Anfang der 3-Min-WAV)
                </p>
                <audio
                  className="mt-3 w-full"
                  controls
                  src={mediaUrl(run.urls.music_seam)}
                />
              </div>
            ) : null}
            {run.qc && Object.keys(run.qc).length > 0 ? (
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Stat label="QC" value={String(run.qc.passed)} />
                <Stat label="Dauer" value={`${Number(run.qc.duration_seconds ?? 0).toFixed(1)}s`} />
                <Stat label="Freeze" value={String(run.qc.freeze_events ?? "—")} />
                <Stat label="Silence" value={String(run.qc.silence_events ?? "—")} />
              </dl>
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
                Ja — Draft freigeben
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
          </section>
        )}

        {mainPanel === "pipeline" && step === 6 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">6 · Final-Loop & Langvideo</h1>
            <p className="text-ash">
              Zuerst denselben freigegebenen Draft in 1080p prüfen (
              {run.wizard.finalize_mode === "higgsfield_same_draft"
                ? "Higgsfield finalisiert denselben Draft"
                : "lokal 1080p mit denselben soft xfade-Übergängen wie der Draft"}
              ). Musik läuft separat und durchgehend darunter. Erst danach das
              Langvideo ({run.duration_minutes} Min, ebenfalls weiche Übergänge).
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy || run.wizard.preview_approved !== true}
                onClick={makeFinalLoop}
                aria-busy={busy && Boolean(statusLabel?.includes("Final-Loop"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md border border-mist/20 px-4 py-2 text-sm hover:border-ember/50 disabled:opacity-50"
              >
                {busy && statusLabel?.includes("Final-Loop") ? (
                  <>
                    <span className="spinner" aria-hidden />
                    <span>{statusLabel}</span>
                  </>
                ) : (
                  "Final-Loop 1080p rendern"
                )}
              </button>
            </div>
            {(run.urls.final_loop_seam || run.urls.final_loop) ? (
              <div className="space-y-2">
                <p className="text-xs uppercase tracking-[0.18em] text-ash">
                  Final-Loop Seam-Check (≥2×)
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
                Fortschritt oben im Job-Panel — Prozent, Schritte und Zeit
                laufen mit.
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={busy || !run.urls.final_loop}
                onClick={() => decideFinalLoop(true)}
                className="rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Ja — Final-Loop freigeben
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
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={
                  busy ||
                  jobBusy ||
                  run.wizard.loop_final_approved !== true
                }
                onClick={startFull}
                aria-busy={busy && Boolean(statusLabel?.includes("Langvideo"))}
                className="inline-flex min-h-11 items-center gap-2 rounded-md bg-ember px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
              >
                Langvideo starten
              </button>
            </div>
            <Nav busy={busy} onBack={() => setStep(5)} hideNext />
          </section>
        )}

        {mainPanel === "pipeline" && step === 7 && run && (
          <section className="animate-rise space-y-6">
            <h1 className="font-display text-4xl text-glow">7 · Ausgabe & Download</h1>
            <p className="text-ash">
              Titelbild (2–4 Wörter, Wärme hoch) wählen, Titel/Beschreibung
              kopieren, Dateien herunterladen. Unten: optional YouTube (OAuth).
            </p>
            <div
              className="space-y-4 rounded-md border border-ember/35 bg-ember/10 px-4 py-4"
              data-testid="title-image-section"
            >
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-[0.18em] text-ember">
                    Titelbild / Thumbnail
                  </p>
                  <p className="mt-1 text-sm text-mist">
                    Aus dem Szenenbild: Wärme hoch, 2–4 Wörter Text, drei
                    Varianten — wie im Creator-Video.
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
                      (run.wizard.thumbnail_selected ??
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
                          src={mediaUrl(opt.url)}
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
            {run.wizard.is_sample_run && !run.wizard.allow_sample_export ? (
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
                      Boolean(run.wizard.allow_sample_export),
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
                      Kein 1080p-Video — Final-Loop / Langvideo erzeugen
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
                    Thumbnail
                  </p>
                  {ytPrepare?.thumbnail_url ? (
                    <img
                      src={mediaUrl(ytPrepare.thumbnail_url)}
                      alt="YouTube Thumbnail"
                      className="aspect-video w-full rounded border border-mist/15 object-cover"
                    />
                  ) : (
                    <div className="flex aspect-video items-center justify-center rounded border border-dashed border-mist/20 text-sm text-ash">
                      Kein Thumbnail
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
                  Draft/Preview erlauben (niedrige Qualität)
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
                        ? "Thumbnail gesetzt"
                        : ytResult.thumbnail_set === false
                          ? `Thumbnail fehlgeschlagen${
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
                Instagram, Spotify und Shopify — jeweils erst Ja-Freigabe, dann
                Publish. Tokens in .env; ohne Config bleibt der Button inaktiv.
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
                          Status: {p.publish_status}
                          {!p.configured ? " · nicht konfiguriert" : ""}
                          {p.external_id ? ` · ID ${p.external_id}` : ""}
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
          </section>
        )}
          </div>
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
  if (access) {
    if (missingRequired > 0) {
      summary = `${missingRequired} fehlen`;
      summaryTone = "bg-ember/15 text-ember hover:bg-ember/25";
    } else if (ytQuotaFresh) {
      summary = "YT Quota";
      summaryTone = "bg-panel text-ash hover:text-mist";
    } else if (access.all_required_set) {
      summary = "Dienste ok";
      summaryTone = "bg-panel text-mist/80 hover:text-mist";
    } else {
      summary = "Dienste";
    }
  }

  return (
    <div className="relative">
      <button
        type="button"
        data-testid="services-menu-toggle"
        aria-expanded={open}
        onClick={onToggle}
        className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${summaryTone}`}
      >
        {summary}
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

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-[0.18em] text-ash">{label}</dt>
      <dd className="mt-1 font-display text-xl text-mist">{value}</dd>
    </div>
  );
}
