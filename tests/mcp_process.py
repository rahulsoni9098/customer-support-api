"""Subprocess for protocol tests; all records stay in pytest's temporary directory."""
import asyncio
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'mcp'), str(ROOT)]

import httpx
from mcp.server.stdio import stdio_server
from server import create_server
from bridge import Bridge
from src.api import create_api
from src.auth import mint
from src.config import Settings
from src.mocks import create_mocks
from src.store import Store
from src.upstream import Upstreams


async def main():
    settings = Settings(Path(sys.argv[1]) / 'protocol.db', 'j' * 64, 'c' * 64, 'w' * 64)
    store = Store(settings)
    upstream = Upstreams(settings, transport=httpx.ASGITransport(app=create_mocks(store)))
    api = create_api(settings, store, upstream)
    bridge = Bridge(settings, store, mint(settings, 'lead'), transport=httpx.ASGITransport(app=api))
    server = create_server(bridge)
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        await bridge.close()
        await upstream.close()


if __name__ == '__main__':
    asyncio.run(main())
