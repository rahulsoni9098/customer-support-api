"""Receiver for the outgoing event contract. It records events, never re-escalates cases."""
import asyncio
import hashlib
import hmac
import json
import logging
import re
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import Response

from .api import problem_response
from .contract import Problem, body_bytes, parse_json, query_values, uuid_text, validate


def signature(secret, timestamp, raw):
    return 'v1='+hmac.new(secret.encode(),timestamp.encode('ascii')+b'.'+raw,hashlib.sha256).hexdigest()


def create_receiver(settings, store):
    app=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)

    @app.middleware('http')
    async def errors(request, call_next):
        correlation=str(uuid4())
        try:
            supplied=request.headers.get('x-correlation-id')
            if supplied:
                if not uuid_text(supplied):
                    raise Problem(400,'validation-error','X-Correlation-ID must be a UUID.')
                correlation=supplied
            request.state.correlation=correlation
            response=await call_next(request)
        except Problem as error:
            response=problem_response(error,correlation)
        except Exception:
            response=problem_response(Problem(503,'receiver-unavailable','Event could not be stored.',{'Retry-After':'5'}),correlation)
        response.headers['X-Correlation-ID']=correlation
        response.headers['Cache-Control']='no-store'
        logging.getLogger('platform').info(json.dumps({'event':'webhook_receipt','status':response.status_code,'correlationId':correlation}))
        return response

    @app.post('/events/case-escalated')
    async def receive(request: Request):
        query_values(request)
        for name in ('x-webhook-timestamp','x-webhook-signature','x-correlation-id','content-type'):
            if len(request.headers.getlist(name))>1:
                raise Problem(400,'validation-error','Repeated headers are not allowed.')
        stamp=request.headers.get('x-webhook-timestamp','')
        supplied=request.headers.get('x-webhook-signature','')
        challenge={'WWW-Authenticate':'HMAC realm="case-webhooks"'}
        if not re.fullmatch(r'v1=[0-9a-f]{64}',supplied):
            raise Problem(401,'invalid-signature','Webhook authentication failed.',challenge)
        if not re.fullmatch(r'[0-9]{10,12}',stamp):
            raise Problem(400,'validation-error','Timestamp must contain Unix seconds.')
        raw=await body_bytes(request)
        if abs(settings.clock().timestamp()-int(stamp))>300 or not hmac.compare_digest(signature(settings.webhook_secret,stamp,raw),supplied):
            raise Problem(401,'invalid-signature','Webhook authentication failed.',challenge)
        # Verify exact bytes first, then parse and validate the event.
        event=parse_json(raw)
        validate('CaseEscalatedEvent',event)
        await asyncio.to_thread(store.receive,event,raw)
        return Response(status_code=204)

    return app
