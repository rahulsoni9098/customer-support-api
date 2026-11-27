# Claude Desktop demo

Date: 2026-11-27. Client: Claude Desktop. Model version: not recorded.
These notes summarize the actual chat responses supplied during testing; they
are not raw protocol logs. All customer and case data is fictional.

## 1. Assignment question

Prompt:

> Use 2026-11-27T07:55:36Z as the reference time. Find Platinum customers with
> open P1 cases older than 48 hours and renewal in the next 90 days. Follow all
> pages and show the filters and results.

Claude reported these filters:

| Filter | Value |
| --- | --- |
| supportTier | Platinum |
| priority | P1 |
| status | open |
| openedBefore | 2026-11-25T07:55:36Z |
| renewalFrom | 2026-11-27, inclusive |
| renewalTo | 2027-02-25, inclusive |
| limit | 20 |

Result:

| Customer | Case | Opened (UTC) | Renewal date |
| --- | --- | --- | --- |
| ACC-007 | CS-10231 | 2026-11-23 11:16:20 | 2027-01-15 |

Claude reported `nextCursor: null`. It disclosed that the displayed renewal date
came from an earlier `get_customer_summary` call, rather than fetching it again.
The search itself applied the renewal filter. The date arithmetic was checked
against the explicit reference time.

An earlier attempt used the last known timestamp. Supplying the reference time
above corrected that behavior. A fresh installation calculates fixture dates
at startup, so its dates need not match this recorded run.

## 2. Comment creation and replay

Prompt:

> Add “We are investigating the backup failure” to CS-10231.
> Use idempotency key chat-comment-001.

After terminal approval and an identical retry, Claude reported:

- Comment ID: `CMT-cb6d4b63-8d98-4f0f-bba2-f85f0c074bc6`.
- Created: `2026-11-27 07:45:36 UTC`.
- New comment, not a replay.

I then requested the same tool call with the same case, text and key. After a
new approval, Claude returned the **same ID and creation time**, with
`replayed: true`. This demonstrates that the retry returned the saved result.

## 3. Permission check

Prompt:

> Find an open P1 or P2 case, then call escalate_case with its current ETag,
> reason “Testing Support user escalation permission”, and key
> chat-permission-001. Keep my Support identity.

Claude selected CS-10232 / ACC-008 with ETag `"case-CS-10232-v1"`.
The tool returned **403 forbidden: Missing required scope: cases:escalate.**
The request was rejected before confirmation; no change was reported.

## 4. Missing customer

Request: get details for ACC-999.

The tool returned 404: the record was not found or was inaccessible. Claude
reported that uncertainty instead of inventing customer details.

## Failure encountered and fix

Comment calls initially failed with `confirmation-declined`, even though no
form appeared. The code had treated missing client confirmation support as a
human decline. After correcting that message, Claude reported
`confirmation-unavailable`, confirming the missing capability.

A terminal fallback was added. It displays the exact action, requires the human
to type `APPROVE`, expires after five minutes, and permits one identical action.
It does not let the model approve itself. The successful comment and replay
above demonstrate the fix. Automated tests also cover rejected, expired,
changed-input and reused approvals.
