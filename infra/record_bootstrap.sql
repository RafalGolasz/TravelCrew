-- Runs last on a freshly initialized Docker volume, after the scripts mounted in compose.
CREATE TABLE IF NOT EXISTS travelcrew_migrations (
    name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO travelcrew_migrations(name) VALUES
    ('init.sql'), ('001_trip_plan_versions.sql'), ('002_profiles.sql'),
    ('003_trip_variant_choices.sql'), ('004_accounts.sql')
ON CONFLICT (name) DO NOTHING;
