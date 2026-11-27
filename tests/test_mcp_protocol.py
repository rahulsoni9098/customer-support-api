"""Exercise actual MCP initialization, discovery, tool calls, and confirmation over stdio."""
import asyncio
from pathlib import Path
import sqlite3
import sys

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client


def test_stdio_protocol_and_human_confirmation(tmp_path):
    async def run():
        approvals = []
        async def human(context, params):
            approvals.append(params.message)
            return types.ElicitResult(action='accept', content={'approve': len(approvals) > 1})
        params = StdioServerParameters(command=sys.executable,
            args=[str(Path(__file__).with_name('mcp_process.py')), str(tmp_path)])
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, elicitation_callback=human) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert len(tools.tools) == 4
                result = await session.call_tool('search_cases', {'limit': 1})
                assert not result.isError and len(result.structuredContent['data']['items']) == 1
                args = {'caseId': 'CS-10231', 'body': 'Human approved test comment.',
                        'idempotencyKey': 'protocol-comment-001'}
                denied = await session.call_tool('add_case_comment', args)
                assert denied.isError
                accepted = await session.call_tool('add_case_comment', args)
                assert not accepted.isError
                assert len(approvals) == 2 and 'Human approved test comment.' in approvals[1]
                invalid = await session.call_tool('search_cases', {'priority': 'URGENT'})
                assert invalid.isError and invalid.structuredContent['error']['status'] == 400
    asyncio.run(run())


def test_stdio_without_confirmation_support_requires_local_approval(tmp_path):
    async def run():
        params = StdioServerParameters(command=sys.executable,
            args=[str(Path(__file__).with_name('mcp_process.py')), str(tmp_path)])
        async with stdio_client(params) as (reader, writer):
            # No elicitation callback: this client cannot present a human form.
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                result = await session.call_tool('add_case_comment', {
                    'caseId': 'CS-10231', 'body': 'Must not be saved.',
                    'idempotencyKey': 'unsupported-form-001',
                })
                assert result.isError
                assert result.structuredContent['error']['code'] == 'confirmation-required'
                with sqlite3.connect(tmp_path / 'protocol.db') as db:
                    assert db.execute('SELECT count(*) FROM idempotency').fetchone()[0] == 0
                    assert db.execute('SELECT count(*) FROM comments').fetchone()[0] == 1
                    assert db.execute("SELECT count(*) FROM tool_approvals WHERE state='pending'").fetchone()[0] == 1
    asyncio.run(run())
