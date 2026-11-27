# Security measures

The full Docker test run passed 65 tests on 2026-11-27. This checks the covered
scenarios; it is not a production security certification.

## API protections

| Protection | Behavior |
| --- | --- |
| Identity | Verify the local token's signature, issuer, audience, expiry, not-before and access-token type |
| Permissions | Check operation scopes and allowed customer accounts, including retries |
| Revenue | REST omits ARR without `finance:read`; MCP always omits it |
| Input | Validate against OpenAPI, reject unknown/repeated fields, limit HTTP bodies to 16 KiB |
| SQL | Use parameterized values |
| Duplicate writes | Save successful results for 24 hours and prevent duplicate execution |
| Stale updates | Require the current case ETag for escalation |
| Atomic writes | Save local changes, audit, events and retry records together |
| Rate limits | 100 API requests per user/client/minute; 30 MCP calls per user/agent/minute |
| Logs | Record status, timing and correlation ID, not tokens, revenue or comment text |
| Local access | Publish API and webhook ports only on 127.0.0.1; keep mocks private |
| Container | Run as a non-root user |

## Credentials and submission

Startup generates random signing secrets in `/app/data/demo-secrets.json`, with
owner-only file permissions. The Docker volume retains them. Demo access tokens
expire after one hour; regenerate them and reconnect the MCP client when needed.
Only HS256 is accepted for these local tokens.

Generated token environments, `data/`, `.env` files, database copies and private
keys are excluded from Git and Docker builds. The submitted Postman template has
empty token values. Fixtures and test signing values are fictional test data.
Do not manually include generated files in a ZIP; ZIP tools do not apply Git
ignore rules. No real company credentials or provider API keys are required.

## MCP approval and privacy

The MCP process forwards the user's existing token unchanged. REST checks access
again. Tool inputs cannot change the identity, agent ID, URL or auth headers.

Writes show the exact action in a confirmation form. Rejection or a 60-second
form timeout blocks the write. If the client lacks form support, a pending local
approval is created instead. The human runs `mcp/approve.py`, reviews the action
and types `APPROVE`; the AI then retries the same arguments.

Terminal approvals are bound to user, client, agent, tool, full input and ETag.
They expire five minutes after creation and can be consumed once. A consumed
approval does not mean the API write succeeded. Keep the original idempotency key
when checking or retrying an uncertain result. No MCP tool can approve an action.

The helper rejects piped input, and tool instructions forbid the AI from running
approval commands. This assumes a trusted human and client: it cannot stop an
agent or person already granted arbitrary shell/PTY or database access. A client
that auto-accepts forms is also outside this trust boundary.

Outputs allow selected IDs, enums, dates, versions and usage metrics. Names,
subjects, comment bodies, authors and ARR are omitted. Tool input is capped at
8 KiB, JSON output at 16 KiB, and API responses at 128 KiB. There is no silent
output truncation. HTTP redirects and environment proxies are disabled.

These controls block the stored-comment injection example. They do not claim to
solve every prompt injection. Model instructions also require honest error
reporting and pagination; actual behavior is evaluated in `TESTEVALS.md`.

## Audit and stored data

Successful API writes save their audit record in the same transaction. Failure
to save that record rolls back the change. Request outcomes are audited too;
request-audit failures produce a safe log entry.

`tool_calls` records each MCP attempt and outcome without argument text. Audit
start failure prevents execution; a crash can leave a `started` record. An audit
finish failure cannot undo a completed API write, so use the tracking ID and
idempotency record to investigate.

Approval previews contain the comment/reason text for human review. Consumed
previews are cleared; expired previews are deleted on the next prepare/consume
operation. Restrict database access. SQLite data and audits are not encrypted or
tamper-proof. Escalation reasons stay in the database, not normal logs.

## Webhooks and production limits

The receiver verifies HMAC over the timestamp and raw bytes before parsing.
It allows five minutes of clock difference, remembers event IDs for seven days,
and rejects the same ID with different content. It records receipt without
changing case state. No automatic sender is included.

This is a trusted local demo, without hosted OAuth login or a public MCP endpoint.
Production needs HTTPS, a real identity provider, key rotation, restricted storage,
audit retention and separate service trust boundaries.
