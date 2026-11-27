"""Bounded read retries and a small circuit breaker for local HTTP sources."""
import asyncio
import csv
import io
import random
import time

import httpx

from .contract import Problem, valid


class Upstreams:
    def __init__(self, settings, transport=None):
        self.settings=settings
        self.client=httpx.AsyncClient(base_url=settings.upstream_url, timeout=settings.timeout,
                                      follow_redirects=False, trust_env=False, transport=transport)
        self.failures={}
        self.open_until={}

    async def close(self):
        await self.client.aclose()

    async def get(self, source, path, correlation, parse):
        if time.monotonic() < self.open_until.get(source,0):
            raise Problem(503,'upstream-unavailable','A required data source is temporarily unavailable.', {'Retry-After':'5'})
        for attempt in range(self.settings.attempts):
            try:
                # wait_for bounds even a transport that does not implement socket timeouts.
                response=await asyncio.wait_for(self.client.get(path,headers={'X-Correlation-ID':correlation}),self.settings.timeout)
                if response.status_code==404:
                    self.failures[source]=0
                    return None
                if response.status_code>=500 or response.status_code==429:
                    raise ValueError('Temporary source failure')
                response.raise_for_status()
                result=parse(response)
                self.failures[source]=0
                self.open_until.pop(source,None)
                return result
            except (httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError, TypeError):
                if attempt+1<self.settings.attempts:
                    await asyncio.sleep(self.settings.backoff*(2**attempt)+random.uniform(0,self.settings.backoff))
        self.failures[source]=self.failures.get(source,0)+1
        if self.failures[source]>=self.settings.circuit_threshold:
            self.open_until[source]=time.monotonic()+self.settings.circuit_seconds
        raise Problem(503,'upstream-unavailable','A required data source is temporarily unavailable.', {'Retry-After':'5'})

    async def entitlement(self, account, correlation):
        def parse(response):
            rows=list(csv.DictReader(io.StringIO(response.text)))
            if len(rows)!=1 or rows[0]['account_id']!=account:
                raise ValueError('Invalid customer data')
            r=rows[0]
            result={'id':r['account_id'],'name':r['name'],'supportTier':r['support_tier'],
                    'renewalDate':r['contract_end'],'arrUsd':float(r['arr_usd']),
                    'usage':None,'degraded':False,'unavailableSources':[]}
            if not valid('CustomerSummary',result):
                raise ValueError('Invalid contract data')
            return result
        return await self.get('entitlements','/entitlements/'+account,correlation,parse)

    async def usage(self, account, correlation):
        def parse(response):
            r=response.json()
            if not valid('UsageSummary',r):
                raise ValueError('Invalid usage data')
            return r
        return await self.get('usage','/usage/'+account,correlation,parse)

    async def cases(self, correlation):
        def parse(response):
            rows=response.json()
            if not isinstance(rows,list) or not all(valid('Case',r) for r in rows):
                raise ValueError('Invalid case data')
            if len({r['id'] for r in rows})!=len(rows):
                raise ValueError('Duplicate case IDs')
            if any(r['etag']!='"case-{}-v{}"'.format(r['id'],r['version']) for r in rows):
                raise ValueError('Invalid case version')
            return rows
        result=await self.get('cases','/cases',correlation,parse)
        if result is None:
            raise Problem(503,'upstream-unavailable','The case source is unavailable.',{'Retry-After':'5'})
        return result
