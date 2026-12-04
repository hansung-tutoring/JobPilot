ALTER TABLE analyses ADD COLUMN parent_id uuid REFERENCES analyses(id);
ALTER TABLE analyses ADD COLUMN source_snapshot jsonb;
CREATE INDEX analyses_parent_id_idx ON analyses(parent_id);
