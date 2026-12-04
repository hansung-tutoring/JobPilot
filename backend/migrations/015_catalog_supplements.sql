CREATE TABLE catalog_supplements (
    owner uuid NOT NULL REFERENCES users(id),
    catalog_id uuid NOT NULL REFERENCES catalog_postings(id),
    draft jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, catalog_id)
);
