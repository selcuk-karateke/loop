const API_BASE = import.meta.env.VITE_API_BASE ?? "";

/** Central request activity — UI subscribes via subscribeActivity. */
export type ActivityState = {
  pending: number;
  busy: boolean;
  label: string | null;
  lastError: string | null;
  /** ISO time of last error */
  lastErrorAt: string | null;
};

type Listener = () => void;

let activity: ActivityState = {
  pending: 0,
  busy: false,
  label: null,
  lastError: null,
  lastErrorAt: null,
};

const listeners = new Set<Listener>();
const labelStack: string[] = [];

function emit() {
  activity = {
    ...activity,
    busy: activity.pending > 0,
    label: labelStack.length ? labelStack[labelStack.length - 1]! : null,
  };
  listeners.forEach((l) => l());
}

function beginActivity(label: string) {
  activity.pending += 1;
  labelStack.push(label);
  emit();
}

function endActivity() {
  activity.pending = Math.max(0, activity.pending - 1);
  labelStack.pop();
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
  activity = { ...activity, lastError: null, lastErrorAt: null };
  emit();
}

export function setActivityError(message: string) {
  activity = {
    ...activity,
    lastError: message,
    lastErrorAt: new Date().toISOString(),
  };
  emit();
}

async function request<T>(
  path: string,
  init?: RequestInit,
  label?: string,
): Promise<T> {
  const statusLabel = label ?? `${init?.method ?? "GET"} ${path}`;
  beginActivity(statusLabel);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      ...init,
    });
    if (!res.ok) {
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
            : JSON.stringify(detail);
      const err = new Error(
        res.status >= 500
          ? `Serverfehler ${res.status}: ${msg}`
          : msg || `HTTP ${res.status}`,
      );
      setActivityError(err.message);
      throw err;
    }
    return (await res.json()) as T;
  } catch (e) {
    const raw = e instanceof Error ? e.message : String(e);
    const friendly =
      raw === "Failed to fetch" || raw === "NetworkError when attempting to fetch resource."
        ? "Keine Verbindung zur API (Failed to fetch). Backend auf :8787 prüfen oder Seite neu laden — lange Generierungen bitte nicht abbrechen."
        : raw;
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
    scene_options?: SceneOption[];
    audio_options?: AudioOption[];
    thumbnail_options?: ThumbOption[];
    scene_selected?: string | null;
    thumbnail_selected?: string | null;
    audio_approved?: boolean | null;
    preview_approved?: boolean | null;
    draft_approved?: boolean | null;
    loop_final_approved?: boolean | null;
    audio_source?: "clip" | "separate" | string | null;
    finalize_mode?: string | null;
    is_sample_run?: boolean;
    allow_sample_export?: boolean;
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
  status?: {
    stage?: string;
    scene_selected?: string | null;
    audio_approved?: boolean | null;
    preview_approved?: boolean | null;
    draft_approved?: boolean | null;
    loop_final_approved?: boolean | null;
    audio_source?: string | null;
    finalize_mode?: string | null;
    is_sample_run?: boolean;
    allow_sample_export?: boolean;
  };
  research: {
    ok?: boolean;
    query?: string;
    items?: {
      title: string;
      channel?: string | null;
      views: number | null;
      uploaded?: string | null;
      is_sample?: boolean;
    }[];
    notes?: string[];
    source?: string;
    source_label?: string;
    is_sample?: boolean;
    skipped?: boolean;
    from_cache?: boolean;
    cached_at?: string | null;
    cache_age_seconds?: number | null;
    error_code?: string | null;
    error_reason?: string | null;
    error_message?: string | null;
  };
  qc: Record<string, unknown>;
  generators?: { artifact: string; generator: string }[];
  urls: {
    preview: string | null;
    draft: string | null;
    draft_seam: string | null;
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
      "Look-Varianten laden…",
    ),
  listRuns: () =>
    request<{
      runs: { run_id: string; topic: string; stage: string; updated_at: string }[];
    }>("/api/runs", undefined, "Runs laden…"),
  preferredRun: () =>
    request<RunPayload>(
      "/api/runs/latest/preferred",
      undefined,
      "Letzten Run laden…",
    ),
  createRun: (body: {
    topic: string;
    look: string;
    minutes: number;
    reuse_assets_from?: string;
    skip_research?: boolean;
  }) =>
    request<RunPayload>(
      "/api/runs",
      { method: "POST", body: JSON.stringify(body) },
      "Run starten…",
    ),
  getRun: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}`, undefined, "Run laden…"),
  research: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/research`,
      { method: "POST" },
      "YouTube-Recherche…",
    ),
  generateScenes: (
    runId: string,
    body?: { test_mode?: boolean; force?: boolean },
  ) =>
    request<RunPayload>(
      `/api/runs/${runId}/scenes/generate`,
      {
        method: "POST",
        body: JSON.stringify(body ?? { test_mode: false, force: true }),
      },
      body?.test_mode
        ? "Test-Optionen (Sample)…"
        : "Generiere Optionen…",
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
  generateAudio: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/audio/generate`,
      { method: "POST" },
      "Warte auf Seedance / Audio laden…",
    ),
  approveAudio: (runId: string, approved: boolean, music_gain_db?: number) =>
    request<RunPayload>(
      `/api/runs/${runId}/audio/approve`,
      {
        method: "POST",
        body: JSON.stringify({ approved, music_gain_db }),
      },
      approved ? "Audio freigeben & Draft bauen…" : "Audio ablehnen…",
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
  generateHiggsfield: (
    runId: string,
    body?: { force_scene?: boolean; force_loop?: boolean; finalize?: boolean },
  ) =>
    request<{ result: unknown; run: RunPayload }>(
      `/api/runs/${runId}/generate`,
      { method: "POST", body: JSON.stringify(body ?? {}) },
      "Higgsfield erzeugen (Bild + Seedance)…",
    ),
  draft: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/draft`,
      { method: "POST" },
      "30s-Draft rendern…",
    ),
  preview: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/preview`,
      { method: "POST" },
      "Vorschau rendern…",
    ),
  approvePreview: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/preview/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "Draft freigeben…" : "Draft ablehnen…",
    ),
  finalLoop: (runId: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/final-loop`,
      { method: "POST" },
      "Final-Loop 1080p rendern…",
    ),
  approveFinalLoop: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/final-loop/approve`,
      { method: "POST", body: JSON.stringify({ approved }) },
      approved ? "Final-Loop freigeben…" : "Final-Loop ablehnen…",
    ),
  selectThumbnail: (runId: string, option_id: string) =>
    request<RunPayload>(
      `/api/runs/${runId}/thumbnails/select`,
      { method: "POST", body: JSON.stringify({ option_id }) },
      "Thumbnail wählen…",
    ),
  allowSampleExport: (runId: string, approved: boolean) =>
    request<RunPayload>(
      `/api/runs/${runId}/export/allow-sample`,
      { method: "POST", body: JSON.stringify({ approved }) },
      "Testlauf-Export freigeben…",
    ),
  full: (runId: string) =>
    request<{
      job: { id: string; status: string; minutes: number };
      run: RunPayload;
    }>(`/api/runs/${runId}/full`, { method: "POST" }, "Langvideo starten…"),
  job: (jobId: string) =>
    request<{ id: string; status: string; error?: string; result?: unknown }>(
      `/api/jobs/${jobId}`,
      undefined,
      "Render-Status…",
    ),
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
};

export function mediaUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  if (path.startsWith("http")) return path;
  return `${API_BASE}${path}`;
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
