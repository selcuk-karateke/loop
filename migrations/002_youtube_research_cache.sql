-- Cached YouTube Data API research rows (title/channel/views/date) — quota saver.
-- TTL enforced in application code (default 7 days).

CREATE TABLE IF NOT EXISTS youtube_research_cache (
  topic_key TEXT PRIMARY KEY,
  topic TEXT NOT NULL DEFAULT '',
  query TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'youtube_data_api_v3',
  items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  notes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS youtube_research_cache_expires_at_idx
  ON youtube_research_cache (expires_at);

INSERT INTO schema_migrations (version)
VALUES ('002_youtube_research_cache')
ON CONFLICT (version) DO NOTHING;
