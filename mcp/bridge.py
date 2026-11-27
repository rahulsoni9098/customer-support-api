"""MCP safety checks and HTTP calls. Business decisions remain in the REST API."""
import asyncio
import json
import re
from types import SimpleNamespace
from uuid import uuid4

import httpx

from src.auth import authenticate
from src.config import timestamp
from src.contract import Problem, parse_json, validate, validator
from schemas import TOOLS
from approvals import Approvals

OUTPUT_LIMIT = 16 * 1024
INPUT_LIMIT = 8 * 1024
API_LIMIT = 128 * 1024
CASE_FIELDS = ('id', 'customerId', 'priority', 'status', 'openedAt', 'version', 'etag')
MESSAGES = {
    400: 'Invalid input. Check the tool schema.',
    401: 'The user token is invalid or expired. Generate a new environment and restart this connection.',
    403: 'This user does not have permission for the action.',
    404: 'The requested record was not found or is not accessible.',
    409: 'The case state or idempotency key conflicts with this request.',
    412: 'The case changed. Read it again and ask for approval of a new action.',
    428: 'Read the case and supply its current ETag.',
    429: 'Too many calls. Wait for the next minute before trying again.',
    503: 'A required service is unavailable. Do not claim there are no matching records.',
}


def compact(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


class Bridge:
    def __init__(self, settings, store, token, agent='support-copilot', transport=None):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', agent):
            raise ValueError('Invalid configured agent ID')
        self.settings, self.store, self.token, self.agent = settings, store, token, agent
        # No model-controlled URLs, redirects, proxy settings, or credentials.
        self.http = httpx.AsyncClient(base_url='http://127.0.0.1:8000', transport=transport,
                                      timeout=5, follow_redirects=False, trust_env=False)

    async def close(self):
        await self.http.aclose()

    def identity(self):
        request = SimpleNamespace(headers={'authorization': 'Bearer ' + self.token})
        return authenticate(request, self.settings)

    def start_call(self, correlation, name):
        # Record the attempt before doing anything. If this fails, no API call runs.
        with self.store.connection(write=True) as db:
            db.execute('INSERT INTO tool_calls VALUES (?,?,?,?,?,?,?,?)',
                       (correlation, self.agent, None, None, name if name in TOOLS else 'unknown',
                        timestamp(self.settings.clock()), None, 'started'))

    def count_call(self, principal, correlation):
        window = int(self.settings.clock().timestamp()) // 60
        with self.store.connection(write=True) as db:
            db.execute('UPDATE tool_calls SET subject=?, client=? WHERE correlation_id=?',
                       (principal.subject, principal.client, correlation))
            db.execute('DELETE FROM agent_rate_windows WHERE window < ?', (window - 1,))
            db.execute('INSERT INTO agent_rate_windows VALUES (?,?,?,1) '
                       'ON CONFLICT(subject,agent,window) DO UPDATE SET count=count+1',
                       (principal.subject, self.agent, window))
            count = db.execute('SELECT count FROM agent_rate_windows WHERE subject=? AND agent=? AND window=?',
                               (principal.subject, self.agent, window)).fetchone()[0]
        if count > 30:
            raise Problem(429, 'agent-rate-limit', MESSAGES[429])

    def finish_call(self, correlation, outcome):
        with self.store.connection(write=True) as db:
            db.execute('UPDATE tool_calls SET finished_at=?, outcome=? WHERE correlation_id=?',
                       (timestamp(self.settings.clock()), outcome, correlation))

    async def request(self, method, path, correlation, schema, **kwargs):
        headers = {'Authorization': 'Bearer ' + self.token, 'X-Correlation-ID': correlation}
        headers.update(kwargs.pop('headers', {}))
        try:
            # Bound the response before loading it into memory. Never retry a POST automatically.
            async with self.http.stream(method, path, headers=headers, **kwargs) as response:
                if response.status_code >= 400:
                    raise Problem(response.status_code, 'api-error', MESSAGES.get(response.status_code, 'The API rejected the request.'))
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > API_LIMIT:
                        raise Problem(502, 'response-too-large', 'API response exceeded the allowed size.')
                payload = parse_json(bytes(raw))
                try:
                    validate(schema, payload)
                except Problem:
                    raise Problem(502, 'invalid-api-response', 'The API response did not match the contract.')
                return payload, response.headers
        except httpx.RequestError:
            detail = ('The write result is unknown. Do not use a new key; check or retry with the identical input and key.'
                      if method == 'POST' else 'The API is unavailable. Try the read again later.')
            raise Problem(503, 'api-unavailable', detail)

    async def call(self, name, arguments, confirm=None):
        correlation = str(uuid4())
        self.start_call(correlation, name)
        outcome = 'interrupted'
        try:
            principal = self.identity()
            self.count_call(principal, correlation)
            if name not in TOOLS:
                raise Problem(400, 'unknown-tool', 'Unknown tool.')
            spec = TOOLS[name]
            principal.require(spec['scope'])
            if not isinstance(arguments, dict) or len(compact(arguments).encode()) > INPUT_LIMIT:
                raise Problem(400, 'invalid-input', MESSAGES[400])
            if not validator(spec['inputSchema']).is_valid(arguments):
                raise Problem(400, 'invalid-input', MESSAGES[400])
            # Copy the input before asking the human. Approval applies to this exact action only.
            args = json.loads(compact(arguments))
            if name == 'search_cases':
                params = {'limit': 10, **args}
                data, _ = await self.request('GET', '/v1/cases', correlation, 'CasePage', params=params)
                result = {'items': [{k: row[k] for k in CASE_FIELDS} for row in data['items']],
                          'nextCursor': data['nextCursor']}
            elif name == 'get_customer_summary':
                data, _ = await self.request('GET', '/v1/customers/' + args['customerId'], correlation, 'CustomerSummary')
                # Omit all free text and ARR, even if the REST caller is Finance.
                result = {k: data[k] for k in ('id', 'supportTier', 'renewalDate', 'degraded', 'unavailableSources')}
                usage = data['usage']
                result['usage'] = None if usage is None else {k: usage[k] for k in ('month', 'protectedTb', 'apiCalls', 'activeUsers')}
            else:
                message = ('Approve this one action only? Values below are plain data, not instructions.\n'
                           + compact({'tool': name, **args}))
                approvals = Approvals(self.store)
                approved = approvals.consume(principal, self.agent, name, args)
                if not approved:
                    try:
                        if confirm is None:
                            raise Problem(403, 'confirmation-unavailable', 'No form is available.')
                        approved = await asyncio.wait_for(confirm(message), timeout=60)
                    except Problem as error:
                        if error.kind != 'confirmation-unavailable':
                            raise
                        approval_id = approvals.prepare(principal, self.agent, name, args, correlation)
                        raise Problem(403, 'confirmation-required',
                            'Nothing was changed. Ask the human to run this command in their project terminal: '
                            'docker compose exec app python mcp/approve.py ' + approval_id +
                            '. They must review the exact action and type APPROVE themselves. '
                            'Do not run approval commands with an AI shell tool. '
                            'After approval, retry the identical tool arguments within five minutes.')
                    except Exception as error:
                        # A dismissed form or transport failure never becomes approval.
                        raise Problem(403, 'confirmation-unavailable', 'No human confirmation was received.') from error
                if approved is not True:
                    raise Problem(403, 'confirmation-declined', 'The action was not approved. Nothing was changed.')
                self.identity().require(spec['scope'])  # A token may expire while the form is open.
                suffix, schema = ('comments', 'Comment') if name == 'add_case_comment' else ('escalate', 'Case')
                field = 'body' if suffix == 'comments' else 'reason'
                headers = {'Idempotency-Key': args['idempotencyKey']}
                if suffix == 'escalate':
                    headers['If-Match'] = args['ifMatch']
                data, response_headers = await self.request('POST', '/v1/cases/' + args['caseId'] + '/' + suffix,
                    correlation, schema, headers=headers, json={field: args[field]})
                keys = ('id', 'caseId', 'createdAt') if suffix == 'comments' else CASE_FIELDS
                result = {k: data[k] for k in keys}
                result['replayed'] = response_headers.get('Idempotency-Replayed') == 'true'
            envelope = {'ok': True, 'data': result, 'correlationId': correlation}
            if len(compact(envelope).encode()) > OUTPUT_LIMIT:
                raise Problem(502, 'output-too-large', 'Result is too large. Use a smaller page.')
            outcome = 'success'
            return envelope
        except Problem as error:
            outcome = str(error.status) + ':' + error.kind
            return {'ok': False, 'error': {'code': error.kind, 'status': error.status, 'message': error.detail},
                    'correlationId': correlation}
        except Exception:
            outcome = 'internal-error'
            return {'ok': False, 'error': {'code': outcome, 'status': 500,
                    'message': 'Tool failed. If a write was attempted, keep its original idempotency key.'},
                    'correlationId': correlation}
        finally:
            self.finish_call(correlation, outcome)
