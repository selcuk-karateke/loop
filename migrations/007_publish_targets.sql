-- Per-platform publish status (YouTube + Instagram + Spotify + Shopify).
-- Extends the single-row upload_packages model without breaking it.

CREATE TABLE IF NOT EXISTS publish_targets (
  run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
  target TEXT NOT NULL,
  approved BOOLEAN NOT NULL DEFAULT FALSE,
  publish_status TEXT NOT NULL DEFAULT 'draft',
  package_id TEXT,
  external_id TEXT,
  external_url TEXT,
  error_json JSONB,
  idempotency_key TEXT,
  approved_at TIMESTAMPTZ,
  published_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (run_id, target)
);

CREATE INDEX IF NOT EXISTS publish_targets_status_idx
  ON publish_targets (publish_status);

INSERT INTO schema_migrations (version)
VALUES ('007_publish_targets')
ON CONFLICT (version) DO NOTHING;
