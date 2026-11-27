"""Each test gets a fresh database, fixed business clock, and local HTTP mocks."""
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api import create_api
from src.auth import mint
from src.config import Settings
from src.mocks import create_mocks
from src.store import Store
from src.upstream import Upstreams
from src.webhook import create_receiver


@pytest.fixture
def system(tmp_path):
    clock=SimpleNamespace(now=datetime(2026,11,26,12,0,10,tzinfo=timezone.utc))
    settings=Settings(tmp_path/'platform.db','j'*64,'c'*64,'w'*64,
                      timeout=0.025,backoff=0.001,circuit_seconds=0.03,
                      clock=lambda:clock.now)
    store=Store(settings)
    mocks=create_mocks(store)
    upstream=Upstreams(settings,transport=httpx.ASGITransport(app=mocks))
    app=create_api(settings,store,upstream)
    with TestClient(app,raise_server_exceptions=True) as client, TestClient(create_receiver(settings,store)) as receiver:
        yield SimpleNamespace(settings=settings,store=store,mocks=mocks,upstream=upstream,
                              client=client,receiver=receiver,clock=clock,
                              headers=lambda role='lead':{'Authorization':'Bearer '+mint(settings,role)})
