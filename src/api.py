"""The REST API. Endpoint behavior comes from openapi.yaml."""
import asyncio
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .auth import authenticate
from .contract import SPEC, Problem, body_bytes, parse_json, query_values, uuid_text, validate, validator
from .cursors import make_cursor, read_cursor
from .store import Store
from .upstream import Upstreams

log=logging.getLogger('platform')


def problem_response(error, correlation):
    return JSONResponse(error.body(correlation),status_code=error.status,
                        media_type='application/problem+json',headers=error.headers)


def create_api(settings, store=None, upstreams=None):
    store=store or Store(settings)
    upstreams=upstreams or Upstreams(settings)

    @asynccontextmanager
    async def lifespan(app):
        yield
        await upstreams.close()

    app=FastAPI(title=SPEC['info']['title'],lifespan=lifespan,redoc_url=None)
    # Serve the contract we agreed on, rather than FastAPI's inferred replacement.
    app.openapi=lambda: SPEC
    app.state.store=store
    app.state.upstreams=upstreams

    @app.middleware('http')
    async def request_rules(request, call_next):
        started=time.monotonic()
        correlation=str(uuid4())
        rate_headers={}
        principal=None
        action='http.request'
        case_id=None
        status=500
        if request.url.path in ('/docs','/openapi.json'):
            return await call_next(request)
        try:
            supplied=request.headers.get('x-correlation-id')
            if supplied:
                if not uuid_text(supplied):
                    raise Problem(400,'validation-error','X-Correlation-ID must be a UUID.')
                correlation=supplied
            request.state.correlation=correlation
            for header in ['authorization','x-correlation-id','idempotency-key','if-match','content-type']:
                if len(request.headers.getlist(header))>1:
                    raise Problem(400,'validation-error','Repeated request headers are not allowed.')
            principal=authenticate(request,settings)
            request.state.principal=principal
            rate_headers,limited,retry=await asyncio.to_thread(store.rate,principal)
            if limited:
                raise Problem(429,'rate-limited','Too many requests.',{'Retry-After':str(retry)})
            match=re.fullmatch(r'/v1/cases/(CS-[A-Za-z0-9-]{1,40})/(comments|escalate)',request.url.path)
            if match:
                case_id,action=match.groups()
            response=await call_next(request)
        except Problem as error:
            response=problem_response(error,correlation)
        except Exception:
            # Keep unexpected exception contents out of responses and ordinary logs.
            response=problem_response(Problem(500,'internal-error','The request could not be completed.'),correlation)
        status=response.status_code
        response.headers.update(rate_headers)
        response.headers['X-Correlation-ID']=correlation
        response.headers['Cache-Control']='no-store'
        if request.method=='POST':
            try:
                await asyncio.to_thread(store.audit,principal,'request.'+action,case_id,correlation,status)
            except Exception:
                log.error(json.dumps({'event':'audit_write_failed','correlationId':correlation}))
        log.info(json.dumps({'event':'request','method':request.method,'operation':action,
                             'status':status,'correlationId':correlation,
                             'durationMs':round((time.monotonic()-started)*1000,2)}))
        return response

    @app.exception_handler(HTTPException)
    async def framework_error(request, error):
        return problem_response(Problem(error.status_code,'http-error','Request cannot be handled.'),
                                getattr(request.state,'correlation',str(uuid4())))

    @app.get('/v1/customers/{id}')
    async def customer(id: str, request: Request):
        p=request.state.principal
        p.require('customers:read')
        query_values(request)
        validate('CustomerId',id)
        if id not in p.accounts:
            raise Problem(404,'not-found','The requested customer was not found.')
        result=await upstreams.entitlement(id,request.state.correlation)
        if result is None:
            raise Problem(404,'not-found','The requested customer was not found.')
        try:
            result['usage']=await upstreams.usage(id,request.state.correlation)
        except Problem as error:
            if error.status!=503: raise
            result.update(usage=None,degraded=True,unavailableSources=['usage'])
        if 'finance:read' not in p.scopes:
            result.pop('arrUsd',None)
        return JSONResponse(result)

    @app.get('/v1/cases')
    async def search(request: Request):
        p=request.state.principal
        p.require('cases:read')
        values=query_values(request,search=True)
        if any(k in values for k in ('supportTier','renewalFrom','renewalTo')):
            p.require('customers:read')
        cursor=values.pop('cursor',None)
        position=read_cursor(settings,p,values,cursor) if cursor else None
        rows=await upstreams.cases(request.state.correlation)
        rows=[r for r in rows if r['customerId'] in p.accounts]
        for field in ('caseId','customerId','priority','status'):
            if field in values:
                attr='id' if field=='caseId' else field
                rows=[r for r in rows if r[attr]==values[field]]
        if 'openedBefore' in values:
            cutoff=datetime.fromisoformat(values['openedBefore'].replace('Z','+00:00'))
            rows=[r for r in rows if datetime.fromisoformat(r['openedAt'].replace('Z','+00:00'))<cutoff]
        if any(k in values for k in ('supportTier','renewalFrom','renewalTo')):
            summaries={}
            for account in sorted({r['customerId'] for r in rows}):
                summary=await upstreams.entitlement(account,request.state.correlation)
                if summary is None:
                    # Missing join data is not evidence that an account fails a filter.
                    raise Problem(503,'upstream-unavailable','Required entitlement data is missing.',{'Retry-After':'5'})
                summaries[account]=summary
            def qualifies(row):
                customer=summaries[row['customerId']]
                return (('supportTier' not in values or customer['supportTier']==values['supportTier'])
                        and customer['renewalDate']>=values.get('renewalFrom','0001-01-01')
                        and customer['renewalDate']<=values.get('renewalTo','9999-12-31'))
            rows=[r for r in rows if qualifies(r)]
        reverse=values['sort']=='-openedAt'
        # Source timestamps are normalized, and the ID gives a stable tie-breaker.
        def order(row):
            return (datetime.fromisoformat(row['openedAt'].replace('Z','+00:00')),row['id'])
        rows.sort(key=order,reverse=reverse)
        if position:
            boundary=(datetime.fromisoformat(position[0].replace('Z','+00:00')),position[1])
            rows=[r for r in rows if (order(r)<boundary if reverse else order(r)>boundary)]
        page=rows[:values['limit']]
        following=make_cursor(settings,p,values,page[-1]) if len(rows)>len(page) else None
        return JSONResponse({'items':page,'nextCursor':following})

    async def write(request, case_id, action):
        p=request.state.principal
        p.require('cases:comment' if action=='comments' else 'cases:escalate')
        query_values(request)
        validate('CaseId',case_id)
        key=request.headers.get('idempotency-key')
        key_shape=SPEC['components']['parameters']['IdempotencyKey']['schema']
        if list(validator(key_shape).iter_errors(key)):
            raise Problem(400,'validation-error','A valid Idempotency-Key is required.')
        if_match=request.headers.get('if-match') if action=='escalate' else None
        if action=='escalate':
            if if_match is None:
                raise Problem(428,'precondition-required','Supply the current case ETag in If-Match.')
            validate('CaseETag',if_match)
        body=parse_json(await body_bytes(request))
        validate('CommentInput' if action=='comments' else 'EscalationInput',body)
        # Local mock ownership allows one atomic commit. No uncertain remote writes are retried.
        status,result,headers=await asyncio.to_thread(store.mutation,p,case_id,action,body,key,if_match,request.state.correlation)
        return JSONResponse(result,status_code=status,headers=headers)

    @app.post('/v1/cases/{id}/comments')
    async def comment(id: str, request: Request):
        return await write(request,id,'comments')

    @app.post('/v1/cases/{id}/escalate')
    async def escalate(id: str, request: Request):
        return await write(request,id,'escalate')

    return app
