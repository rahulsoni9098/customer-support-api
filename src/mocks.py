"""Local source adapters. Tests can simulate failures without public control endpoints."""
import asyncio
import csv
import io

from fastapi import FastAPI
from fastapi.responses import Response

from .store import case_view


def create_mocks(store):
    app=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)
    app.state.faults={}

    async def fault(source):
        mode=app.state.faults.get(source)
        if mode=='slow':
            await asyncio.sleep(2)
        if mode=='down':
            return Response(status_code=503)
        if mode=='invalid':
            return Response('invalid source data',media_type='text/plain')

    @app.get('/entitlements/{account}')
    async def entitlement(account):
        failed=await fault('entitlements')
        if failed is not None: return failed
        with store.connection() as db:
            row=db.execute('SELECT * FROM entitlements WHERE account_id=?',(account,)).fetchone()
        if row is None: return Response(status_code=404)
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=list(row.keys()))
        writer.writeheader()
        writer.writerow(dict(row))
        return Response(stream.getvalue(),media_type='text/csv')

    @app.get('/usage/{account}')
    async def usage(account):
        failed=await fault('usage')
        if failed is not None: return failed
        with store.connection() as db:
            row=db.execute('SELECT * FROM usage WHERE account_id=? ORDER BY month DESC LIMIT 1',(account,)).fetchone()
        if row is None: return Response(status_code=404)
        return {'month':row['month'],'protectedTb':row['protected_tb'],
                'apiCalls':row['api_calls'],'activeUsers':row['active_users']}

    @app.get('/cases')
    async def cases():
        failed=await fault('cases')
        if failed is not None: return failed
        with store.connection() as db:
            return [case_view(row) for row in db.execute('SELECT * FROM cases')]

    return app
