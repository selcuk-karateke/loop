-- Own relative volume ranking derived from cached YouTube search rows.
-- Not real search volume. Computed only when a fresh youtube_research_cache exists.

CREATE TABLE IF NOT EXISTS youtube_volume_rank (
  keyword TEXT PRIMARY KEY,
  score_raw DOUBLE PRECISION NOT NULL DEFAULT 0,
  score_0_100 SMALLINT NOT NULL DEFAULT 0,
  views_sum BIGINT NOT NULL DEFAULT 0,
  result_count INTEGER NOT NULL DEFAULT 0,
  avg_age_days DOUBLE PRECISION NOT NULL DEFAULT 0,
  source_topic TEXT NOT NULL DEFAULT '',
  source_query TEXT NOT NULL DEFAULT '',
  cache_fetched_at TIMESTAMPTZ,
  computed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS youtube_volume_rank_expires_at_idx
  ON youtube_volume_rank (expires_at);

INSERT INTO schema_migrations (version)
VALUES ('004_youtube_volume_rank')
ON CONFLICT (version) DO NOTHING;
