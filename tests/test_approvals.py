"""Approval storage tests using only Python's standard library and real SQLite."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mcp'))
from approvals import Approvals


class LocalStore:
    def __init__(self, path):
        self.path = path
        self.time = datetime(2026, 11, 27, tzinfo=timezone.utc)
        self.settings = SimpleNamespace(clock=lambda: self.time)
        with self.connection() as db:
            db.executescript((Path(__file__).resolve().parents[1] / 'src/schema.sql').read_text())

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = LocalStore(str(Path(self.directory.name) / 'approval.db'))
        self.approvals = Approvals(self.store)
        self.user = SimpleNamespace(subject='support-demo', client='local-demo')
        self.args = {'caseId': 'CS-10231', 'body': 'Investigating.', 'idempotencyKey': 'approval-test-001'}
        self.tool = 'add_case_comment'

    def prepare(self):
        return self.approvals.prepare(self.user, 'agent-a', self.tool, self.args, 'test-correlation')

    def consume(self, **changes):
        values = dict(principal=self.user, agent='agent-a', tool=self.tool, arguments=self.args)
        values.update(changes)
        return self.approvals.consume(**values)

    def test_pending_cannot_execute_and_repeated_prepare_reuses_id(self):
        first = self.prepare()
        self.assertEqual(first, self.prepare())
        self.assertFalse(self.consume())
        self.assertEqual('pending', self.approvals.preview(first)['state'])

    def test_approval_is_single_use_and_audited_without_text(self):
        self.approvals.decide(self.prepare(), True)
        self.assertTrue(self.consume())
        self.assertFalse(self.consume())
        with self.store.connection() as db:
            audit = db.execute('SELECT * FROM audit').fetchone()
            self.assertEqual('approved', audit['outcome'])
            self.assertIsNone(audit['reason'])
            self.assertEqual('{}', db.execute('SELECT arguments FROM tool_approvals').fetchone()[0])

    def test_approval_is_bound_to_exact_action_and_identity(self):
        self.approvals.decide(self.prepare(), True)
        self.assertFalse(self.consume(arguments={**self.args, 'body': 'Other text'}))
        self.assertFalse(self.consume(arguments={**self.args, 'caseId': 'CS-10232'}))
        self.assertFalse(self.consume(arguments={**self.args, 'idempotencyKey': 'other-key-001'}))
        self.assertFalse(self.consume(agent='agent-b'))
        self.assertFalse(self.consume(principal=SimpleNamespace(subject='other-user', client='local-demo')))
        self.assertFalse(self.consume(principal=SimpleNamespace(subject='support-demo', client='other-client')))
        self.assertFalse(self.consume(tool='escalate_case'))
        self.assertTrue(self.consume())

    def test_declined_cannot_execute(self):
        self.approvals.decide(self.prepare(), False)
        self.assertFalse(self.consume())

    def test_expired_pending_cannot_be_approved(self):
        approval_id = self.prepare()
        self.store.time += timedelta(seconds=301)
        with self.assertRaises(ValueError):
            self.approvals.preview(approval_id)
        with self.assertRaises(ValueError):
            self.approvals.decide(approval_id, True)
        self.assertFalse(self.consume())

    def test_approved_expires_from_creation_time(self):
        approval_id = self.prepare()
        self.store.time += timedelta(seconds=299)
        self.approvals.decide(approval_id, True)
        self.store.time += timedelta(seconds=2)
        self.assertFalse(self.consume())

    def test_escalation_approval_binds_case_version(self):
        self.tool = 'escalate_case'
        self.args = {'caseId': 'CS-10235', 'reason': 'Backup needs urgent attention.',
                     'ifMatch': '"case-CS-10235-v1"', 'idempotencyKey': 'escalation-test-001'}
        self.approvals.decide(self.prepare(), True)
        self.assertFalse(self.consume(arguments={**self.args, 'ifMatch': '"case-CS-10235-v2"'}))
        self.assertTrue(self.consume())

    def test_audit_failure_rolls_back_approval(self):
        approval_id = self.prepare()
        with self.store.connection(write=True) as db:
            db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.approvals.decide(approval_id, True)
        self.assertFalse(self.consume())
        self.assertEqual('pending', self.approvals.preview(approval_id)['state'])


if __name__ == '__main__':
    unittest.main()
