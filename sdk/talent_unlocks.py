"""Declarative unlock conditions shared by talent presenters and learning adapters."""
from __future__ import annotations

import re

from .content_lock import ContentID
from .platform_sdk import validate_mod_id


_NAME = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
_MAP = re.compile(r'[A-Za-z0-9_]{1,80}')
_MAX_DEPTH = 8
_MAX_NODES = 64


def validate_unlock(rule):
    """Return a normalized rule, rejecting unknown shapes and oversized trees."""
    nodes = 0

    def visit(node, depth):
        nonlocal nodes
        nodes += 1
        if depth > _MAX_DEPTH or nodes > _MAX_NODES:
            raise ValueError('talent unlock expression exceeds its size limit')
        if not isinstance(node, dict):
            raise ValueError('talent unlock condition must be an object')
        kind = node.get('type')
        if kind in ('all', 'any'):
            children = node.get('conditions')
            if set(node) != {'type', 'conditions'} or not isinstance(children, list) or not children:
                raise ValueError(f'{kind} requires a non-empty conditions list')
            return {'type': kind, 'conditions': [visit(child, depth + 1) for child in children]}
        if kind in ('story-milestone', 'quest-complete'):
            quest = node.get('quest')
            if set(node) == {'type', 'quest'}:
                if type(quest) is int and 0 < quest <= 2**31 - 1:
                    return {'type': kind, 'quest': quest}
                if kind == 'quest-complete' and isinstance(quest, str):
                    if ContentID.parse(quest).kind == 'daily-quest':
                        return {'type': kind, 'quest': quest}
            raise ValueError(f'invalid quest reference for {kind}')
        if kind == 'achievement-unlocked':
            index = node.get('index')
            if set(node) == {'type', 'index'} and type(index) is int and 0 <= index <= 2**31 - 1:
                return {'type': kind, 'index': index}
            raise ValueError('invalid native achievement index')
        if kind == 'map-is':
            name = node.get('name')
            if set(node) == {'type', 'name'} and isinstance(name, str) and _MAP.fullmatch(name):
                return {'type': kind, 'name': name}
            raise ValueError('map-is requires a short level name')
        if kind == 'custom':
            ident = node.get('id')
            if set(node) == {'type', 'id'} and isinstance(ident, str):
                owner, separator, name = ident.partition(':condition/')
                if separator and _NAME.fullmatch(name):
                    validate_mod_id(owner)
                    return {'type': kind, 'id': ident}
            raise ValueError('custom condition requires modId:condition/name')
        raise ValueError(f'unknown talent unlock condition: {kind!r}')

    return visit(rule, 1)


def bind_unlock_conditions(rule, providers):
    """Expand declared Mod predicates into conditions supported by the host."""
    nodes = 0

    def bind(node, stack, depth):
        nonlocal nodes
        nodes += 1
        if depth > _MAX_DEPTH or nodes > _MAX_NODES:
            raise ValueError('bound talent unlock condition exceeds its size limit')
        kind = node['type']
        if kind == 'custom':
            ident = node['id']
            if ident in stack:
                raise ValueError(f'custom talent condition cycle: {ident}')
            if ident not in providers:
                raise ValueError(f'unregistered custom talent condition: {ident}')
            return bind(validate_unlock(providers[ident]), (*stack, ident), depth + 1)
        if kind in ('all', 'any'):
            return {'type': kind, 'conditions': [bind(child, stack, depth + 1) for child in node['conditions']]}
        return node

    return bind(validate_unlock(rule), (), 1)


def evaluate_unlock(rule, resolve):
    """Return True, False or None, where only True permits native learning.

    Resolve each leaf against the selected world and role snapshot. Return None
    for unavailable providers or unknown IDs. A definite true branch can satisfy
    an any group even when another branch is unavailable.
    """
    def evaluate(node):
        kind = node['type']
        if kind not in ('all', 'any'):
            result = resolve(node)
            if result is not None and type(result) is not bool:
                raise ValueError('talent unlock provider must return bool or None')
            return result

        decisive = kind == 'any'
        unknown = False
        for child in node['conditions']:
            result = evaluate(child)
            if result is decisive:
                return decisive
            unknown |= result is None
        return None if unknown else not decisive

    return evaluate(validate_unlock(rule))
