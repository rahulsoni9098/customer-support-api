"""Signed demo access tokens. Account grants and scopes are checked on every call."""
import time
from dataclasses import dataclass

import jwt

from .contract import Problem

ISSUER = 'https://identity.example.com/demo'
AUDIENCE = 'customer-support-api'
ALL_ACCOUNTS = ['ACC-007', 'ACC-008', 'ACC-009', 'ACC-010']
ROLES = {
    'support': (['customers:read', 'cases:read', 'cases:comment'], ALL_ACCOUNTS),
    'finance': (['customers:read', 'cases:read', 'finance:read'], ALL_ACCOUNTS),
    'lead': (['customers:read', 'cases:read', 'cases:comment', 'cases:escalate'], ALL_ACCOUNTS),
    'restricted': (['customers:read', 'cases:read', 'cases:comment', 'cases:escalate'], ['ACC-007']),
    'case-reader': (['cases:read'], ALL_ACCOUNTS),
}


@dataclass(frozen=True)
class Principal:
    subject: str
    client: str
    scopes: frozenset
    accounts: frozenset

    def require(self, scope):
        if scope not in self.scopes:
            raise Problem(403, 'forbidden', 'Missing required scope: ' + scope + '.')


def mint(settings, role='support', **overrides):
    scopes, accounts = ROLES[role]
    now = int(time.time())
    payload = {'iss': ISSUER, 'aud': AUDIENCE, 'sub': role + '-demo', 'client_id': 'local-demo',
               'iat': now, 'nbf': now, 'exp': now + 3600, 'token_use': 'access',
               'scope': ' '.join(scopes), 'accounts': accounts}
    payload.update(overrides)
    return jwt.encode(payload, settings.jwt_secret, algorithm='HS256', headers={'typ': 'at+jwt'})


def authenticate(request, settings):
    authorization = request.headers.get('authorization', '')
    try:
        scheme, token = authorization.split(' ', 1)
        if scheme.lower() != 'bearer' or not token or len(token) > 8192:
            raise ValueError()
        claims = jwt.decode(token, settings.jwt_secret, algorithms=['HS256'], issuer=ISSUER,
                            audience=AUDIENCE, options={'require': ['exp','nbf','iat','sub','client_id','scope','accounts','token_use']})
        if claims['token_use'] != 'access' or jwt.get_unverified_header(token).get('typ') != 'at+jwt':
            raise ValueError()
        if not all(isinstance(claims[k], str) and 0 < len(claims[k]) <= 128 for k in ['sub','client_id']):
            raise ValueError()
        if not isinstance(claims['scope'], str) or not isinstance(claims['accounts'], list) or not all(isinstance(x,str) for x in claims['accounts']):
            raise ValueError()
        return Principal(claims['sub'], claims['client_id'], frozenset(claims['scope'].split()), frozenset(claims['accounts']))
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        challenge = 'Bearer realm="customer-support-api"'
        if authorization:
            challenge += ', error="invalid_token"'
        raise Problem(401, 'unauthorized', 'A valid access token is required.', {'WWW-Authenticate': challenge})
