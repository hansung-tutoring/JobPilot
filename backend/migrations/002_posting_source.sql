ALTER TABLE postings ADD COLUMN source_url text;
ALTER TABLE postings ADD CONSTRAINT postings_method_source CHECK (
    (method = 'paste' AND source_url IS NULL) OR
    (method IN ('url', 'url_edited') AND source_url IS NOT NULL)
);
