# Design decisions

## What this project builds

One REST API combines customer contracts, product usage, and support cases.
Four MCP tools let an AI assistant use it with the same user's permissions.
The source systems are local mocks; all records are fictional.

| Choice | Why | Example |
| --- | --- | --- |
| Python + FastAPI | Small, readable HTTP service | Four endpoints defined in `openapi.yaml` |
| Contract-first validation | Keep input rules in one place | Blank comments and unknown fields are rejected |
| SQLite | Persistent storage without a separate database server | Comment and retry records survive restart |
| Docker Compose | One command to start the project | `docker compose up` |
| Local HTTP mocks | Exercise real HTTP calls and failure handling | Usage failure still returns available contract details |
| Webhook receiver | Part B allows a sender or receiver | Verify the signature and ignore valid duplicate events |
| Stdio MCP | Connect an AI client without another public port | Claude starts `mcp/server.py` inside Docker |

## Rules

- Check both the operation permission and the user's allowed customer accounts.
- REST returns revenue only with `finance:read`. MCP always omits revenue and free text.
- Keep successful write results for 24 hours. The same key and input return the
  original result; changed input with that key returns 409.
- Escalate only open P1/P2 cases. Require a reason and the current ETag so an old
  version cannot overwrite a newer one.
- Ask the human before any MCP write. Use a client form or a terminal review.
  Terminal approval applies once to the exact user/client/agent/action and expires
  five minutes after creation. A model-supplied `confirmed=true` is not approval.

REST suits these resource reads and actions. GraphQL would help clients request
many different combinations of related data. gRPC would suit typed internal
service calls. The full versioning and deprecation rules are in `openapi.yaml`.

## Data and indexes

`src/schema.sql` defines 12 tables:

| Table | Purpose | Key/index |
| --- | --- | --- |
| `entitlements` | Customer contracts | Customer ID |
| `cases` | Mock case state and version | Customer/status/priority; opened time/ID |
| `comments` | Mock case comments | Case ID/time |
| `usage` | Monthly metrics | Customer ID/month |
| `idempotency` | Saved write results | User/client/method/path/key; expiry |
| `audit` | Write attempts and outcomes | Case ID/time |
| `events` | Stored escalation events | Event ID |
| `webhook_receipts` | Received event IDs and hashes | Event ID; receipt time |
| `rate_windows` | API request counts | User/client/minute |
| `tool_calls` | MCP attempts and outcomes | Correlation ID; agent/time |
| `agent_rate_windows` | MCP call counts | User/agent/minute |
| `tool_approvals` | Exact-action previews and decisions | Identity/action fingerprint; expiry |

Mock case changes, audit records, events and idempotency results share one SQLite
transaction. Either they all save or none do. Real SaaS systems cannot share that
transaction; their adapters would need upstream idempotency or reconciliation.

JSON fixtures seed cases and usage; CSV seeds contracts. Startup converts case
ages and renewal-day offsets into dates once. Reads use HTTP mocks backed by
these tables. Writes update the local mock store directly.

## Failure handling

HTTP reads have a 0.4-second attempt timeout and at most three attempts. Backoff
starts at 0.05 seconds, doubles, and adds jitter. Three failed operations open a
source's circuit for five seconds. Usage failure returns a degraded summary;
a required source failure returns 503. Writes are not automatically retried.

## MCP tool design

Names describe actions: `search_cases`, `get_customer_summary`,
`add_case_comment`, and `escalate_case`. Input rules reuse the REST contract,
including enums and IDs; unknown fields are rejected. Write headers become
named tool inputs, such as `idempotencyKey` and `ifMatch`.

Search defaults to 10 records and allows at most 20 per page. The model follows
`nextCursor` for more. Tool output contains selected IDs, dates, case state and
usage, not raw upstream payloads. Omitting names, subjects, comments and authors
also removes the stored-text injection path used in this assignment.

The trusted launch configuration selects the user token and agent ID. The model
cannot choose either. A shared hosted server would need per-session identity
from a real identity provider. The official MCP SDK is pinned in `requirements.txt`.

## What is left out

| Omitted | Reason and next step |
| --- | --- |
| Real OAuth/OIDC login | Local signed tokens demonstrate access checks; use an identity provider and key rotation for production. |
| Automatic webhook delivery | The required receiver is implemented; add a durable sender with destination checks and retries later. |
| XML feed | Optional; an XML adapter would disable external entities. |
| Queue or deployment stretch | Neither optional stretch selected; focus stayed on the working core. |
| Multiple production services | One local container keeps setup small; production needs separate services, managed secrets and suitable storage. |
| Free-text AI summaries | Current tools omit free text for privacy; adding it needs further privacy and injection evaluations. |

SQLite and in-process circuit state suit this local assessment. Multiple workers
would need shared circuit state and a database suited to that deployment.
