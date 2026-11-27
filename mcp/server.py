"""Run with: python mcp/server.py. Stdio is reserved for MCP protocol messages."""
import argparse
import asyncio
import json
import logging
from pathlib import Path
import sys

# This folder deliberately has no __init__.py: 'mcp' refers to the official SDK.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from src.config import ROOT, load_settings, timestamp
from src.contract import Problem
from src.store import Store
from bridge import Bridge, compact
from schemas import INSTRUCTIONS, TOOLS


def create_server(bridge):
    server = Server('customer-support', version='1.0.0',
                    instructions=INSTRUCTIONS + ' Current UTC time: ' + timestamp(bridge.settings.clock()))

    @server.list_tools()
    async def list_tools():
        return [types.Tool(name=name, description=spec['description'], inputSchema=spec['inputSchema'],
                           annotations=types.ToolAnnotations(
                               readOnlyHint=name in ('search_cases', 'get_customer_summary'),
                               destructiveHint=name == 'escalate_case', idempotentHint=True, openWorldHint=False))
                for name, spec in TOOLS.items()]

    # Validate inside Bridge so rejected calls are also audited and errors never echo user input.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        async def confirm(message):
            session = server.request_context.session
            caps = session.client_params.capabilities if session.client_params else None
            if caps is None or caps.elicitation is None:
                raise Problem(403, 'confirmation-unavailable',
                              'This client did not advertise MCP confirmation support. '
                              'No approval form was shown and nothing was changed.')
            answer = await session.elicit_form(message, {
                'type': 'object', 'properties': {'approve': {'type': 'boolean',
                'title': 'Approve this exact change', 'default': False}}, 'required': ['approve'],
            })
            return answer.action == 'accept' and (answer.content or {}).get('approve') is True
        try:
            result = await bridge.call(name, arguments or {}, confirm)
        except Exception:
            # Do not let the SDK echo database paths or other exception details to the model.
            result = {'ok': False, 'error': {'code': 'audit-unavailable', 'status': 503,
                      'message': 'Tool could not record its audit result. If this was a write, keep the original idempotency key.'}}
        return types.CallToolResult(content=[types.TextContent(type='text', text=compact(result))],
                                    structuredContent=result, isError=not result['ok'])
    return server


def read_token(path, role):
    # Only the trusted launch command selects identity. Tool arguments cannot change it.
    values = json.loads(path.read_text())['values']
    token = next(item['value'] for item in values if item['key'] == role + 'Token')
    if not isinstance(token, str) or not token:
        raise ValueError('Missing demo token')
    return token


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', choices=['support', 'finance', 'lead'], default='support')
    parser.add_argument('--agent', default='support-copilot')
    parser.add_argument('--environment', type=Path, default=ROOT / 'data/postman-local.environment.json')
    args = parser.parse_args()
    settings = load_settings()
    try:
        token = read_token(args.environment, args.role)
    except (OSError, ValueError, KeyError, StopIteration):
        raise SystemExit('Generate the local environment first: python -m scripts.postman_env')
    bridge = Bridge(settings, Store(settings), token, args.agent)
    server = create_server(bridge)
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        await bridge.close()


if __name__ == '__main__':
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    asyncio.run(main())
