CREATE TABLE IF NOT EXISTS trip_plan_versions (
    trip_id UUID NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    plan JSONB NOT NULL,
    offers JSONB NOT NULL,
    PRIMARY KEY (trip_id, version)
);

