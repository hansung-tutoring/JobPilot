ALTER TABLE profiles ADD COLUMN saved_at timestamptz;
ALTER TABLE analyses ADD COLUMN profile_saved_at timestamptz;
