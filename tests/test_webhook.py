import json
from uuid import uuid4

from src.config import timestamp
from src.webhook import signature


def event(system):
    return {'id':str(uuid4()),'type':'case.escalated','schemaVersion':1,'occurredAt':timestamp(system.clock.now),
            'data':{'caseId':'CS-10231','customerId':'ACC-007','previousStatus':'open','status':'escalated','priority':'P1','version':2}}


def send(system,payload,stamp=None,signature_override=None):
    raw=json.dumps(payload,separators=(',',':')).encode()
    stamp=stamp or str(int(system.clock.now.timestamp()))
    headers={'Content-Type':'application/json','X-Webhook-Timestamp':stamp,
             'X-Webhook-Signature':signature_override or signature(system.settings.webhook_secret,stamp,raw)}
    return system.receiver.post('/events/case-escalated',headers=headers,content=raw)


def test_valid_duplicate_and_conflicting_event(system):
    payload=event(system)
    assert send(system,payload).status_code==204
    assert send(system,payload).status_code==204
    payload['data']['version']=3
    assert send(system,payload).status_code==409
    with system.store.connection() as db:
        assert db.execute('SELECT count(*) FROM webhook_receipts').fetchone()[0]==1
        assert db.execute('SELECT status FROM cases WHERE id=?',('CS-10231',)).fetchone()[0]=='open'


def test_forged_expired_and_changed_body(system):
    payload=event(system)
    assert send(system,payload,signature_override='v1='+'0'*64).status_code==401
    expired=str(int(system.clock.now.timestamp())-301)
    assert send(system,payload,stamp=expired).status_code==401
    future=str(int(system.clock.now.timestamp())+301)
    assert send(system,payload,stamp=future).status_code==401
    stamp=str(int(system.clock.now.timestamp()))
    signed=signature(system.settings.webhook_secret,stamp,json.dumps(payload,separators=(',',':')).encode())
    payload['data']['version']=3
    assert send(system,payload,stamp=stamp,signature_override=signed).status_code==401
    with system.store.connection() as db:
        assert db.execute('SELECT count(*) FROM webhook_receipts').fetchone()[0]==0
