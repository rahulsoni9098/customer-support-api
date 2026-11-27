PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- Local mock data. Case updates and the records we own share one transaction.
CREATE TABLE IF NOT EXISTS entitlements (
    account_id TEXT PRIMARY KEY, name TEXT NOT NULL, support_tier TEXT NOT NULL,
    contract_end TEXT NOT NULL, arr_usd INTEGER NOT NULL CHECK(arr_usd >= 0)
);
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES entitlements(account_id),
    priority TEXT NOT NULL CHECK(priority IN ('P1','P2','P3','P4')),
    status TEXT NOT NULL CHECK(status IN ('open','escalated','closed')),
    opened_at TEXT NOT NULL, subject TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS cases_account_status ON cases(account_id, status, priority);
CREATE INDEX IF NOT EXISTS cases_order ON cases(opened_at, id);
CREATE TABLE IF NOT EXISTS comments (
    id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
    author TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS comments_case ON comments(case_id, created_at);
CREATE TABLE IF NOT EXISTS usage (
    account_id TEXT NOT NULL, month TEXT NOT NULL,
    protected_tb REAL NOT NULL, api_calls INTEGER NOT NULL, active_users INTEGER NOT NULL,
    PRIMARY KEY(account_id, month)
);
CREATE TABLE IF NOT EXISTS idempotency (
    subject TEXT NOT NULL, client TEXT NOT NULL, method TEXT NOT NULL,
    path TEXT NOT NULL, key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    status INTEGER NOT NULL, body TEXT NOT NULL, etag TEXT, expires REAL NOT NULL,
    PRIMARY KEY(subject, client, method, path, key)
);
CREATE INDEX IF NOT EXISTS idempotency_expiry ON idempotency(expires);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, subject TEXT, client TEXT, action TEXT NOT NULL,
    case_id TEXT, at TEXT NOT NULL, correlation_id TEXT NOT NULL,
    outcome TEXT NOT NULL, reason TEXT
);
CREATE INDEX IF NOT EXISTS audit_case_time ON audit(case_id, at);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, case_id TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_receipts (
    id TEXT PRIMARY KEY, body_hash TEXT NOT NULL, received_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS receipts_age ON webhook_receipts(received_at);
CREATE TABLE IF NOT EXISTS rate_windows (
    subject TEXT NOT NULL, client TEXT NOT NULL, window INTEGER NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY(subject, client, window)
);

-- MCP records contain metadata only, never tokens or submitted comment text.
CREATE TABLE IF NOT EXISTS tool_calls (
    correlation_id TEXT PRIMARY KEY, agent TEXT NOT NULL, subject TEXT,
    client TEXT, tool TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    outcome TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tool_calls_agent_time ON tool_calls(agent, started_at);
CREATE TABLE IF NOT EXISTS agent_rate_windows (
    subject TEXT NOT NULL, agent TEXT NOT NULL, window INTEGER NOT NULL,
    count INTEGER NOT NULL, PRIMARY KEY(subject, agent, window)
);

-- Short-lived exact-action previews for human approval in a local terminal.
CREATE TABLE IF NOT EXISTS tool_approvals (
    id TEXT PRIMARY KEY, subject TEXT NOT NULL, client TEXT NOT NULL,
    agent TEXT NOT NULL, tool TEXT NOT NULL, fingerprint TEXT NOT NULL,
    arguments TEXT NOT NULL, correlation_id TEXT NOT NULL, expires REAL NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','approved','declined','consumed'))
);
CREATE INDEX IF NOT EXISTS tool_approvals_lookup
    ON tool_approvals(subject, client, agent, fingerprint, state);
CREATE INDEX IF NOT EXISTS tool_approvals_expiry ON tool_approvals(expires);
