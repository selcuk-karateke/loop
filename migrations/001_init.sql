-- Loop content pipeline — metadata only (paths, not blobs)
-- Applied on first Postgres boot via docker-entrypoint-initdb.d,
-- or by pipeline.db.ensure_schema() on API startup.

CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  topic TEXT NOT NULL DEFAULT '',
  theme_id TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'scaffold',
  duration_minutes INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  run_dir TEXT NOT NULL DEFAULT '',
  full_path TEXT,
  preview_path TEXT,
  niche_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  decisions_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  notes_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  research_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  qc_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS runs_updated_at_idx ON runs (updated_at DESC);
CREATE INDEX IF NOT EXISTS runs_stage_idx ON runs (stage);
CREATE INDEX IF NOT EXISTS runs_theme_id_idx ON runs (theme_id);

CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES runs(run_id) ON DELETE SET NULL,
  kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  error TEXT,
  result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs (status);
CREATE INDEX IF NOT EXISTS jobs_run_id_idx ON jobs (run_id);
CREATE INDEX IF NOT EXISTS jobs_updated_at_idx ON jobs (updated_at DESC);

CREATE TABLE IF NOT EXISTS prompts (
  run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('scene', 'seedance', 'thumbnail', 'other')),
  body TEXT NOT NULL DEFAULT '',
  hard_rules_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  path TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (run_id, kind)
);

CREATE TABLE IF NOT EXISTS qc_results (
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  ok_for_1080p BOOLEAN,
  payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  path TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS qc_results_run_id_idx ON qc_results (run_id, created_at DESC);

CREATE TABLE IF NOT EXISTS upload_packages (
  run_id TEXT PRIMARY KEY REFERENCES runs(run_id) ON DELETE CASCADE,
  title TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  midroll_seconds INTEGER,
  privacy_status TEXT NOT NULL DEFAULT 'private',
  video_rel TEXT,
  thumbnail_rel TEXT,
  warnings_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  youtube_video_id TEXT,
  youtube_url TEXT,
  privacy_applied TEXT,
  uploaded_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS assets (
  id BIGSERIAL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  rel_path TEXT NOT NULL,
  abs_path TEXT,
  sha256 TEXT,
  bytes BIGINT,
  provenance_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (run_id, kind, rel_path)
);

CREATE INDEX IF NOT EXISTS assets_run_id_idx ON assets (run_id);

INSERT INTO schema_migrations (version)
VALUES ('001_init')
ON CONFLICT (version) DO NOTHING;
