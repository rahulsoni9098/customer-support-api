"""Signed pagination bookmarks. They cannot be reused for another caller or query."""
import base64
import hashlib
import hmac
import json

from .contract import Problem


def encode_part(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def binding(principal, filters):
    raw=json.dumps([principal.subject,principal.client,sorted(principal.accounts),filters],sort_keys=True,separators=(',',':')).encode()
    return hashlib.sha256(raw).hexdigest()


def make_cursor(settings, principal, filters, row):
    raw=json.dumps({'binding':binding(principal,filters),'position':[row['openedAt'],row['id']],
                    'expires':settings.clock().timestamp()+900},separators=(',',':')).encode()
    signature=hmac.new(settings.cursor_secret.encode(),raw,hashlib.sha256).digest()
    return encode_part(raw)+'.'+encode_part(signature)


def read_cursor(settings, principal, filters, cursor):
    try:
        payload, signature=cursor.split('.')
        raw=base64.b64decode(payload+'='*(-len(payload)%4),altchars=b'-_',validate=True)
        supplied=base64.b64decode(signature+'='*(-len(signature)%4),altchars=b'-_',validate=True)
        expected=hmac.new(settings.cursor_secret.encode(),raw,hashlib.sha256).digest()
        if encode_part(raw)!=payload or encode_part(supplied)!=signature or not hmac.compare_digest(expected,supplied):
            raise ValueError()
        parsed=json.loads(raw)
        if parsed['binding']!=binding(principal,filters) or parsed['expires']<=settings.clock().timestamp():
            raise ValueError()
        position=parsed['position']
        if not isinstance(position,list) or len(position)!=2 or not all(isinstance(v,str) for v in position):
            raise ValueError()
        return tuple(position)
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise Problem(400,'invalid-cursor','Cursor is invalid, expired, or does not match this request.')
