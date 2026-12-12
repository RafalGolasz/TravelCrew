ALTER TABLE traveler_profiles ALTER COLUMN token_digest DROP NOT NULL;
ALTER TABLE traveler_profiles ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_traveler_profiles_user ON traveler_profiles (user_id);

CREATE TABLE IF NOT EXISTS account_sessions (
    digest CHAR(64) PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_account_sessions_expiration ON account_sessions (expires_at);

CREATE TABLE IF NOT EXISTS auth_attempts (
    bucket CHAR(64) PRIMARY KEY,
    attempts INTEGER NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_attempts_expiration ON auth_attempts (expires_at);

