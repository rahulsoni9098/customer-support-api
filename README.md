# Customer Entitlement and Support Case API

This project lets Support, Finance, and Customer Success read customer contracts,
check product usage, find support cases, add comments, and escalate cases.
An AI assistant can use the same API through four MCP tools.

Built with Python, FastAPI, SQLite, and Docker Compose. All sample data is fictional.
No external business systems, paid deployment, or LLM API key is needed to run the
API and automated tests. The live AI demo uses a separately signed-in AI client.

## Start and test

You need Docker with Compose. Open Docker Desktop, open a terminal in this folder,
and run:

```bash
docker compose up --build -d
docker compose exec app openapi-spec-validator openapi.yaml
docker compose exec app python -m pytest -q
```

The first build downloads packages. No local Python installation is needed.
If the app is still starting, check `docker compose logs app` before continuing.

- API documentation: http://localhost:8000/docs
- Webhook receiver: http://localhost:8001/events/case-escalated
- Mock services: internal port 8002, not published to the host.

Use the generated Postman environment below for authenticated API calls.

The validator should report `openapi.yaml: OK`. The recorded test run on
2026-11-27 passed **65 tests in 3.11 seconds**, with two library deprecation
warnings. Tests use temporary databases and do not change the demo data.

## Try the API in Postman

Generate a local environment and copy it to your computer:

```bash
docker compose exec app python -m scripts.postman_env
docker compose cp app:/app/data/postman-local.environment.json ./postman/local.environment.json
```

1. Import `postman/collection.json` and `postman/local.environment.json`.
2. Select **Customer Support - local demo** as the environment.
3. Run the whole collection with one iteration, keeping its saved request order.

The recorded run passed **35 checks**. These include customer summaries, revenue
visibility, pagination, validation errors, comment retries, and escalation access.
Support cannot see revenue or escalate; Finance can see revenue; Lead can escalate.

Tokens expire after one hour. Run the two commands again and re-import the
updated environment when needed. Never commit or share this generated file.
`postman/environment.json` is the safe template with empty token values.

The escalation request changes CS-10235. Its saved result allows identical retries
for 24 hours. If the case was changed another way or that result expired, the
request may correctly return a conflict rather than pass its original assertions.

## Try the AI tools

Follow [mcp/DEMO.md](mcp/DEMO.md) to connect Claude Desktop or another stdio MCP
client. It launches the MCP process inside the running container.

```text
Question in the AI chat → MCP tool → REST API → mock systems / SQLite
```

The four tools are `search_cases`, `get_customer_summary`, `add_case_comment`,
and `escalate_case`. Writes require approval. If the client cannot show a form,
you review and approve the action in your terminal, then ask the AI to retry.

[The recorded Claude demo](mcp/transcript.md) shows the assignment's sample query,
a successful comment, an idempotent replay, and a denied Support escalation.
It also explains the confirmation failure and its fix.

## What to review

| Assignment area | Files | What to check |
| --- | --- | --- |
| Part A: API design | [openapi.yaml](openapi.yaml) | Four endpoints, webhook, input/output rules, auth, errors, versioning |
| Part B: implementation | `src/`, `tests/`, `postman/` | Working API, SQLite, failure handling, unit/contract tests and API checks |
| Part C: AI tools | `mcp/`, [TESTEVALS.md](TESTEVALS.md) | MCP tools, confirmation, privacy, evaluations and live demo |
| Design choices | [DECISIONS.md](DECISIONS.md) | What was chosen, why, and what was left out |
| Security | [SECURITY.md](SECURITY.md) | Token handling, permissions, logging and local-demo limits |
| AI assistance | [AI_USAGE.md](AI_USAGE.md) | How AI helped, mistakes found, and how the work was checked |

The webhook receiver is implemented and tested. Escalation stores an event but
does not automatically send it; Part B allows a sender or receiver. Authentication
uses locally signed demo tokens, not a hosted OAuth login service.

## Data and stopping

On first startup, `fixtures/` seeds SQLite. Case ages and renewal dates are based
on that startup date and stay fixed afterward. Fresh data gives ACC-007 / CS-10231
as the sample-question match; results can change as time passes or records change.

The database and generated secrets stay in Docker's `app-data` volume. Stop with:

```bash
docker compose down
```

This keeps your data. Do not add `--volumes` unless you intend to delete it.
Rebuild with `docker compose up --build -d` after changing code.

## Files to keep out of the submission

`data/`, generated token environments, `.env` files, database copies, and private
key files are excluded by `.gitignore` and `.dockerignore`. Keep the blank Postman
template. A manually created ZIP does not apply Git ignore rules automatically;
exclude these local files if submitting a ZIP.
