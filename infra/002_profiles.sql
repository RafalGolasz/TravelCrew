CREATE TABLE IF NOT EXISTS traveler_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_digest CHAR(64) NOT NULL UNIQUE,
    display_name VARCHAR(80) NOT NULL DEFAULT 'Podróżnik',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE trips ADD COLUMN IF NOT EXISTS profile_id UUID REFERENCES traveler_profiles(id);
CREATE INDEX IF NOT EXISTS idx_trips_profile ON trips (profile_id, created_at DESC);

CREATE TABLE IF NOT EXISTS saved_searches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_id UUID NOT NULL REFERENCES traveler_profiles(id) ON DELETE CASCADE,
    search_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    snapshot JSONB NOT NULL,
    UNIQUE (profile_id, search_id)
);
CREATE INDEX IF NOT EXISTS idx_searches_profile ON saved_searches (profile_id, created_at DESC);

