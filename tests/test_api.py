import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from src.auth import mint
from src.config import timestamp


def comment(system, key='comment-test-001', body=None, role='lead', case='CS-10231', **headers):
    return system.client.post('/v1/cases/'+case+'/comments',headers=dict(system.headers(role),**{'Idempotency-Key':key},**headers),json=body or {'body':'Investigating'})


def escalate(system, key='escalate-test-001', etag='"case-CS-10231-v1"', case='CS-10231', role='lead'):
    return system.client.post('/v1/cases/'+case+'/escalate',headers=dict(system.headers(role),**{'Idempotency-Key':key,'If-Match':etag}),json={'reason':'Critical backup failure needs a support lead.'})


def test_summary_finance_and_no_usage(system):
    support=system.client.get('/v1/customers/ACC-007',headers=system.headers('support'))
    assert support.status_code==200
    assert support.json()['usage']['protectedTb']==412.5
    assert 'arrUsd' not in support.json()
    finance=system.client.get('/v1/customers/ACC-007',headers=system.headers('finance'))
    assert finance.json()['arrUsd']==480000
    missing=system.client.get('/v1/customers/ACC-010',headers=system.headers())
    assert missing.json()['usage'] is None and missing.json()['degraded'] is False


@pytest.mark.parametrize('fault',['down','slow','invalid'])
def test_partial_failure_keeps_contract(system,fault):
    system.mocks.state.faults['usage']=fault
    r=system.client.get('/v1/customers/ACC-007',headers=system.headers())
    assert r.status_code==200
    assert r.json()['supportTier']=='Platinum'
    assert r.json()['usage'] is None
    assert r.json()['degraded'] is True and r.json()['unavailableSources']==['usage']


def test_required_entitlement_failure_is_not_no_matches(system):
    system.mocks.state.faults['entitlements']='down'
    assert system.client.get('/v1/customers/ACC-007',headers=system.headers()).status_code==503
    assert system.client.get('/v1/cases',params={'supportTier':'Platinum'},headers=system.headers()).status_code==503


def test_sample_question_and_boundary(system):
    now=system.clock.now
    q={'priority':'P1','status':'open','supportTier':'Platinum','openedBefore':timestamp(now-timedelta(hours=48)),
       'renewalFrom':now.date().isoformat(),'renewalTo':(now+timedelta(days=90)).date().isoformat()}
    r=system.client.get('/v1/cases',params=q,headers=system.headers())
    assert r.status_code==200 and [v['id'] for v in r.json()['items']]==['CS-10231']
    with system.store.connection(write=True) as db:
        db.execute('UPDATE cases SET opened_at=? WHERE id=?',(q['openedBefore'],'CS-10231'))
    assert system.client.get('/v1/cases',params=q,headers=system.headers()).json()['items']==[]


@pytest.mark.parametrize('sort',['openedAt','-openedAt'])
def test_cursor_no_duplicates_and_binding(system,sort):
    params={'limit':2,'sort':sort}
    ids=[]
    first_cursor=None
    while True:
        response=system.client.get('/v1/cases',params=params,headers=system.headers())
        assert response.status_code==200,response.text
        body=response.json()
        ids.extend(v['id'] for v in body['items'])
        cursor=body['nextCursor']
        if not cursor: break
        first_cursor=first_cursor or cursor
        params['cursor']=cursor
    assert len(ids)==len(set(ids))==7
    changed={'cursor':first_cursor,'limit':3,'sort':sort}
    assert system.client.get('/v1/cases',params=changed,headers=system.headers()).status_code==400
    unchanged={'cursor':first_cursor,'limit':2,'sort':sort}
    assert system.client.get('/v1/cases',params=unchanged,headers=system.headers('restricted')).status_code==400
    system.clock.now+=timedelta(minutes=16)
    assert system.client.get('/v1/cases',params=unchanged,headers=system.headers()).status_code==400


def test_account_and_scope_access(system):
    assert system.client.get('/v1/customers/ACC-008',headers=system.headers('restricted')).status_code==404
    assert system.client.get('/v1/cases',params={'customerId':'ACC-008'},headers=system.headers('restricted')).json()['items']==[]
    assert comment(system,role='restricted',case='CS-10232').status_code==404
    assert escalate(system,role='support').status_code==403
    assert system.client.get('/v1/cases',params={'supportTier':'Platinum'},headers=system.headers('case-reader')).status_code==403


@pytest.mark.parametrize('payload',[
    {'exp':int(time.time())-1}, {'aud':'another-service'}, {'iss':'https://other.example'},
    {'token_use':'id'}, {'nbf':int(time.time())+1000}
])
def test_bad_tokens(system,payload):
    token=mint(system.settings,'lead',**payload)
    r=system.client.get('/v1/cases',headers={'Authorization':'Bearer '+token})
    assert r.status_code==401 and 'WWW-Authenticate' in r.headers


def test_comment_replay_conflict_and_persistence(system):
    first=comment(system)
    again=comment(system)
    assert first.status_code==again.status_code==201
    assert first.json()==again.json()
    assert first.headers['Idempotency-Replayed']=='false'
    assert again.headers['Idempotency-Replayed']=='true'
    assert comment(system,body={'body':'Different text'}).status_code==409
    from src.store import Store
    reopened=Store(system.settings)
    with reopened.connection() as db:
        assert db.execute('SELECT count(*) FROM comments WHERE id=?',(first.json()['id'],)).fetchone()[0]==1
        assert db.execute('SELECT version FROM cases WHERE id=?',('CS-10231',)).fetchone()[0]==2
        assert db.execute("SELECT count(*) FROM audit WHERE action='case.comments' AND outcome='success'").fetchone()[0]==1


def test_concurrent_duplicate_comment(system):
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses=list(pool.map(lambda _:comment(system,key='parallel-comment'),range(4)))
    assert {r.status_code for r in responses} <= {201,409}
    successes=[r for r in responses if r.status_code==201]
    assert successes and len({r.json()['id'] for r in successes})==1
    for r in responses:
        if r.status_code==409: assert r.json()['type']=='urn:problem:request-in-progress'
    assert comment(system,key='parallel-comment').json()['id']==successes[0].json()['id']


def test_stale_etag_and_escalation_replay(system):
    assert comment(system).status_code==201
    assert escalate(system).status_code==412
    new_tag=system.client.get('/v1/cases',params={'caseId':'CS-10231'},headers=system.headers()).json()['items'][0]['etag']
    first=escalate(system,etag=new_tag)
    again=escalate(system,etag=new_tag)
    assert first.status_code==again.status_code==200
    assert first.json()==again.json()
    assert again.headers['Idempotency-Replayed']=='true'
    assert first.json()['status']=='escalated'
    with system.store.connection() as db:
        assert db.execute('SELECT count(*) FROM events').fetchone()[0]==1
    assert escalate(system,key='another-escalation',etag=first.headers['ETag']).status_code==409


@pytest.mark.parametrize('case',['CS-10236','CS-10237'])
def test_invalid_transitions(system,case):
    assert escalate(system,case=case,etag='"case-'+case+'-v1"').status_code==409


def test_closed_case_and_blank_comment(system):
    assert comment(system,case='CS-10236').status_code==409
    assert comment(system,body={'body':'   '}).status_code==400
    assert comment(system,body={'body':'valid','author':'admin'}).status_code==400


def test_validation_and_error_headers(system):
    r=system.client.get('/v1/cases?priority=P1&priority=P2',headers=system.headers())
    assert r.status_code==400
    assert r.headers['content-type'].startswith('application/problem+json')
    assert r.headers['Cache-Control']=='no-store'
    assert r.headers['X-Correlation-ID']==r.json()['correlationId']
    assert 'X-RateLimit-Remaining' in r.headers
    assert system.client.get('/v1/cases?limit=101',headers=system.headers()).status_code==400
    assert system.client.get('/v1/cases?unknown=1',headers=system.headers()).status_code==400
    headers=dict(system.headers(),**{'Idempotency-Key':'invalid-json-test','Content-Type':'application/json'})
    assert system.client.post('/v1/cases/CS-10231/comments',headers=headers,content='{"body":"a","body":"b"}').status_code==400
    assert system.client.post('/v1/cases/CS-10231/comments',headers=headers,content='x'*16385).status_code==413
    assert system.client.post('/v1/cases/CS-10231/escalate',headers=headers,json={'reason':'Critical failure'}).status_code==428


def test_rate_limit_counts_errors_and_recovers(system):
    for _ in range(100):
        r=system.client.get('/v1/cases?unknown=x',headers=system.headers())
        assert r.status_code==400
    r=system.client.get('/v1/cases',headers=system.headers())
    assert r.status_code==429 and r.headers['X-RateLimit-Remaining']=='0'
    assert int(r.headers['Retry-After'])>0
    system.clock.now+=timedelta(seconds=61)
    assert system.client.get('/v1/cases',headers=system.headers()).status_code==200


def test_sensitive_data_not_logged(system,caplog):
    caplog.set_level('INFO',logger='platform')
    secret='private-comment-do-not-log'
    assert comment(system,body={'body':secret}).status_code==201
    assert secret not in caplog.text
    assert 'Bearer ' not in caplog.text
    assert 'correlationId' in caplog.text


def test_mutation_rolls_back_if_audit_cannot_save(system):
    with system.store.connection(write=True) as db:
        db.executescript("CREATE TRIGGER reject_success_audit BEFORE INSERT ON audit WHEN NEW.action='case.comments' BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END;")
    assert comment(system).status_code==500
    with system.store.connection() as db:
        assert db.execute("SELECT version FROM cases WHERE id='CS-10231'").fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM idempotency').fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM comments WHERE body='Investigating'").fetchone()[0]==1  # Seeded comment only.


def test_replay_rechecks_access(system):
    assert comment(system).status_code==201
    token=mint(system.settings,'lead',accounts=[])
    r=system.client.post('/v1/cases/CS-10231/comments',headers={'Authorization':'Bearer '+token,'Idempotency-Key':'comment-test-001'},json={'body':'Investigating'})
    assert r.status_code==404


def test_idempotency_retention(system):
    first=comment(system)
    system.clock.now+=timedelta(hours=25)
    second=comment(system)
    assert first.status_code==second.status_code==201
    assert first.json()['id']!=second.json()['id']
