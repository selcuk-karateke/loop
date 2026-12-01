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

export type SceneOption = {
  id: string;
  label: string;
  prompt: string;
  url: string;
  sample?: boolean;
};

export type AudioOption = {
  id: string;
  role: string;
  label: string;
  kind: string;
  url: string | null;
  note?: string;
  sample?: boolean;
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
    scene_selected?: string | null;
    audio_approved?: boolean | null;
    preview_approved?: boolean | null;
    full_job_id?: string | null;
  };
  research: {
    ok?: boolean;
    query?: string;
    items?: { title: string; views: number | null }[];
    notes?: string[];
  };
  qc: Record<string, unknown>;
  generators?: { artifact: string; generator: string }[];
  urls: {
    preview: string | null;
    draft: string | null;
    music: string | null;
    thumbnail: string | null;
    full: string | null;
  };
  notes: string[];
};

export const api = {
  health: () => request<{ ok: boolean; examples: Example[]; full_minutes_default: number }>("/api/health"),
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
  generateScenes: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/scenes/generate`, { method: "POST" }),
  selectScene: (runId: string, option_id: string) =>
    request<RunPayload>(`/api/runs/${runId}/scenes/select`, {
      method: "POST",
      body: JSON.stringify({ option_id }),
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
  draft: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/draft`, { method: "POST" }),
  preview: (runId: string) =>
    request<RunPayload>(`/api/runs/${runId}/preview`, { method: "POST" }),
  approvePreview: (runId: string, approved: boolean) =>
    request<RunPayload>(`/api/runs/${runId}/preview/approve`, {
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
  output: (runId: string) =>
    request<{
      title: string;
      description: string;
      files: { name: string; size: number; url: string }[];
      published: boolean;
      note: string;
    }>(`/api/runs/${runId}/output`),
};

export function mediaUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  if (path.startsWith("http")) return path;
  return `${API_BASE}${path}`;
}
