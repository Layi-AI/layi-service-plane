# SPDX-License-Identifier: LGPL-3.0-or-later
"""Resolve one operator-attested customer binding. Never accept browser input."""
import json
import re

_SCOPE = {'database', 'application', 'company', 'binding'}
_FIELDS = _SCOPE | {'customer', 'origin', 'verified', 'evidence', 'expires'}
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')
_ORIGIN = re.compile(r'https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}')


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate binding field')
    return result


def resolve(raw, scope, now):
    if not isinstance(raw, str) or not raw or len(raw) > 2048 or scope.keys() != _SCOPE:
        return None
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.keys() != _FIELDS or data['verified'] is not True:
        return None
    if type(data['expires']) is not int or data['expires'] <= now:
        return None
    if any(data[key] != value for key, value in scope.items()):
        return None
    for key in _SCOPE | {'customer', 'evidence'}:
        if not isinstance(data[key], str) or not _UUID.fullmatch(data[key]):
            return None
    origin = data['origin']
    if not isinstance(origin, str) or len(origin) > 261 or not _ORIGIN.fullmatch(origin):
        return None
    return f"{origin}/portal/advertising?customer={data['customer']}"
