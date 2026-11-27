# AI usage

I used OpenAI's coding assistant to understand the assignment, draft the OpenAPI
contract, build the Python API and MCP tools, write tests, and review the docs.
I used Claude Desktop to exercise the MCP tools in a real conversation.

## What needed correction

- The early documentation was too long. I asked for shorter explanations and examples.
- Schema references initially used the wrong base. The validation helper was
  corrected to resolve references against `openapi.yaml`.
- The startup code needed adjustment for the installed Uvicorn signal handling.
- Date sorting initially compared strings. It now compares parsed UTC timestamps.
- Missing MCP confirmation support was incorrectly reported as a human decline.
  After seeing this in Claude, we separated the errors and added a terminal
  approval step. The human still reviews and approves the exact action.
- Claude used an older timestamp for a relative-date search. I reran the question
  with the explicit reference `2026-11-27T07:55:36Z` and checked the filters.

## How I checked the work

I ran the application in Docker and checked:

- OpenAPI validation: `openapi.yaml: OK`.
- Python test suite: **65 passed, 2 warnings in 3.11 seconds** on 2026-11-27.
- Postman collection: **35 passed, 0 failed** on 2026-11-26.
- Claude demo: customer search, approval, comment creation, duplicate prevention,
  and a Support escalation denied before approval. See [mcp/transcript.md](mcp/transcript.md).

The two test warnings are library deprecation notices, not failures.
The coding assistant also ran syntax, JSON, SQLite schema, and eight approval
storage checks locally. It could not access Docker from its editing session;
the full Docker test results above came from my terminal.

The demo notes summarize the actual responses I supplied. Automated tests are
not presented as real LLM conversations, and the Claude model version was not
recorded. Generated tokens and signing secrets are excluded from the submission.
