ALTER TABLE catalog_postings ADD COLUMN closing_at timestamptz;
ALTER TABLE catalog_postings ADD COLUMN source_coverage jsonb;
ALTER TABLE catalog_postings ADD COLUMN material_changed_at timestamptz;

CREATE TABLE korean_sync_runs (
    id uuid PRIMARY KEY,
    platform text NOT NULL CHECK (platform IN ('사람인', '잡코리아')),
    keyword text NOT NULL,
    detail_limit integer NOT NULL CHECK (detail_limit BETWEEN 1 AND 10),
    status text NOT NULL CHECK (status IN ('queued','running','complete','partial','failed')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    stats jsonb NOT NULL,
    errors jsonb NOT NULL DEFAULT '[]',
    current_id text
);
CREATE UNIQUE INDEX korean_sync_one_active ON korean_sync_runs(platform) WHERE status IN ('queued','running');
CREATE INDEX korean_sync_latest ON korean_sync_runs(platform,requested_at DESC);
