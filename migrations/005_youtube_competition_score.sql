-- Competition score (0–100) derived from cached YouTube search rows.
-- Stored beside volume ranking. Not a live YouTube metric; no extra API calls.

ALTER TABLE youtube_volume_rank
  ADD COLUMN IF NOT EXISTS competition_0_100 SMALLINT,
  ADD COLUMN IF NOT EXISTS competition_label TEXT,
  ADD COLUMN IF NOT EXISTS competition_gini DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS competition_channel_count INTEGER,
  ADD COLUMN IF NOT EXISTS competition_video_count INTEGER,
  ADD COLUMN IF NOT EXISTS competition_large_share DOUBLE PRECISION;

INSERT INTO schema_migrations (version)
VALUES ('005_youtube_competition_score')
ON CONFLICT (version) DO NOTHING;
