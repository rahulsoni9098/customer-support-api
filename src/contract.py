"""Validate against the supplied contract, not a second set of hand-written models."""
import json
from uuid import UUID

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from .config import ROOT

SPEC = yaml.safe_load((ROOT / 'openapi.yaml').read_text())
REGISTRY = Registry().with_resource('urn:platform-contract', Resource.from_contents(SPEC, default_specification=DRAFT202012))


class Problem(Exception):
    def __init__(self, status, kind, detail, headers=None):
        self.status, self.kind, self.detail = status, kind, detail
        self.headers = headers or {}
        super().__init__(kind)

    def body(self, correlation):
        return {'type': 'urn:problem:' + self.kind, 'title': self.kind.replace('-', ' ').capitalize(),
                'status': self.status, 'detail': self.detail, 'instance': 'urn:uuid:' + correlation,
                'correlationId': correlation}


def resolve(value):
    while '$ref' in value:
        result = SPEC
        for part in value['$ref'][2:].split('/'):
            result = result[part]
        value = result
    return value


def validator(shape):
    # A local registry resolves every reference without fetching external URLs.
    def absolute(value):
        if isinstance(value, dict):
            return {k: ('urn:platform-contract' + v if k == '$ref' and v.startswith('#') else absolute(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [absolute(v) for v in value]
        return value
    return Draft202012Validator(absolute(shape), registry=REGISTRY, format_checker=FormatChecker())


def valid(name, value):
    shape = {'$ref': 'urn:platform-contract#/components/schemas/' + name}
    return not list(Draft202012Validator(shape, registry=REGISTRY, format_checker=FormatChecker()).iter_errors(value))


def validate(name, value):
    if not valid(name, value):
        # Never echo submitted comment text in validation errors.
        raise Problem(400, 'validation-error', 'Invalid ' + name + ' value.')


def uuid_text(value):
    try:
        return str(UUID(value)) == value.lower()
    except (ValueError, AttributeError, TypeError):
        return False


def parse_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Repeated field')
            result[key] = value
        return result
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Non-finite number')))
    except (ValueError, UnicodeError, RecursionError):
        raise Problem(400, 'validation-error', 'Send valid JSON without repeated fields.')


async def body_bytes(request):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
        raise Problem(415, 'unsupported-media-type', 'Use Content-Type application/json.')
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 16384:
            raise Problem(413, 'payload-too-large', 'Request body exceeds 16 KiB.')
    return bytes(data)


def query_values(request, search=False):
    pairs = request.query_params.multi_items()
    if len(pairs) != len({key for key, _ in pairs}):
        raise Problem(400, 'validation-error', 'Repeated query parameters are not allowed.')
    allowed = {p['name']: p for p in SPEC['paths']['/v1/cases']['get']['parameters'] if 'name' in p and p['in'] == 'query'} if search else {}
    values = dict(pairs)
    if set(values) - set(allowed):
        raise Problem(400, 'validation-error', 'Unknown query parameter.')
    for key, value in list(values.items()):
        shape = allowed[key]['schema']
        if shape.get('type') == 'integer':
            if len(value)>4 or not value.isascii() or not value.isdecimal():
                raise Problem(400, 'validation-error', 'Limit must be an integer.')
            values[key] = int(value)
        if list(validator(shape).iter_errors(values[key])):
            raise Problem(400, 'validation-error', 'Invalid query parameter: ' + key + '.')
    if search:
        values.setdefault('sort', 'openedAt')
        values.setdefault('limit', 20)
        if values.get('renewalFrom', '') > values.get('renewalTo', '9999-12-31'):
            raise Problem(400, 'validation-error', 'renewalFrom must not be after renewalTo.')
    return values
