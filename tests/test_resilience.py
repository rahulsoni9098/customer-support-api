import asyncio

import httpx
import pytest

from src.auth import Principal
from src.contract import Problem
from src.cursors import make_cursor, read_cursor
from src.upstream import Upstreams


def test_retry_then_success(system):
    async def scenario():
        calls=[]
        async def handler(request):
            calls.append(request)
            if len(calls)<3: return httpx.Response(503)
            return httpx.Response(200,json={'month':'2026-09','protectedTb':1,'apiCalls':2,'activeUsers':3})
        adapter=Upstreams(system.settings,transport=httpx.MockTransport(handler))
        try:
            assert (await adapter.usage('ACC-007','test-correlation'))['apiCalls']==2
            assert len(calls)==3
            assert all(r.headers['X-Correlation-ID']=='test-correlation' for r in calls)
        finally:
            await adapter.close()
    asyncio.run(scenario())


def test_circuit_stops_calls_then_recovers(system):
    async def scenario():
        state={'calls':0,'fail':True}
        async def handler(request):
            state['calls']+=1
            return httpx.Response(503) if state['fail'] else httpx.Response(200,json={'month':'2026-09','protectedTb':1,'apiCalls':2,'activeUsers':3})
        adapter=Upstreams(system.settings,transport=httpx.MockTransport(handler))
        try:
            for _ in range(3):
                with pytest.raises(Problem): await adapter.usage('ACC-007','tracking')
            calls=state['calls']
            with pytest.raises(Problem): await adapter.usage('ACC-007','tracking')
            assert state['calls']==calls==9
            await asyncio.sleep(system.settings.circuit_seconds+0.01)
            state['fail']=False
            assert await adapter.usage('ACC-007','tracking')
            assert state['calls']==calls+1
        finally:
            await adapter.close()
    asyncio.run(scenario())


def test_cursor_tampering_and_changed_access(system):
    p=Principal('user','client',frozenset({'cases:read'}),frozenset({'ACC-007'}))
    filters={'limit':20,'sort':'openedAt'}
    token=make_cursor(system.settings,p,filters,{'id':'CS-10231','openedAt':'2026-11-23T12:00:00Z'})
    assert read_cursor(system.settings,p,filters,token)[1]=='CS-10231'
    with pytest.raises(Problem): read_cursor(system.settings,p,filters,'x'+token[1:])
    changed=Principal('user','client',p.scopes,frozenset({'ACC-007','ACC-008'}))
    with pytest.raises(Problem): read_cursor(system.settings,changed,filters,token)
