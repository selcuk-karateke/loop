const API_BASE = import.meta.env.VITE_API_BASE ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? JSON.stringify(body);
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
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
  note?: string;
  sample?: boolean;
  is_sample?: boolean;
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
    }>("/api/health"),
  access: () => request<AccessStatus>("/api/access"),
  generateExamples: (body?: { topic?: string; model?: string; per_category?: number }) =>
    request<{
      examples: Example[];
      source: string;
      model?: string | null;
      ok?: boolean;
      error?: string | null;
      note?: string;
      openrouter_configured?: boolean;
      openrouter_default_model?: string;
    }>("/api/examples/generate", {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    }),
  generateLooks: (body: { topic: string; count?: number; model?: string }) =>
    request<{
      topic: string;
      looks: string[];
      source: string;
      model?: string | null;
      ok?: boolean;
      error?: string | null;
      note?: string;
    }>("/api/examples/looks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listRuns: () =>
    request<{ runs: { run_id: string; topic: string; stage: string; updated_at: string }[] }>(
      "/api/runs",
    ),
  preferredRun: () => request<RunPayload>("/api/runs/latest/preferred"),
  createRun: (body: {
    topic: string;
    look: string;
    minutes: number;
    reuse_assets_from?: string;
    skip_research?: boolean;
  }) =>
    request<RunPayload>("/api/runs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getRun: (runId: string) => request<RunPayload>(`/api/runs/${runId}`),
  research: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/research`, { method: "POST" }),
  generateScenes: (runId: string, body?: { test_mode?: boolean; force?: boolean }) =>
    request<RunPayload>(`/api/runs/${runId}/scenes/generate`, {
      method: "POST",
      body: JSON.stringify(body ?? { test_mode: false, force: true }),
    }),
  selectScene: (runId: string, option_id: string) =>
    request<RunPayload>(`/api/runs/${runId}/scenes/select`, {
      method: "POST",
      body: JSON.stringify({ option_id }),
    }),
  getPrompts: (runId: string) =>
    request<{
      prompts: { scene?: string; seedance?: string; thumbnail?: string };
      source?: string;
      edited?: boolean;
    }>(`/api/runs/${runId}/prompts`),
  updatePrompts: (
    runId: string,
    body: { scene?: string; seedance?: string; thumbnail?: string },
  ) =>
    request<RunPayload>(`/api/runs/${runId}/prompts`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  generateAudio: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/audio/generate`, { method: "POST" }),
  approveAudio: (runId: string, approved: boolean, music_gain_db?: number) =>
    request<RunPayload>(`/api/runs/${runId}/audio/approve`, {
      method: "POST",
      body: JSON.stringify({ approved, music_gain_db }),
    }),
  setMusicGain: (runId: string, music_gain_db: number) =>
    request<RunPayload>(`/api/runs/${runId}/audio/gain`, {
      method: "POST",
      body: JSON.stringify({ music_gain_db }),
    }),
  setClipGain: (runId: string, clip_gain_db: number) =>
    request<RunPayload>(`/api/runs/${runId}/audio/clip-gain`, {
      method: "POST",
      body: JSON.stringify({ clip_gain_db }),
    }),
  generateHiggsfield: (
    runId: string,
    body?: { force_scene?: boolean; force_loop?: boolean; finalize?: boolean },
  ) =>
    request<{ result: unknown; run: RunPayload }>(`/api/runs/${runId}/generate`, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    }),
  draft: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/draft`, { method: "POST" }),
  preview: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/preview`, { method: "POST" }),
  approvePreview: (runId: string, approved: boolean) =>
    request<RunPayload>(`/api/runs/${runId}/preview/approve`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    }),
  finalLoop: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/final-loop`, { method: "POST" }),
  approveFinalLoop: (runId: string, approved: boolean) =>
    request<RunPayload>(`/api/runs/${runId}/final-loop/approve`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    }),
  selectThumbnail: (runId: string, option_id: string) =>
    request<RunPayload>(`/api/runs/${runId}/thumbnails/select`, {
      method: "POST",
      body: JSON.stringify({ option_id }),
    }),
  allowSampleExport: (runId: string, approved: boolean) =>
    request<RunPayload>(`/api/runs/${runId}/export/allow-sample`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    }),
  full: (runId: string) =>
    request<{ job: { id: string; status: string; minutes: number }; run: RunPayload }>(
      `/api/runs/${runId}/full`,
      { method: "POST" },
    ),
  job: (jobId: string) =>
    request<{ id: string; status: string; error?: string; result?: unknown }>(
      `/api/jobs/${jobId}`,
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
    ),
};

export function mediaUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  if (path.startsWith("http")) return path;
  return `${API_BASE}${path}`;
}
