CREATE TABLE IF NOT EXISTS cases (
    id UUID PRIMARY KEY,
    state TEXT NOT NULL,
    appliance_type TEXT NOT NULL,
    issue_description TEXT NOT NULL,
    zip_code TEXT NOT NULL,
    color TEXT NULL,
    customer_id TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS case_events (
    id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_case_events_case_id_created_at
    ON case_events (case_id, created_at);

CREATE TABLE IF NOT EXISTS tool_calls (
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_payload JSONB NOT NULL,
    response_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (case_id, tool_name, idempotency_key)
);
