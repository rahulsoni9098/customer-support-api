"""Validate real handler responses against the supplied OpenAPI document."""
import pytest
from openapi_spec_validator import validate_spec

from src.contract import SPEC, resolve, validator


def assert_response(path, method, response, webhook=False):
    operation=(SPEC['webhooks'] if webhook else SPEC['paths'])[path][method]
    definition=resolve(operation['responses'][str(response.status_code)])
    if response.status_code==204:
        assert response.content==b''
    else:
        media=response.headers['content-type'].split(';')[0]
        shape=definition['content'][media]['schema']
        validator(shape).validate(response.json())
        if response.status_code>=400:
            assert response.json()['status']==response.status_code
    for name,header in definition.get('headers',{}).items():
        if name not in response.headers:
            continue  # OAS response headers are optional; required operational headers are checked separately.
        shape=resolve(header)['schema']
        value=response.headers[name]
        kind=resolve(shape).get('type')
        if kind=='integer': value=int(value)
        if kind=='boolean':
            assert value in ('true','false')
            value=value=='true'
        validator(shape).validate(value)
    assert response.headers['Cache-Control']=='no-store'
    assert 'X-Correlation-ID' in response.headers


def test_openapi_is_valid():
    validate_spec(SPEC)


def test_success_responses_follow_contract(system):
    h=system.headers()
    for role in ('support','finance'):
        r=system.client.get('/v1/customers/ACC-007',headers=system.headers(role))
        assert r.status_code==200
        assert_response('/v1/customers/{id}','get',r)
    system.mocks.state.faults['usage']='down'
    r=system.client.get('/v1/customers/ACC-007',headers=h)
    assert_response('/v1/customers/{id}','get',r)
    r=system.client.get('/v1/cases?limit=2',headers=h)
    assert_response('/v1/cases','get',r)
    r=system.client.post('/v1/cases/CS-10231/comments',headers=dict(h,**{'Idempotency-Key':'contract-comment'}),json={'body':'Investigating'})
    assert r.status_code==201
    assert_response('/v1/cases/{id}/comments','post',r)
    latest=system.client.get('/v1/cases?caseId=CS-10231',headers=h).json()['items'][0]['etag']
    r=system.client.post('/v1/cases/CS-10231/escalate',headers=dict(h,**{'Idempotency-Key':'contract-escalate','If-Match':latest}),json={'reason':'Critical backup failure'})
    assert r.status_code==200
    assert_response('/v1/cases/{id}/escalate','post',r)


@pytest.mark.parametrize('url,role,status',[
    ('/v1/cases?priority=URGENT','lead',400),
    ('/v1/cases',None,401),
    ('/v1/customers/ACC-007','case-reader',403),
    ('/v1/customers/ACC-008','restricted',404),
])
def test_error_responses_follow_contract(system,url,role,status):
    r=system.client.get(url,headers=system.headers(role) if role else {})
    assert r.status_code==status
    path='/v1/customers/{id}' if '/customers/' in url else '/v1/cases'
    assert_response(path,'get',r)


def test_webhook_responses_follow_contract(system):
    import json
    from uuid import uuid4
    from src.config import timestamp
    from src.webhook import signature
    raw=json.dumps({'id':str(uuid4()),'type':'case.escalated','schemaVersion':1,'occurredAt':timestamp(system.clock.now),
                    'data':{'caseId':'CS-10231','customerId':'ACC-007','previousStatus':'open','status':'escalated','priority':'P1','version':2}}).encode()
    stamp=str(int(system.clock.now.timestamp()))
    h={'Content-Type':'application/json','X-Webhook-Timestamp':stamp,
       'X-Webhook-Signature':signature(system.settings.webhook_secret,stamp,raw)}
    r=system.receiver.post('/events/case-escalated',headers=h,content=raw)
    assert r.status_code==204
    assert_response('case.escalated','post',r,webhook=True)
    h['X-Webhook-Signature']='v1='+'0'*64
    r=system.receiver.post('/events/case-escalated',headers=h,content=raw)
    assert r.status_code==401
    assert_response('case.escalated','post',r,webhook=True)
