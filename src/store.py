"""SQLite persistence. Values use placeholders; user text is never pasted into SQL."""
import csv
import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

from .config import ROOT, timestamp
from .contract import Problem


def case_view(row):
    return {'id': row['id'], 'customerId': row['account_id'], 'priority': row['priority'],
            'status': row['status'], 'openedAt': row['opened_at'], 'subject': row['subject'],
            'version': row['version'], 'etag': '"case-{}-v{}"'.format(row['id'], row['version'])}


class Store:
    def __init__(self, settings):
        self.settings = settings
        self._inflight = set()
        self._guard = threading.Lock()
        settings.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript((ROOT / 'src/schema.sql').read_text())
        self.seed()

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(str(self.settings.database), timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write:
                # Serialize the short local write so version checks cannot race updates.
                db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def seed(self):
        with self.connection(write=True) as db:
            if db.execute('SELECT 1 FROM entitlements LIMIT 1').fetchone():
                return
            now = self.settings.clock()
            with (ROOT / 'fixtures/entitlements.csv').open() as handle:
                for row in csv.DictReader(handle):
                    end = (now + timedelta(days=int(row['renewal_days']))).date().isoformat()
                    db.execute('INSERT INTO entitlements VALUES (?,?,?,?,?)',
                               (row['account_id'],row['name'],row['support_tier'],end,int(row['arr_usd'])))
            for row in json.loads((ROOT / 'fixtures/cases.json').read_text()):
                opened = timestamp(now - timedelta(hours=row['openedHoursAgo']))
                db.execute('INSERT INTO cases VALUES (?,?,?,?,?,?,1)',
                           (row['id'],row['accountId'],row['priority'],row['Status'],opened,row['subject']))
                for comment in row['Comments']:
                    db.execute('INSERT INTO comments VALUES (?,?,?,?,?)',
                               ('CMT-'+str(uuid4()),row['id'],comment['author'],comment['body'],opened))
            for row in json.loads((ROOT / 'fixtures/usage.json').read_text()):
                db.execute('INSERT INTO usage VALUES (?,?,?,?,?)', tuple(row[k] for k in ['account_id','month','protected_tb','api_calls','active_users']))

    def rate(self, principal):
        now = self.settings.clock().timestamp()
        window = int(now) // 60
        with self.connection(write=True) as db:
            db.execute('DELETE FROM rate_windows WHERE window < ?', (window-1,))
            db.execute('INSERT INTO rate_windows VALUES (?,?,?,1) ON CONFLICT(subject,client,window) DO UPDATE SET count=count+1',
                       (principal.subject,principal.client,window))
            count = db.execute('SELECT count FROM rate_windows WHERE subject=? AND client=? AND window=?',
                               (principal.subject,principal.client,window)).fetchone()[0]
        headers = {'X-RateLimit-Limit':'100','X-RateLimit-Remaining':str(max(0,100-count)),
                   'X-RateLimit-Reset':str((window+1)*60)}
        return headers, count > 100, max(1,int((window+1)*60-now+0.999))

    def audit(self, principal, action, case_id, correlation, outcome, reason=None, db=None):
        args=(getattr(principal,'subject',None),getattr(principal,'client',None),action,case_id,
              timestamp(self.settings.clock()),correlation,str(outcome),reason)
        sql='INSERT INTO audit(subject,client,action,case_id,at,correlation_id,outcome,reason) VALUES (?,?,?,?,?,?,?,?)'
        if db is not None:
            db.execute(sql,args)
        else:
            with self.connection(write=True) as connection:
                connection.execute(sql,args)

    def case_account(self, case_id):
        with self.connection() as db:
            row = db.execute('SELECT account_id FROM cases WHERE id=?',(case_id,)).fetchone()
            return row[0] if row else None

    def mutation(self, principal, case_id, action, body, key, if_match, correlation):
        identity = (principal.subject, principal.client, case_id, action, key)
        with self._guard:
            if identity in self._inflight:
                raise Problem(409, 'request-in-progress', 'This request is still running.', {'Retry-After': '1'})
            self._inflight.add(identity)
        try:
            return self._mutation(principal, case_id, action, body, key, if_match, correlation)
        finally:
            with self._guard:
                self._inflight.discard(identity)

    def _mutation(self, principal, case_id, action, body, key, if_match, correlation):
        now = self.settings.clock()
        path = '/v1/cases/' + case_id + '/' + action
        fingerprint = hashlib.sha256(json.dumps([body,if_match],sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        identity=(principal.subject,principal.client,'POST',path,key)
        with self.connection(write=True) as db:
            row = db.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone()
            if row is None or row['account_id'] not in principal.accounts:
                raise Problem(404,'not-found','The requested case was not found.')
            db.execute('DELETE FROM idempotency WHERE expires <= ?',(now.timestamp(),))
            saved=db.execute('SELECT * FROM idempotency WHERE subject=? AND client=? AND method=? AND path=? AND key=?',identity).fetchone()
            # Replay comes BEFORE the new-state/version checks: the first write already changed them.
            if saved:
                if saved['fingerprint'] != fingerprint:
                    raise Problem(409,'idempotency-conflict','This key was used with different input.')
                self.audit(principal,'write.replay',case_id,correlation,'success',db=db)
                headers={'Idempotency-Replayed':'true'}
                if saved['etag']:
                    headers['ETag']=saved['etag']
                return saved['status'],json.loads(saved['body']),headers
            current=case_view(row)
            if action=='escalate':
                if if_match != current['etag']:
                    raise Problem(412,'stale-version','Read the latest case before escalating.')
                if row['status']!='open' or row['priority'] not in ('P1','P2'):
                    raise Problem(409,'invalid-transition','Only open P1 or P2 cases can be escalated.')
                db.execute('UPDATE cases SET status=?, version=version+1 WHERE id=?',('escalated',case_id))
                result=case_view(db.execute('SELECT * FROM cases WHERE id=?',(case_id,)).fetchone())
                status=200
                etag=result['etag']
                event={'id':str(uuid4()),'type':'case.escalated','schemaVersion':1,'occurredAt':timestamp(now),
                       'data':{'caseId':case_id,'customerId':row['account_id'],'previousStatus':'open',
                               'status':'escalated','priority':row['priority'],'version':result['version']}}
                db.execute('INSERT INTO events VALUES (?,?,?,?)',(event['id'],case_id,json.dumps(event),timestamp(now)))
            else:
                if row['status']=='closed':
                    raise Problem(409,'case-closed','Closed cases do not accept new comments.')
                result={'id':'CMT-'+str(uuid4()),'caseId':case_id,'author':principal.subject,
                        'body':body['body'],'createdAt':timestamp(now)}
                db.execute('INSERT INTO comments VALUES (?,?,?,?,?)',tuple(result[k] for k in ['id','caseId','author','body','createdAt']))
                db.execute('UPDATE cases SET version=version+1 WHERE id=?',(case_id,))
                status,etag=201,None
            self.audit(principal,'case.'+action,case_id,correlation,'success',body.get('reason'),db=db)
            db.execute('INSERT INTO idempotency VALUES (?,?,?,?,?,?,?,?,?,?)',
                       identity+(fingerprint,status,json.dumps(result),etag,now.timestamp()+86400))
            headers={'Idempotency-Replayed':'false'}
            if etag:
                headers['ETag']=etag
            return status,result,headers

    def receive(self, event, raw):
        now=self.settings.clock().timestamp()
        digest=hashlib.sha256(raw).hexdigest()
        with self.connection(write=True) as db:
            db.execute('DELETE FROM webhook_receipts WHERE received_at < ?',(now-7*86400,))
            existing=db.execute('SELECT body_hash FROM webhook_receipts WHERE id=?',(event['id'],)).fetchone()
            if existing and existing[0]!=digest:
                raise Problem(409,'event-conflict','This event ID was accepted with different content.')
            if not existing:
                db.execute('INSERT INTO webhook_receipts VALUES (?,?,?)',(event['id'],digest,now))
