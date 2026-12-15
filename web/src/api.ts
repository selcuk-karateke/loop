const API_BASE = import.meta.env.VITE_API_BASE ?? "";

/** Central request activity — UI subscribes via subscribeActivity. */
export type ActivityState = {
  pending: number;
  busy: boolean;
  label: string | null;
  lastError: string | null;
  /** ISO time of last error */
  lastErrorAt: string | null;
  /** Step/label where last error occurred */
  lastErrorStep: string | null;
  /** Elapsed ms at error time */
  lastErrorElapsedMs: number | null;
  /** Client clock when current top activity began */
  startedAt: number | null;
  jobId: string | null;
  jobKind: string | null;
  jobStatus: string | null;
  progressPercent: number | null;
  progressStep: string | null;
};

type Listener = () => void;

let activity: ActivityState = {
  pending: 0,
  busy: false,
  label: null,
  lastError: null,
  lastErrorAt: null,
  lastErrorStep: null,
  lastErrorElapsedMs: null,
  startedAt: null,
  jobId: null,
  jobKind: null,
  jobStatus: null,
  progressPercent: null,
  progressStep: null,
};

const listeners = new Set<Listener>();
const labelStack: string[] = [];
const startedAtStack: number[] = [];

function emit() {
  activity = {
    ...activity,
    busy: activity.pending > 0,
    label: labelStack.length ? labelStack[labelStack.length - 1]! : null,
    startedAt: startedAtStack.length
      ? startedAtStack[startedAtStack.length - 1]!
      : null,
  };
  listeners.forEach((l) => l());
}

function beginActivity(label: string) {
  activity.pending += 1;
  labelStack.push(label);
  startedAtStack.push(Date.now());
  emit();
}

function endActivity() {
  activity.pending = Math.max(0, activity.pending - 1);
  labelStack.pop();
  startedAtStack.pop();
  if (activity.pending === 0) {
    activity = {
      ...activity,
      jobId: null,
      jobKind: null,
      jobStatus: null,
      progressPercent: null,
      progressStep: null,
    };
  }
  emit();
}

function patchActivity(partial: Partial<ActivityState>) {
  activity = { ...activity, ...partial };
  emit();
}

export function getActivity(): ActivityState {
  return activity;
}

export function subscribeActivity(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function clearActivityError() {
  activity = {
    ...activity,
    lastError: null,
    lastErrorAt: null,
    lastErrorStep: null,
    lastErrorElapsedMs: null,
  };
  emit();
}

export function setActivityError(message: string, step?: string | null) {
  const started = activity.startedAt;
  activity = {
    ...activity,
    lastError: message,
    lastErrorAt: new Date().toISOString(),
    lastErrorStep:
      step ??
      activity.progressStep ??
      activity.label ??
      null,
    lastErrorElapsedMs: started != null ? Math.max(0, Date.now() - started) : null,
  };
  emit();
}

/** Format elapsed milliseconds as m:ss or h:mm:ss. */
export function formatElapsed(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** Known pipeline phases for a job kind or activity label — UI checklist. */
export function jobPhasesFor(
  kindOrLabel: string | null | undefined,
): { id: string; label: string }[] {
  const key = (kindOrLabel || "").toLowerCase();
  if (/full|langvideo|final-mix/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "bed", label: "Audio-Bett" },
      { id: "mix", label: "Langvideo-Mix" },
      { id: "export", label: "Export" },
    ];
  }
  if (/scene|option|higgsfield|seedance/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "prompt", label: "Prompts" },
      { id: "gen", label: "Erzeugen" },
      { id: "save", label: "Speichern" },
    ];
  }
  if (/audio|ambiente|umgebungston/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "gen", label: "Ton erzeugen" },
      { id: "save", label: "Speichern" },
    ];
  }
  if (/draft|vorschau|preview|kurzvorschau/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "render", label: "Rendern" },
      { id: "qc", label: "Prüfen" },
      { id: "save", label: "Speichern" },
    ];
  }
  if (/final-loop|1080|endclip/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "render", label: "1080p rendern" },
      { id: "seam", label: "Nahtprüfung" },
      { id: "save", label: "Speichern" },
    ];
  }
  if (/run starten|create_run|prompt/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "prompt", label: "Prompt bauen" },
      { id: "ready", label: "Run bereit" },
    ];
  }
  if (/youtube|upload|publish/.test(key)) {
    return [
      { id: "queue", label: "Warteschlange" },
      { id: "upload", label: "Upload" },
      { id: "meta", label: "Metadaten" },
      { id: "done", label: "Fertig" },
    ];
  }
  if (/recherche|research|niche|look|zugang|laden/.test(key)) {
    return [
      { id: "start", label: "Start" },
      { id: "work", label: "Läuft" },
      { id: "done", label: "Fertig" },
    ];
  }
  return [
    { id: "start", label: "Start" },
    { id: "work", label: "Läuft" },
    { id: "done", label: "Fertig" },
  ];
}

/** Soft phase index from percent / status when backend has no fine steps. */
export function activePhaseIndex(
  phases: { id: string; label: string }[],
  opts: {
    percent: number | null;
    status: string | null;
    stepLabel: string | null;
    elapsedMs: number;
  },
): number {
  const n = Math.max(1, phases.length);
  if (opts.status === "completed" || (opts.percent != null && opts.percent >= 100)) {
    return n - 1;
  }
  if (opts.status === "failed") {
    return Math.min(n - 1, Math.max(0, Math.floor(((opts.percent ?? 30) / 100) * (n - 1))));
  }
  if (opts.status === "queued" || (opts.percent != null && opts.percent < 15)) {
    return 0;
  }
  if (opts.percent != null) {
    return Math.min(n - 1, Math.max(0, Math.floor((opts.percent / 100) * (n - 1))));
  }
  // Time heuristic for silent jobs (no percent yet)
  const buckets = [0, 8_000, 45_000, 120_000];
  let idx = 0;
  for (let i = 0; i < buckets.length && i < n - 1; i++) {
    if (opts.elapsedMs >= buckets[i]!) idx = Math.min(n - 2, i);
  }
  return idx;
}

function friendlyNetworkError(raw: string): string {
  return raw === "Failed to fetch" ||
    raw === "NetworkError when attempting to fetch resource."
    ? "Keine Verbindung zur API (Failed to fetch). Backend auf :8787 prüfen oder Seite neu laden — lange Generierungen bitte nicht abbrechen."
    : raw;
}

function isTransientNetworkError(msg: string): boolean {
  return (
    msg.includes("Failed to fetch") ||
    msg.includes("Keine Verbindung") ||
    msg.includes("NetworkError") ||
    msg.includes("network error") ||
    msg.includes("Load failed")
  );
}

async function parseError(res: Response): Promise<Error> {
  let detail: unknown = res.statusText;
  try {
    const body = await res.json();
    detail = body.detail ?? body;
  } catch {
    /* ignore */
  }
  const msg =
    typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail
            .map((d) =>
              typeof d === "object" && d && "msg" in d
                ? String((d as { msg: unknown }).msg)
                : JSON.stringify(d),
            )
            .join("; ")
        : typeof detail === "object" &&
            detail &&
            "message" in detail &&
            typeof (detail as { message: unknown }).message === "string"
          ? String((detail as { message: string }).message)
          : JSON.stringify(detail);
  return new Error(
    res.status >= 500
      ? `Serverfehler ${res.status}: ${msg}`
      : msg || `HTTP ${res.status}`,
  );
}

/** Low-level fetch without activity bookkeeping (used while polling). */
async function rawRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm =
    typeof FormData !== "undefined" && init?.body instanceof FormData;
  const headers: Record<string, string> = {
    ...(isForm ? {} : { "Content-Type": "application/json" }),
    ...((init?.headers as Record<string, string> | undefined) ?? {}),
  };
  if (isForm) {
    delete headers["Content-Type"];
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    throw await parseError(res);
  }
  return (await res.json()) as T;
}

function isAbortError(err: unknown): boolean {
  if (err == null || typeof err !== "object") return false;
  const name = (err as { name?: string }).name;
  if (name === "AbortError") return true;
  const msg = err instanceof Error ? err.message : String(err);
  return /aborted|abgebrochen/i.test(msg);
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Abgebrochen", "AbortError"));
      return;
    }
    const id = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      window.clearTimeout(id);
      reject(new DOMException("Abgebrochen", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

type JobEnvelope = {
  job?: { id: string; status: string; error?: string; kind?: string };
  run?: RunPayload;
  result?: { run?: RunPayload };
};

/**
 * Start a long backend job (returns immediately) and poll until done.
 * Keeps one activity span open so the UI spinner stays visible.
 * Pass init.signal (AbortSignal) to cancel polling cleanly.
 */
async function requestRunJob(
  path: string,
  init: RequestInit | undefined,
  label: string,
): Promise<RunPayload> {
  // RequestInit.signal is AbortSignal | null; sleep/fetch helpers want undefined not null
  const signal = init?.signal ?? undefined;
  beginActivity(label);
  try {
    const started = await rawRequest<
      JobEnvelope &
        RunPayload & {
          job?: {
            id: string;
            status: string;
            error?: string;
            kind?: string;
            progress?: number;
            progress_percent?: number;
            progress_step?: string;
            step?: string;
          };
        }
    >(path, init);

    // Sync reject / legacy plain RunPayload
    if (!started.job?.id) {
      if (started.run_id) return started as RunPayload;
      if (started.run) return started.run;
      throw new Error("Unerwartete API-Antwort (kein Job, kein Run)");
    }

    const jobId = started.job.id;
    const runId = started.run?.run_id;
    let transientFails = 0;

    const syncJobProgress = (job: {
      id?: string;
      status?: string;
      kind?: string;
      error?: string;
      progress?: number;
      progress_percent?: number;
      progress_step?: string;
      step?: string;
    }) => {
      const pct =
        typeof job.progress_percent === "number"
          ? job.progress_percent
          : typeof job.progress === "number"
            ? job.progress
            : null;
      patchActivity({
        jobId: job.id ?? jobId,
        jobKind: job.kind ?? started.job?.kind ?? null,
        jobStatus: job.status ?? null,
        progressPercent:
          pct != null ? Math.max(0, Math.min(100, pct)) : activity.progressPercent,
        progressStep: job.progress_step || job.step || activity.progressStep,
      });
    };

    syncJobProgress(started.job);

    for (;;) {
      if (signal?.aborted) {
        throw new DOMException("Abgebrochen", "AbortError");
      }
      await sleep(1500, signal);
      try {
        const job = await rawRequest<{
          id: string;
          status: string;
          error?: string;
          kind?: string;
          result?: { run?: RunPayload };
          run_id?: string;
          progress?: number;
          progress_percent?: number;
          progress_step?: string;
          step?: string;
        }>(`/api/jobs/${jobId}`, { signal });
        transientFails = 0;
        syncJobProgress(job);

        if (job.status === "completed") {
          // Always refresh via GET so disk re-seed (URLs/options) is current
          const id =
            runId ?? job.run_id ?? job.result?.run?.run_id ?? undefined;
          if (id) {
            return await rawRequest<RunPayload>(`/api/runs/${id}`, { signal });
          }
          if (job.result?.run) return job.result.run;
          throw new Error("Job fertig, aber kein Run in der Antwort");
        }
        if (job.status === "failed") {
          const failStep = job.progress_step || job.step || label;
          throw Object.assign(new Error(job.error || "Job fehlgeschlagen"), {
            step: failStep,
          });
        }
        // still queued/running — keep polling under the same activity label
      } catch (pollErr) {
        if (isAbortError(pollErr) || signal?.aborted) {
          throw pollErr instanceof Error
            ? pollErr
            : new DOMException("Abgebrochen", "AbortError");
        }
        const msg =
          pollErr instanceof Error ? pollErr.message : String(pollErr);
        // Tolerate short network blips while the job is still running
        if (isTransientNetworkError(msg)) {
          transientFails += 1;
          if (transientFails <= 20) continue;
        }
        throw pollErr;
      }
    }
  } catch (e) {
    // User / effect abort — end quietly, do not paint as network failure
    if (isAbortError(e) || signal?.aborted) {
      throw e instanceof Error
        ? e
        : new DOMException("Abgebrochen", "AbortError");
    }
    const raw = e instanceof Error ? e.message : String(e);
    const friendly = friendlyNetworkError(raw);
    const step =
      e && typeof e === "object" && "step" in e
        ? String((e as { step?: unknown }).step ?? "")
        : activity.progressStep;
    if (!activity.lastError) {
      setActivityError(friendly, step || null);
    }
    if (e instanceof Error) {
      e.message = friendly;
      throw e;
    }
    throw new Error(friendly);
  } finally {
    endActivity();
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
  label?: string,
): Promise<T> {
  const statusLabel = label ?? `${init?.method ?? "GET"} ${path}`;
  beginActivity(statusLabel);
  try {
    return await rawRequest<T>(path, init);
  } catch (e) {
    const raw = e instanceof Error ? e.message : String(e);
    const friendly = friendlyNetworkError(raw);
    if (!activity.lastError) {
      setActivityError(friendly);
    }
    if (e instanceof Error) {
      e.message = friendly;
      throw e;
    }
    throw new Error(friendly);
  } finally {
    endActivity();
  }
}

export type Example = {
  id: string;
  topic: string;
  look: string;
  category?: string;
};

export type NicheLiveScores = {
  available?: boolean;
  live?: boolean;
  from_cache?: boolean;
  volume_0_100?: number | null;
  volume_label?: string | null;
  competition_0_100?: number | null;
  competition_label?: string | null;
  growth_0_100?: number | null;
  growth_label?: string | null;
  avg_views?: number | null;
  video_count?: number | null;
  live_keyword?: string | null;
  error?: string | null;
};

export type Niche = {
  id: string;
  priority: number;
  label_de: string;
  label_en: string;
  live_keyword?: string;
  default_topic: string;
  default_look: string;
  keywords: string[];
  notes_de: string;
  hint_volume?: string | null;
  hint_competition?: string | null;
  live?: NicheLiveScores | null;
  /** catalog | custom — custom niches are user-defined */
  source?: "catalog" | "custom" | string;
  custom?: boolean;
};

export type NicheCheck = {
  ok: boolean;
  topic: string;
  matched_niche_id: string | null;
  matched_label_de: string | null;
  match_score: number;
  recommended_niche_id: string;
  recommended_label_de: string;
  recommended_topic: string;
  recommended_look: string;
  keywords_suggested: string[];
  warnings: string[];
  traps: string[];
  source: string;
};

export type ResearchPreview = {
  ok: boolean;
  topic: string;
  summary: {
    keyword: string;
    video_count: number;
    videos_with_views: number;
    avg_views: number | null;
    median_views: number | null;
    newest_uploads: {
      title?: string | null;
      channel?: string | null;
      uploaded?: string | null;
      views?: number | null;
      video_id?: string | null;
    }[];
    competition_0_100: number | null;
    competition_label: string | null;
    competition_channel_count?: number | null;
    trend_interest_0_100: number | null;
    trend_keyword?: string | null;
    trend_source?: string | null;
    absolute_volume: boolean;
    live: boolean;
    from_cache: boolean;
    source?: string | null;
    source_label?: string | null;
    ok: boolean;
    missing: string[];
    fetched_at?: string | null;
  };
  items: {
    title: string;
    channel?: string | null;
    views: number | null;
    uploaded?: string | null;
    video_id?: string | null;
    thumbnail?: string | null;
    duration?: string | null;
    description?: string | null;
    likes?: number | null;
    comment_count?: number | null;
    category?: string | null;
    is_sample?: boolean;
  }[];
  notes?: string[];
  source?: string;
  source_label?: string;
  from_cache?: boolean;
  fetched_at?: string | null;
  error_message?: string | null;
  trends_proxy?: {
    ok?: boolean;
    disclaimer?: string;
    error_message?: string | null;
    absolute_volume?: boolean;
  };
  decision_hint?: string;
};

export type AccessItem = {
  id: string;
  name: string;
  kind: string;
  required: boolean;
  required_label: string;
  set: boolean;
  detail: string;
  env_vars: string[];
  api_ok?: boolean | null;
  api_error?: string;
};

export type AccessStatus = {
  items: AccessItem[];
  missing: AccessItem[];
  missing_required: AccessItem[];
  warnings?: { id: string; name: string; message?: string }[];
  youtube_api?: {
    ok?: boolean | null;
    http_status?: number | null;
    error_code?: string | null;
    error_reason?: string | null;
    message?: string | null;
  } | null;
  all_required_set: boolean;
  all_set: boolean;
};

export type SceneOption = {
  id: string;
  label: string;
  prompt: string;
  url: string;
  sample?: boolean;
  is_sample?: boolean;
  /** Changes each generate — used as mediaUrl cache-buster. */
  cache_bust?: string | number | null;
  seed?: number | null;
  variant?: string | null;
};

export type AmbientAudioSource =
  | "ffmpeg_piano"
  | "seedance_clip"
  | "higgsfield_seed_audio";

export type AmbientAudioSourceOption = {
  id: AmbientAudioSource;
  label: string;
  available: boolean;
};

export type AudioOption = {
  id: string;
  role: string;
  label: string;
  kind: string;
  url: string | null;
  preview_url?: string | null;
  full_url?: string | null;
  note?: string;
  sample?: boolean;
  is_sample?: boolean;
  gain_db?: number;
};

export type ThumbOption = {
  id: string;
  label: string;
  url: string;
  file?: string;
  preset?: string;
  /** Changes each generate — mediaUrl cache-buster. */
  cache_bust?: string | number | null;
  is_sample?: boolean;
};

export type RunPayload = {
  run_id: string;
  topic: string;
  theme_id: string;
  stage: string;
  duration_minutes: number;
  title: string | null;
  description: string | null;
  look: string;
  wizard: {
    step?: number;
    look?: string;
    niche_id?: string | null;
    scene_options?: SceneOption[];
    audio_options?: AudioOption[];
    thumbnail_options?: ThumbOption[];
    scene_selected?: string | null;
    thumbnail_selected?: string | null;
    audio_approved?: boolean | null;
    preview_approved?: boolean | null;
    draft_approved?: boolean | null;
    draft_error?: string | null;
    loop_final_approved?: boolean | null;
    audio_source?: "clip" | "separate" | "piano" | string | null;
    ambient_audio_source?: AmbientAudioSource | string | null;
    finalize_mode?: string | null;
    is_sample_run?: boolean;
    allow_sample_export?: boolean;
    youtube_publish_approved?: boolean | null;
    youtube_video_id?: string | null;
    youtube_url?: string | null;
    music_gain_db?: number;
    clip_gain_db?: number;
    full_job_id?: string | null;
    test_mode?: boolean;
    prompts?: {
      scene?: string;
      seedance?: string;
      thumbnail?: string;
    };
    prompt_source?: string;
    prompts_edited?: boolean;
  };
  prompts?: {
    scene?: string;
    seedance?: string;
    thumbnail?: string;
  } | null;
  assets?: Record<string, string>;
  status?: {
    stage?: string;
    scene_selected?: string | null;
    audio_approved?: boolean | null;
    preview_approved?: boolean | null;
    draft_approved?: boolean | null;
    loop_final_approved?: boolean | null;
    audio_source?: string | null;
    ambient_audio_source?: string | null;
    finalize_mode?: string | null;
    is_sample_run?: boolean;
    allow_sample_export?: boolean;
    has_loop?: boolean;
    has_scene_still?: boolean;
  };
  research: {
    ok?: boolean;
    query?: string;
    items?: {
      title: string;
      channel?: string | null;
      views: number | null;
      uploaded?: string | null;
      video_id?: string | null;
      thumbnail?: string | null;
      duration?: string | null;
      description?: string | null;
      likes?: number | null;
      comment_count?: number | null;
      category?: string | null;
      is_sample?: boolean;
    }[];
    notes?: string[];
    source?: string;
    source_label?: string;
    is_sample?: boolean;
    skipped?: boolean;
    from_cache?: boolean;
    cached_at?: string | null;
    cache_expires_at?: string | null;
    cache_age_seconds?: number | null;
    cache_ttl_days?: number | null;
    cache_origin?: "db" | "file" | string | null;
    error_code?: string | null;
    error_reason?: string | null;
    error_message?: string | null;
    trends_proxy?: {
      ok?: boolean;
      proxy?: boolean;
      absolute_volume?: boolean;
      disclaimer?: string;
      gprop?: string | null;
      timeframe?: string | null;
      from_cache?: boolean;
      cache_origin?: "db" | "file" | string | null;
      error_message?: string | null;
      series?: {
        keyword: string;
        role?: "winner" | "overheated" | string;
        niche_id?: string | null;
        label?: string;
        snapshot?: string | null;
        latest?: number | null;
        latest_date?: string | null;
      }[];
    };
    volume_rank?: {
      ok?: boolean;
      proxy?: boolean;
      absolute_volume?: boolean;
      disclaimer?: string;
      competition_disclaimer?: string;
      formula?: string;
      notes?: string[];
      series?: {
        keyword: string;
        role?: "winner" | "overheated" | "current" | string;
        label?: string;
        snapshot?: string | null;
        score_0_100?: number | null;
        score_raw?: number | null;
        views_sum?: number | null;
        result_count?: number | null;
        avg_age_days?: number | null;
        available?: boolean;
        source_topic?: string | null;
        competition_0_100?: number | null;
        competition_label?: string | null;
        competition_gini?: number | null;
        competition_channel_count?: number | null;
        competition_video_count?: number | null;
        competition_large_share?: number | null;
        recommended?: boolean;
      }[];
      recommendation?: {
        keyword?: string;
        label?: string;
        niche_id?: string | null;
        score_0_100?: number;
        competition_0_100?: number;
        rule?: string;
        text?: string;
      } | null;
    };
    competition_score?: {
      ok?: boolean;
      proxy?: boolean;
      disclaimer?: string;
      notes?: string[];
      series?: {
        keyword: string;
        role?: string;
        label?: string;
        competition_0_100?: number | null;
        competition_label?: string | null;
        available?: boolean;
      }[];
    };
    niche_recommendation?: {
      keyword?: string;
      label?: string;
      niche_id?: string | null;
      score_0_100?: number;
      competition_0_100?: number;
      competition_label?: string | null;
      rule?: string;
      text?: string;
    } | null;
  };
  niche?: {
    ok?: boolean;
    matched_niche_id?: string | null;
    matched_label_de?: string | null;
    recommended_niche_id?: string | null;
    warnings?: string[];
    traps?: string[];
    source?: string;
    overridden?: boolean;
  } | null;
  qc: Record<string, unknown>;
  generators?: { artifact: string; generator: string }[];
  urls: {
    preview: string | null;
    draft: string | null;
    draft_seam: string | null;
    loop?: string | null;
    music: string | null;
    music_seam: string | null;
    final_loop: string | null;
    final_loop_seam: string | null;
    thumbnail: string | null;
    full: string | null;
  };
  notes: string[];
};

export const api = {
  health: () =>
    request<{
      ok: boolean;
      examples: Example[];
      full_minutes_default: number;
      access?: AccessStatus;
      openrouter_configured?: boolean;
      openrouter_default_model?: string;
      higgsfield?: {
        configured?: boolean;
        seed_audio_available?: boolean;
      };
      ambient_audio_sources?: {
        default: AmbientAudioSource | string;
        options: AmbientAudioSourceOption[];
      };
    }>("/api/health", undefined, "Zugänge prüfen…"),
  access: () =>
    request<AccessStatus>("/api/access", undefined, "Zugänge laden…"),
  generateExamples: (body?: {
    topic?: string;
    model?: string;
    per_category?: number;
  }) =>
    request<{
      examples: Example[];
      source: string;
      model?: string | null;
      ok?: boolean;
      error?: string | null;
      note?: string;
      openrouter_configured?: boolean;
      openrouter_default_model?: string;
    }>(
      "/api/examples/generate",
      { method: "POST", body: JSON.stringify(body ?? {}) },
      "Beispiele per KI generieren…",
    ),
  generateLooks: (body: { topic: string; count?: number; model?: string }) =>
    request<{
      topic: string;
      looks: string[];
      source: string;
      model?: string | null;
      ok?: boolean;
      error?: string | null;
      note?: string;
    }>(
      "/api/examples/looks",
      { method: "POST", body: JSON.stringify(body) },
      "Look laden…",
    ),
  listNiches: (opts?: { live?: boolean; force?: boolean }) => {
    const live = opts?.live !== false;
    const force = Boolean(opts?.force);
    const q = new URLSearchParams({
      live: live ? "true" : "false",
      force: force ? "true" : "false",
    });
    return request<{
      niches: Niche[];
      default_niche_id: string;
      catalog_count?: number;
      custom_count?: number;
      note?: string;
      live_scores?: {
        ok?: boolean;
        live?: boolean;
        quota_exhausted?: boolean;
        error_message?: string | null;
        fetched_at?: string | null;
        scored_count?: number;
        note?: string;
      } | null;
    }>(`/api/niches?${q}`, undefined, "Nischen laden…");
  },
  createNiche: (body: {
    id?: string;
    label_de: string;
    default_look: string;
    keywords?: string[];
    notes_de?: string;
    default_topic?: string;
    live_keyword?: string;
  }) =>
    request<{ niche: Niche; ok: boolean }>(
      "/api/niches",
      { method: "POST", body: JSON.stringify(body) },
      "Eigene Nische speichern…",
    ),
  completeNicheLook: (body: {
    keywords: string;
    name?: string;
    fill_name?: boolean;
    model?: string;
  }) =>
    request<{
      ok: boolean;
      look: string;
      label_de?: string | null;
      source?: string;
      model?: string | null;
      error?: string | null;
      note?: string;
      openrouter_configured?: boolean;
    }>(
      "/api/niches/complete-look",
      { method: "POST", body: JSON.stringify(body) },
      "Look vervollständigen…",
    ),
  deleteCustomNiche: (nicheId: string) =>
    request<{ ok: boolean; id: string; deleted: boolean }>(
      `/api/niches/custom/${encodeURIComponent(nicheId)}`,
      { method: "DELETE" },
      "Eigene Nische löschen…",
    ),
  checkNiche: (body: { topic: string }) =>
    request<NicheCheck>(
      "/api/niches/check",
      { method: "POST", body: JSON.stringify(body) },
      "Nische prüfen…",
    ),
  youtubeQuota: () =>
    request<{
      ok: boolean;
      status: "available" | "exhausted" | "no_key" | string;
      exhausted: boolean;
      available: boolean;
      message: string;
      key_configured?: boolean;
      source?: string;
      day_pacific?: string;
      http_status?: number | null;
      error_reason?: string | null;
      checked_at?: string | null;
    }>("/api/youtube/quota", undefined, "YouTube-Quota…"),
  researchPreview: (body: { topic: string; force?: boolean }) =>
    request<ResearchPreview>(
      "/api/research/preview",
      {
        method: "POST",
        body: JSON.stringify({
          topic: body.topic,
          force: body.force === true,
        }),
      },
      "Live-Recherche…",
    ),
  listRuns: () =>
    request<{
      runs: {
        run_id: string;
        topic: string;
        stage: string;
        updated_at: string;
        step?: number;
        look?: string;
        duration_minutes?: number | null;
        full_job_id?: string | null;
        full_job_status?: string | null;
        has_scene?: boolean;
        has_loop?: boolean;
        has_music?: boolean;
        has_thumbnail?: boolean;
        has_full?: boolean;
      }[];
    }>("/api/runs", undefined, "Runs laden…"),
  preferredRun: async () => {
    // Soft probe — 404/500 must not paint Job Progress / global error chrome
    try {
      return await rawRequest<RunPayload>("/api/runs/latest/preferred");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (/404|Keine Runs/i.test(msg)) {
        throw e;
      }
      // DB/proxy blips: treat as no preferred run for cold start
      throw new Error(msg.includes("Serverfehler") ? "Keine Runs" : msg);
    }
  },
  createRun: (body: {
    topic: string;
    look: string;
    minutes: number;
    niche_id?: string;
    reuse_assets_from?: string;
    skip_research?: boolean;
    allow_niche_warning?: boolean;
  }) =>
    requestRunJob(
      "/api/runs",
      { method: "POST", body: JSON.stringify(body) },
      "Run starten…",
    ),
  uploadAsset: async (
    runId: string,
    kind: "scene" | "loop" | "music" | "thumbnail" | "sfx",
    file: File,
  ) => {
    const body = new FormData();
    body.append("kind", kind);
    body.append("file", file);
    return request<RunPayload>(
      `/api/runs/${runId}/assets/upload`,
      { method: "POST", body },
      "Eigene Datei hochladen…",
    );
  },
  getRun: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}`, undefined, "Run laden…"),
  research: (runId: string, opts?: { force?: boolean }) =>
    request<RunPayload>(
      `/api/runs/${runId}/research${opts?.force ? "?force=true" : ""}`,
      { method: "POST" },
      "YouTube-Recherche…",
    ),
  generateScenes: (
    runId: string,
    body?: { test_mode?: boolean; force?: boolean },
  ) =>
    requestRunJob(
      `/api/runs/${runId}/scenes/generate`,
      {
        method: "POST",
        body: JSON.stringify(body ?? { test_mode: false, force: true }),
      },
      body?.test_mode
        ? "Beispielbilder erzeugen…"
        : "Szenenbilder erzeugen…",
    ),
  selectScene: (runId: string, option_id: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/scenes/select`,
      { method: "POST", body: JSON.stringify({ option_id }) },
      "Szene speichern…",
    ),
  getPrompts: (runId: string) =>
    request<{
      prompts: { scene?: string; seedance?: string; thumbnail?: string };
      source?: string;
      edited?: boolean;
    }>(`/api/runs/${runId}/prompts`, undefined, "Prompts laden…"),
  updatePrompts: (
    runId: string,
    body: { scene?: string; seedance?: string; thumbnail?: string },
  ) =>
    request<RunPayload>(
      `/api/runs/${runId}/prompts`,
      { method: "PUT", body: JSON.stringify(body) },
      "Prompts speichern…",
    ),
  regeneratePrompts: (runId: string) =>
    requestRunJob(
      `/api/runs/${runId}/prompts/regenerate`,
      { method: "POST" },
      "Prompts neu erzeugen…",
    ),
  setAmbientAudioSource: (
    runId: string,
    ambient_source: AmbientAudioSource | string,
  ) =>
    request<RunPayload>(
      `/api/runs/${runId}/audio/source`,
      {
        method: "POST",
        body: JSON.stringify({ ambient_source }),
      },
      "Audio-Quelle speichern…",
    ),
  generateAudio: (
    runId: string,
    body?: { ambient_source?: AmbientAudioSource | string },
  ) =>
    requestRunJob(
      `/api/runs/${runId}/audio/generate`,
      {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      },
      "Umgebungston erzeugen…",
    ),
  approveAudio: (runId: string, approved: boolean, music_gain_db?: number) =>
    approved
      ? requestRunJob(
          `/api/runs/${runId}/audio/approve`,
          {
            method: "POST",
            body: JSON.stringify({ approved, music_gain_db }),
          },
          "Audio freigeben und Kurzvorschau bauen…",
        )
      : request<RunPayload>(
          `/api/runs/${runId}/audio/approve`,
          {
            method: "POST",
            body: JSON.stringify({ approved, music_gain_db }),
          },
          "Audio ablehnen…",
        ),
  setMusicGain: (runId: string, music_gain_db: number) =>
    request<RunPayload>(
      `/api/runs/${runId}/audio/gain`,
      { method: "POST", body: JSON.stringify({ music_gain_db }) },
      "Musik-Lautstärke speichern…",
    ),
  setClipGain: (runId: string, clip_gain_db: number) =>
    request<RunPayload>(
      `/api/runs/${runId}/audio/clip-gain`,
      { method: "POST", body: JSON.stringify({ clip_gain_db }) },
      "Clip-Lautstärke speichern…",
    ),
  generateLoop: (runId: string) =>
    requestRunJob(
      `/api/runs/${runId}/loop/generate`,
      { method: "POST" },
      "Seedance-Clip erzeugen…",
    ),
  generateHiggsfield: (
    runId: string,
    body?: { force_scene?: boolean; force_loop?: boolean; finalize?: boolean },
  ) =>
    requestRunJob(
      `/api/runs/${runId}/generate`,
      { method: "POST", body: JSON.stringify(body ?? {}) },
      "Higgsfield erzeugen (Bild + Seedance)…",
    ),
  draft: (runId: string) =>
    requestRunJob(
      `/api/runs/${runId}/draft`,
      { method: "POST" },
      "Kurzvorschau rendern…",
    ),
  preview: (runId: string) =>
    requestRunJob(
      `/api/runs/${runId}/preview`,
      { method: "POST" },
      "Vorschau rendern…",
    ),
  approvePreview: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/preview/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "Kurzvorschau freigeben…" : "Kurzvorschau ablehnen…",
    ),
  finalLoop: (runId: string) =>
    requestRunJob(
      `/api/runs/${runId}/final-loop`,
      { method: "POST" },
      "1080p-Clip rendern…",
    ),
  approveFinalLoop: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/final-loop/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "1080p-Clip freigeben…" : "1080p-Clip ablehnen…",
    ),
  generateThumbnails: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/thumbnails/generate`,
      { method: "POST" },
      "Titelbild erzeugen…",
    ),
  selectThumbnail: (runId: string, option_id: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/thumbnails/select`,
      { method: "POST", body: JSON.stringify({ option_id }) },
      "Titelbild wählen…",
    ),
  allowSampleExport: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/export/allow-sample`,
      { method: "POST", body: JSON.stringify({ approved }) },
      "Testlauf-Export freigeben…",
    ),
  full: (runId: string) =>
    request<{
      job: {
        id: string;
        status: string;
        minutes: number;
        progress?: number;
        progress_percent?: number;
        progress_step?: string;
      };
      run: RunPayload;
    }>(`/api/runs/${runId}/full`, { method: "POST" }, "Langvideo starten…"),
  /** Quiet poll — no activity error spam on transient Failed to fetch. */
  job: (jobId: string, init?: { signal?: AbortSignal }) =>
    rawRequest<{
      id: string;
      status: string;
      error?: string;
      result?: unknown;
      run_id?: string;
      kind?: string;
      progress?: number;
      progress_percent?: number;
      progress_step?: string;
      step?: string;
    }>(`/api/jobs/${jobId}`, { signal: init?.signal }),
  output: (runId: string, allowSample = false) =>
    request<{
      title: string;
      description: string;
      files: { name: string; size: number; url: string; is_sample?: boolean }[];
      published: boolean;
      note: string;
      is_sample?: boolean;
      thumbnail_options?: ThumbOption[];
      thumbnail_selected?: string | null;
    }>(
      `/api/runs/${runId}/output${allowSample ? "?allow_sample=true" : ""}`,
      undefined,
      "Ausgabe laden…",
    ),
  youtubeOAuthStatus: () =>
    request<{
      configured: boolean;
      authorized: boolean;
      redirect_uri: string;
      scope: string;
      setup_help?: string | null;
      client_id_set?: boolean;
      client_secret_set?: boolean;
    }>("/api/youtube/oauth/status", undefined, "YouTube-OAuth Status…"),
  youtubeOAuthStart: () =>
    request<{
      ok: boolean;
      auth_url: string | null;
      error?: string;
      setup_help?: string | null;
    }>("/api/youtube/oauth/start", { method: "POST" }, "YouTube-Login starten…"),
  youtubeOAuthDisconnect: () =>
    request<{ ok: boolean }>("/api/youtube/oauth/disconnect", {
      method: "POST",
    }, "YouTube trennen…"),
  higgsfieldOAuthStatus: () =>
    request<{
      configured: boolean;
      authorized: boolean;
      access_token_valid: boolean;
      has_refresh_token: boolean;
      redirect_uri: string;
      scopes: string;
      client_id_set?: boolean;
      client_id?: string | null;
      expires_at?: number | null;
      env_bearer_set?: boolean;
      setup_help?: string | null;
    }>("/api/higgsfield/oauth/status", undefined, "Higgsfield-OAuth Status…"),
  higgsfieldOAuthStart: () =>
    request<{
      ok: boolean;
      auth_url: string | null;
      state?: string;
      redirect_uri?: string;
      client_id?: string;
      error?: string;
      setup_help?: string | null;
    }>(
      "/api/higgsfield/oauth/start",
      { method: "POST" },
      "Higgsfield-Login starten…",
    ),
  higgsfieldOAuthDisconnect: () =>
    request<{ ok: boolean }>("/api/higgsfield/oauth/disconnect", {
      method: "POST",
    }, "Higgsfield trennen…"),
  youtubePrepare: (runId: string, allowLowQuality = false) =>
    request<YouTubePrepare>(
      `/api/runs/${runId}/youtube/prepare?allow_low_quality=${
        allowLowQuality ? "true" : "false"
      }`,
      undefined,
      "YouTube-Vorschau laden…",
    ),
  youtubeApprovePublish: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/youtube/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "Upload freigeben…" : "Freigabe zurücknehmen…",
    ),
  publishStatus: (runId: string) =>
    request<{
      run_id: string;
      platforms: {
        target: string;
        label: string;
        approved: boolean;
        publish_status: string;
        external_id?: string | null;
        external_url?: string | null;
        error?: { code?: string; message?: string } | null;
        configured: boolean;
        authorized: boolean;
      }[];
    }>(`/api/runs/${runId}/publish/status`, undefined, "Publish-Status…"),
  publishApprove: (runId: string, target: string, approved: boolean) =>
    request<{
      platforms: {
        target: string;
        label: string;
        approved: boolean;
        publish_status: string;
        external_id?: string | null;
        external_url?: string | null;
        configured: boolean;
        authorized: boolean;
      }[];
    }>(
      `/api/runs/${runId}/publish/${target}/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "Freigabe…" : "Freigabe zurück…",
    ),
  publishPlatform: async (
    runId: string,
    target: string,
    body?: {
      confirmed?: boolean;
      title?: string;
      description?: string;
      allow_low_quality?: boolean;
    },
  ) => {
    beginActivity(`Publish ${target}…`);
    try {
      const started = await rawRequest<{
        job: { id: string; status: string };
        run: RunPayload;
        status?: { platforms: unknown[] };
      }>(`/api/runs/${runId}/publish/${target}`, {
        method: "POST",
        body: JSON.stringify({ confirmed: true, ...body }),
      });
      const jobId = started.job.id;
      for (;;) {
        await sleep(2000);
        const job = await rawRequest<{
          id: string;
          status: string;
          error?: string;
          result?: { run?: RunPayload; status?: unknown; publish?: unknown };
        }>(`/api/jobs/${jobId}`);
        if (job.status === "completed") {
          return {
            run: job.result?.run ?? started.run,
            status: job.result?.status ?? started.status,
            publish: job.result?.publish,
          };
        }
        if (job.status === "failed") {
          throw new Error(job.error || `${target} publish failed`);
        }
      }
    } finally {
      endActivity();
    }
  },
  youtubePublish: async (
    runId: string,
    body?: {
      privacy_status?: "private" | "unlisted" | "public";
      title?: string;
      description?: string;
      tags?: string[];
      category_id?: string;
      allow_low_quality?: boolean;
      confirmed?: boolean;
    },
  ) => {
    beginActivity("Auf YouTube hochladen…");
    try {
      const started = await rawRequest<{
        job: { id: string; status: string };
        run: RunPayload;
        preview?: { title?: string; file?: string; quality?: string };
      }>(`/api/runs/${runId}/youtube/publish`, {
        method: "POST",
        body: JSON.stringify({
          privacy_status: "private",
          confirmed: true,
          ...body,
        }),
      });
      const jobId = started.job.id;
      let transientFails = 0;
      for (;;) {
        await sleep(2000);
        try {
          const job = await rawRequest<{
            id: string;
            status: string;
            error?: string;
            result?: {
              youtube?: YouTubePublishResult;
              run?: RunPayload;
            };
          }>(`/api/jobs/${jobId}`);
          transientFails = 0;
          if (job.status === "completed") {
            return {
              youtube: job.result?.youtube ?? null,
              run:
                job.result?.run ??
                (await rawRequest<RunPayload>(`/api/runs/${runId}`)),
            };
          }
          if (job.status === "failed") {
            throw new Error(job.error || "YouTube-Upload fehlgeschlagen");
          }
        } catch (pollErr) {
          const msg =
            pollErr instanceof Error ? pollErr.message : String(pollErr);
          // Job may still be running — tolerate short network blips
          if (isTransientNetworkError(msg)) {
            transientFails += 1;
            if (transientFails <= 20) continue;
          }
          throw pollErr;
        }
      }
    } catch (e) {
      const raw = e instanceof Error ? e.message : String(e);
      const friendly = friendlyNetworkError(raw);
      setActivityError(friendly);
      throw new Error(friendly);
    } finally {
      endActivity();
    }
  },
};

export type YouTubePublishResult = {
  video_id?: string;
  url?: string;
  studio_url?: string;
  privacy_status?: string;
  title?: string;
  description?: string;
  tags?: string[];
  thumbnail_set?: boolean | null;
  thumbnail_error?: string | null;
  quality?: string;
  file_name?: string;
  source_quality?: string;
};

export type YouTubePrepare = {
  run_id: string;
  title: string;
  description: string;
  tags: string[];
  category_id: string;
  privacy_status_default: string;
  video: {
    name?: string;
    rel?: string;
    quality?: string;
    acceptable?: boolean;
    bytes?: number;
    width?: number | null;
    height?: number | null;
    duration_seconds?: number | null;
  } | null;
  video_rel?: string | null;
  video_url?: string | null;
  thumbnail_rel?: string | null;
  thumbnail_url?: string | null;
  candidates?: {
    name: string;
    rel: string;
    quality: string;
    acceptable: boolean;
    bytes: number;
    url?: string;
  }[];
  warnings: string[];
  oauth: {
    configured: boolean;
    authorized: boolean;
    redirect_uri: string;
    setup_help?: string | null;
  };
};

/**
 * Build a browser-fetchable media URL.
 * Optional cacheBust (mtime / generate id) forces a fresh fetch when the
 * same path is rewritten after Higgsfield regeneration.
 */
export function mediaUrl(
  path: string | null | undefined,
  cacheBust?: string | number | null,
): string | undefined {
  if (!path) return undefined;
  const absolute = path.startsWith("http") ? path : `${API_BASE}${path}`;
  if (cacheBust == null || cacheBust === "") return absolute;
  const sep = absolute.includes("?") ? "&" : "?";
  return `${absolute}${sep}v=${encodeURIComponent(String(cacheBust))}`;
}

/** Pipeline milestones for the global progress strip. */
export const PIPELINE_MILESTONES = [
  { id: "topic", label: "Thema" },
  { id: "research", label: "Recherche" },
  { id: "scene", label: "Szene" },
  { id: "audio", label: "Audio" },
  { id: "preview", label: "Vorschau" },
  { id: "render", label: "Render" },
] as const;

export type PipelineMilestoneId = (typeof PIPELINE_MILESTONES)[number]["id"];

export function pipelineProgress(
  run: RunPayload | null,
  uiStep: number,
): { current: PipelineMilestoneId; done: Set<PipelineMilestoneId> } {
  const done = new Set<PipelineMilestoneId>();
  if (!run) {
    return { current: uiStep >= 2 ? "research" : "topic", done };
  }
  done.add("topic");
  const w = run.wizard ?? {};
  const researchOk =
    Boolean(run.research?.ok) &&
    !run.research?.skipped &&
    (run.research?.items?.length ?? 0) > 0;
  if (researchOk || run.research?.skipped) done.add("research");
  if (w.scene_selected) done.add("scene");
  if (w.audio_approved) done.add("audio");
  if (w.preview_approved || w.draft_approved) done.add("preview");
  if (w.loop_final_approved || run.urls?.full) done.add("render");

  let current: PipelineMilestoneId = "topic";
  if (uiStep <= 1) current = "topic";
  else if (uiStep === 2) current = "research";
  else if (uiStep === 3) current = "scene";
  else if (uiStep === 4) current = "audio";
  else if (uiStep === 5) current = "preview";
  else current = "render";
  return { current, done };
}
