ALTER TABLE catalog_postings ADD COLUMN employment text;
ALTER TABLE catalog_postings ADD COLUMN recruit_open boolean;

CREATE TABLE alio_sync_runs (
    id uuid PRIMARY KEY,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status text NOT NULL CHECK(status IN ('running','complete','partial','failed')),
    trigger text NOT NULL CHECK(trigger IN ('manual','scheduled')),
    pages integer NOT NULL DEFAULT 0,
    saved integer NOT NULL DEFAULT 0,
    succeeded integer NOT NULL DEFAULT 0,
    failed integer NOT NULL DEFAULT 0,
    errors jsonb NOT NULL DEFAULT '[]'
);
CREATE INDEX alio_sync_runs_latest ON alio_sync_runs (started_at DESC);
