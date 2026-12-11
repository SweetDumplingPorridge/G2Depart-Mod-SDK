'''Offline content-registry compiler for the G2 mod SDK.'''

from __future__ import annotations

import copy
import json

from .content_lock import ContentID, allocate
from .platform_sdk import canonical_json, resolve_profile, sha256_text

REGISTRY_SCHEMA = 'g2.content-registry.v1'

__all__ = ('REGISTRY_SCHEMA', 'RegistryError', 'compile_registry')


class RegistryError(ValueError):
    '''A resolution plan cannot be compiled into a registry.'''


def compile_registry(descriptors, limits, *, profile=None, previous=None):
    '''Compile the canonical ``g2.content-registry.v1`` document.'''
    plan = resolve_profile(descriptors, profile)
    if plan.requires_acknowledgement:
        raise RegistryError('resolution requires acknowledgement before content is registered')

    records = []
    for raw in plan.registrations:
        detail = raw['detail']
        if not isinstance(detail, dict):
            raise RegistryError('registration %r detail must be a JSON object' % (raw['id'],))
        normalized_detail = json.loads(canonical_json(detail))
        if normalized_detail != detail:
            raise RegistryError('registration %r detail is not strict JSON' % (raw['id'],))
        provenance = raw['provenance']
        parsed = ContentID.parse(raw['id'], owner=provenance['modId'])
        if raw['kind'] != parsed.kind:
            raise RegistryError('registration %r declares kind %r, content id is %r' % (raw['id'], raw['kind'], parsed.kind))
        records.append({'id': str(parsed), 'kind': raw['kind'], 'detail': normalized_detail, 'provenance': provenance})

    records.sort(key=lambda record: record['id'])

    content_lock = allocate([record['id'] for record in records], limits, previous)

    contents = {}
    for record in records:
        contents[record['id']] = {
            'kind': record['kind'],
            'slot': content_lock['slots'][record['id']],
            'detail': record['detail'],
            'provenance': copy.deepcopy(record['provenance']),
        }

    registry = {
        'schema': REGISTRY_SCHEMA,
        'resolution': copy.deepcopy(plan.lock),
        'contentLock': copy.deepcopy(content_lock),
        'contents': contents,
    }
    registry['fingerprint'] = sha256_text(canonical_json(registry))
    return registry
