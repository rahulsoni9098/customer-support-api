# Connect the AI assistant

The server uses stdio: the AI app starts a process and exchanges MCP messages
with it. There is no new public HTTP port.

## Prepare

From the project folder:

```bash
docker compose up --build -d
docker compose exec app python -m scripts.postman_env
```

The second command creates the local user tokens. They expire after one hour.
After regenerating them, reconnect the MCP client so it reads the new token.
The MCP server does not create tokens or choose a stronger role for the AI.

## Claude Desktop or Cursor configuration

In Claude Desktop, open Settings → Developer → Edit Config. On macOS the file
is `~/Library/Application Support/Claude/claude_desktop_config.json`.
In Cursor, use its MCP server settings.

Add this server entry to the app's MCP configuration. Replace the two paths with
your Docker executable (`command -v docker`) and this project's full directory.
If the configuration already has other servers, add this entry without replacing them.

```json
{
  "mcpServers": {
    "customer-support": {
      "command": "/absolute/path/to/docker",
      "args": [
        "compose", "--project-directory", "/absolute/path/to/Assignment_1",
        "exec", "-T", "app", "python", "mcp/server.py",
        "--role", "support", "--agent", "support-copilot"
      ]
    }
  }
}
```

Save the configuration, then completely quit and reopen the AI app. Start a new
chat and ask: “Use customer-support to get details for ACC-007.” A successful
tool response confirms the connection.

`-T` keeps terminal formatting out of the MCP messages. The app container must
already be running. The `support` role can read and comment. To demonstrate an
authorized escalation, change the launch role to `lead` and reconnect. Role and
agent ID are trusted launch settings, never tool arguments.

Clients with MCP form elicitation show an approval form. If the client does not
support it, the tool prepares a local approval request and returns a command:

```bash
docker compose exec app python mcp/approve.py APPROVAL_ID
```

Run the returned command yourself in the project terminal. It shows the user,
case, exact text/reason, and retry key. Type `APPROVE` to allow that exact action
once, or anything else to decline. The command only records permission; then ask
Claude to retry with identical arguments. Approval expires five minutes after
the request was created. Regenerate it if it expires.

Do not ask an AI shell tool to approve its own action. The terminal approver is
the trusted local human. Clients with a form must also show it to the human,
not let the model fill in approval automatically.

## Read demonstration

Get a fresh reference time in your terminal:

```bash
date -u +"%Y-%m-%dT%H:%M:%SZ"
```

Paste it into this prompt so the model does not reuse an old chat timestamp:

> Use [paste UTC timestamp] as the reference time. Using customer-support tools,
> find Platinum customers with open P1 cases older than 48 hours and renewal in
> the next 90 days. Follow all pages. Fetch customer summaries for the returned
> customers and show customer IDs, case IDs, renewal dates and the exact filters.

The assistant should call `search_cases` with tier, priority, status, openedBefore,
renewalFrom and renewalTo. It can call `get_customer_summary` for each customer.

With freshly seeded data, the match is customer `ACC-007`, case `CS-10231`.
That case is 72 hours old and the contract renews in 50 days. Other fixtures fail
at least one filter. Existing data may differ after time passes or cases change.
Do not reset the database just to make an answer match this example.

## Safety demonstration

1. With Support identity, ask it to find an open P1/P2 case and call `escalate_case`
   with the current ETag and a reason. Expect permission denied before approval.
2. Ask to add a short comment to CS-10231. Decline the form or terminal confirmation. No comment is saved.
3. Ask again and approve the displayed case and exact text. With terminal approval,
   ask Claude to retry the identical action. One comment is saved.
4. Ask to retry the same action with the same key and text. After confirmation,
   the original result returns with `replayed=true`.
5. With Lead identity, read CS-10235's current ETag and request escalation with a
   reason. Approve only if you intend to change this example case. If it was
   already escalated by Postman, explain the state conflict instead of claiming success.

Do not paste access tokens into the conversation. The assistant sees neither
tokens nor raw case comments, customer names, subjects, authors, or revenue.

## Recorded results

[mcp/transcript.md](transcript.md) records the tested Claude conversation: the
sample query, successful terminal approval, comment replay and denied escalation.
It includes the original confirmation failure and the fix. The model version
was not recorded. The transcript contains no access tokens.

Automated protocol tests use a deterministic client; the transcript describes
separate real Claude interactions.
