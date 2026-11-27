"""Start the API, fake upstreams, and webhook receiver with one command."""
import asyncio
import logging
import os
import signal
import socket
from contextlib import contextmanager

import uvicorn

from .api import create_api
from .config import load_settings
from .mocks import create_mocks
from .store import Store
from .webhook import create_receiver


class LocalServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        # The parent owns signals for all services.
        yield


async def main():
    logging.basicConfig(level=logging.INFO,format='%(message)s')
    logging.getLogger('httpx').setLevel(logging.WARNING)
    settings=load_settings()
    store=Store(settings)
    # Published services listen on the container interface. Mock sources stay private.
    host=os.environ.get('HTTP_BIND_HOST','127.0.0.1')
    apps=[(8002,'127.0.0.1',create_mocks(store)),
          (8001,host,create_receiver(settings,store)),
          (8000,host,create_api(settings,store))]
    servers=[]
    # Report an occupied port before starting any of the services.
    for port,bind_host,_ in apps:
        with socket.socket() as sock:
            sock.bind((bind_host,port))
    for port,bind_host,app in apps:
        server=LocalServer(uvicorn.Config(app,host=bind_host,port=port,access_log=False,log_level='warning',lifespan='on'))
        # One parent signal handler shuts all three services down together.
        servers.append(server)
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM):
        loop.add_signal_handler(sig,lambda: [setattr(server,'should_exit',True) for server in servers])
    print('API: http://127.0.0.1:8000/docs | Webhook receiver: 8001 | Mock sources: 8002',flush=True)
    await asyncio.gather(*(server.serve() for server in servers))


if __name__=='__main__':
    asyncio.run(main())
