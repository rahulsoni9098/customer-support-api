"""Short-lived human approval, bound to one user, agent and exact action."""
import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


class Approvals:
    def __init__(self, store):
        self.store = store

    def now(self):
        return self.store.settings.clock().timestamp()

    def binding(self, principal, agent, tool, arguments):
        fingerprint = hashlib.sha256(canonical([tool, arguments]).encode()).hexdigest()
        return principal.subject, principal.client, agent, fingerprint

    def prepare(self, principal, agent, tool, arguments, correlation):
        now = self.now()
        binding = self.binding(principal, agent, tool, arguments)
        with self.store.connection(write=True) as db:
            # Purge expired previews, including the comment/reason text they contain.
            db.execute('DELETE FROM tool_approvals WHERE expires <= ?', (now,))
            row = db.execute('SELECT id FROM tool_approvals WHERE subject=? AND client=? AND agent=? '
                             'AND fingerprint=? AND state IN (\'pending\',\'approved\') AND expires>?',
                             (*binding, now)).fetchone()
            if row:
                return row[0]
            approval_id = str(uuid4())
            db.execute('INSERT INTO tool_approvals VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (approval_id, principal.subject, principal.client, agent, tool, binding[-1],
                        canonical(arguments), correlation, now + 300, 'pending'))
            return approval_id

    def preview(self, approval_id):
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM tool_approvals WHERE id=? AND state=? AND expires>?',
                             (approval_id, 'pending', self.now())).fetchone()
        if row is None:
            raise ValueError('Approval is missing, expired, or already handled. Ask Claude to prepare it again.')
        return dict(row)

    def decide(self, approval_id, approved):
        now = self.now()
        with self.store.connection(write=True) as db:
            row = db.execute('SELECT * FROM tool_approvals WHERE id=? AND state=? AND expires>?',
                             (approval_id, 'pending', now)).fetchone()
            if row is None:
                raise ValueError('Approval expired or was already handled. Nothing was approved.')
            state = 'approved' if approved is True else 'declined'
            db.execute('UPDATE tool_approvals SET state=? WHERE id=?', (state, approval_id))
            # The decision and audit record commit together. No comment text goes into the audit.
            args = json.loads(row['arguments'])
            db.execute('INSERT INTO audit(subject,client,action,case_id,at,correlation_id,outcome,reason) '
                       'VALUES (?,?,?,?,?,?,?,?)',
                       (row['subject'], row['client'], 'mcp.approval.local-terminal', args['caseId'],
                        datetime.fromtimestamp(now, timezone.utc).isoformat(), row['correlation_id'], state, None))

    def consume(self, principal, agent, tool, arguments):
        binding = self.binding(principal, agent, tool, arguments)
        with self.store.connection(write=True) as db:
            now = self.now()
            db.execute('DELETE FROM tool_approvals WHERE expires <= ?', (now,))
            row = db.execute('SELECT id FROM tool_approvals WHERE subject=? AND client=? AND agent=? '
                             'AND fingerprint=? AND state=? AND expires>?', (*binding, 'approved', now)).fetchone()
            if row is None:
                return False
            # One concurrent request can consume the approval. It cannot authorize a second POST.
            db.execute('UPDATE tool_approvals SET state=?, arguments=? WHERE id=?', ('consumed', '{}', row[0]))
            return True
