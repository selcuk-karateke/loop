-- Relative Google Trends interest (0–100) per keyword and date.
-- Not absolute search volume. TTL enforced in application code (default 7 days).

CREATE TABLE IF NOT EXISTS google_trends_proxy (
  keyword TEXT NOT NULL,
  point_date DATE NOT NULL,
  interest SMALLINT NOT NULL,
  gprop TEXT NOT NULL DEFAULT 'youtube',
  geo TEXT NOT NULL DEFAULT '',
  timeframe TEXT NOT NULL DEFAULT 'today 3-m',
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (keyword, point_date, gprop, geo, timeframe)
);

CREATE INDEX IF NOT EXISTS google_trends_proxy_expires_at_idx
  ON google_trends_proxy (expires_at);

INSERT INTO schema_migrations (version)
VALUES ('003_google_trends_proxy')
ON CONFLICT (version) DO NOTHING;
