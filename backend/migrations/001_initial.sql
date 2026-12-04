CREATE TABLE users (id uuid PRIMARY KEY, display_name text NOT NULL);
CREATE TABLE profiles (
    owner uuid PRIMARY KEY REFERENCES users(id),
    items jsonb NOT NULL
);
CREATE TABLE postings (
    id uuid PRIMARY KEY, owner uuid NOT NULL REFERENCES users(id),
    body text NOT NULL CHECK (length(trim(body)) BETWEEN 1 AND 20000),
    method text NOT NULL DEFAULT 'paste', digest text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(owner, digest)
);
CREATE TABLE analyses (
    id uuid PRIMARY KEY, owner uuid NOT NULL REFERENCES users(id),
    posting_id uuid NOT NULL REFERENCES postings(id), body text NOT NULL,
    profile jsonb NOT NULL, as_of date NOT NULL, mode text NOT NULL,
    model text NOT NULL, fingerprint text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued','running','done','failed')),
    attempts integer NOT NULL DEFAULT 1, lease uuid, claimed_at timestamptz,
    result jsonb, error text, created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(owner, fingerprint)
);
CREATE INDEX analyses_queue ON analyses(status, created_at);
CREATE TABLE attempts (owner uuid NOT NULL REFERENCES users(id), at timestamptz NOT NULL DEFAULT now());
CREATE INDEX attempts_recent ON attempts(owner, at);
