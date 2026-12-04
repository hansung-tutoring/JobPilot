CREATE TABLE catalog_postings (
    id uuid PRIMARY KEY,
    platform text NOT NULL,
    board text NOT NULL,
    external_id text NOT NULL,
    title text NOT NULL,
    company text NOT NULL,
    occupation text,
    location text,
    deadline text,
    source_url text NOT NULL,
    external_url text,
    body text NOT NULL,
    attachments jsonb NOT NULL DEFAULT '[]',
    synced_at timestamptz NOT NULL DEFAULT now(),
    active boolean NOT NULL DEFAULT true,
    UNIQUE (platform, board, external_id)
);
CREATE INDEX catalog_active_idx ON catalog_postings (platform, synced_at DESC, id) WHERE active;
ALTER TABLE analyses ADD COLUMN catalog_id uuid REFERENCES catalog_postings(id);
CREATE INDEX analyses_catalog_idx ON analyses (owner, catalog_id, created_at DESC);
