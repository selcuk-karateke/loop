-- Publish status / refs beside upload package (YouTube pilot + future adapters).

ALTER TABLE upload_packages
  ADD COLUMN IF NOT EXISTS publish_status TEXT NOT NULL DEFAULT 'draft',
  ADD COLUMN IF NOT EXISTS publish_target TEXT,
  ADD COLUMN IF NOT EXISTS publish_package_id TEXT,
  ADD COLUMN IF NOT EXISTS publish_error_json JSONB,
  ADD COLUMN IF NOT EXISTS idempotency_key TEXT;

INSERT INTO schema_migrations (version)
VALUES ('006_publish_status')
ON CONFLICT (version) DO NOTHING;
