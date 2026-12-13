'''Offline appearance-authoring audit for SDK registry records.

This module is read-only. It inspects registry declarations and makes no
claims about cooked or runtime presentation.
'''

from collections.abc import Mapping

__all__ = ['audit_visuals']

_APPEARANCE_FIELDS = frozenset((
    'meshVariants',
    'portrait',
    'animationClass',
    'idleAnimation',
    'appearance',
    'displayMesh',
    'equippedMesh',
    'equippedMeshComponent',
))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _contents(registry):
    if not isinstance(registry, Mapping):
        return ()
    contents = registry.get('contents')
    if not isinstance(contents, Mapping):
        return ()
    return contents.items()


def _detail(record):
    if not isinstance(record, Mapping):
        return None
    detail = record.get('detail')
    return detail if isinstance(detail, Mapping) else None


def _has_author_appearance(detail):
    return any(field in detail for field in _APPEARANCE_FIELDS)


def _finding(code, content_id, field, message):
    return {
        'code': code,
        'contentId': content_id,
        'field': field,
        'message': message,
    }


def _body_findings(content_id, detail):
    variants = detail.get('meshVariants')
    if not isinstance(variants, (list, tuple)) or not variants:
        return [_finding(
            'MISSING_BODY', content_id, 'meshVariants',
            'Character authors no body mesh variant.',
        )]
    findings = []
    for index, variant in enumerate(variants):
        if not isinstance(variant, Mapping) or not _text(variant.get('body')):
            findings.append(_finding(
                'MISSING_BODY', content_id, 'meshVariants[%d].body' % index,
                'Character mesh variant %d authors no body mesh.' % index,
            ))
    return findings


def _animation_findings(content_id, detail):
    if _text(detail.get('animationClass')):
        return []
    if _text(detail.get('idleAnimation')):
        return [_finding(
            'SINGLE_IDLE_PREVIEW', content_id, 'animationClass',
            'Character authors only an idle animation preview. No combat animation class is authored.',
        )]
    return [_finding(
        'NO_COMBAT_ANIMATION_CLASS', content_id, 'animationClass',
        'Character authors no combat animation class.',
    )]


def _character_findings(content_id, detail):
    findings = _body_findings(content_id, detail)
    findings.extend(_animation_findings(content_id, detail))
    if not _text(detail.get('portrait')):
        findings.append(_finding(
            'MISSING_PORTRAIT', content_id, 'portrait',
            'Character authors no portrait texture.',
        ))
    return findings


def _weapon_findings(content_id, detail):
    appearance = detail.get('appearance')
    if not isinstance(appearance, Mapping) or not _text(appearance.get('mesh')):
        return [_finding(
            'MISSING_DISPLAY_MESH', content_id, 'appearance.mesh',
            'Weapon authors no display mesh.',
        )]
    return []


def _attachment_findings(content_id, detail):
    if _text(detail.get('equippedMesh')):
        return []
    return [_finding(
        'MISSING_EQUIPPED_MESH', content_id, 'equippedMesh',
        'Attachment authors no equipped mesh.',
    )]


def audit_visuals(registry):
    '''Return a sorted JSON-ready list of appearance omissions.

    Records without any author appearance field are ignored so stock or
    donor-derived entries do not produce false positives.
    '''
    findings = []
    for raw_id, record in _contents(registry):
        detail = _detail(record)
        if detail is None or not _has_author_appearance(detail):
            continue
        content_id = raw_id if isinstance(raw_id, str) else str(raw_id)
        kind = record.get('kind')
        if kind == 'character':
            findings.extend(_character_findings(content_id, detail))
        elif kind == 'weapon':
            findings.extend(_weapon_findings(content_id, detail))
        elif kind == 'attachment':
            findings.extend(_attachment_findings(content_id, detail))
    findings.sort(key=lambda item: (item['contentId'], item['code'], item['field']))
    return findings


def inspect_mesh(cid, field, path, kind, asset, export, resolve):
    from .rigcheck import _sample_skeleton
    if kind not in ('StaticMesh', 'SkeletalMesh'):
        return
    if any(item.get('ObjectName') == 'WorldGridMaterial' for item in asset['Imports']):
        yield _finding('GRID_MATERIAL_IMPORT', cid, field, 'Check Cooked material slots for engine grid fallback.')
    if kind != 'SkeletalMesh' or not field.endswith('.body'):
        return
    if not any(item.get('ClassName', '').startswith('Material') for item in asset['Imports']):
        yield _finding('NO_MATERIAL_IMPORT', cid, field, 'Check mesh material slots or external overrides.')
    reference = _sample_skeleton(path, kind, asset, export)
    skeleton = resolve(reference) if reference else None
    names = [item.get('NameMap') for item in (asset, skeleton or {})]
    if any(not group for group in names):
        yield _finding('EQUIPMENT_SOCKET_UNKNOWN', cid, field, 'Check Weapon and the active equipment attachment socket on the rig.')
    else:
        known = {name.casefold() for group in names for name in group}
        if 'weapon' not in known:
            yield _finding('MISSING_WEAPON_NAME', cid, field, 'Neither body nor skeleton names Weapon. Check attachment socket.')
        if 's_gun_01' not in known:
            yield _finding('MISSING_PRIMARY_SOCKET_NAME', cid, field,
                           'Neither body nor skeleton names S_gun_01. Check the selected primary equipment route.')
