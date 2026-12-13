"""Bake explicit owner-scoped slot defaults into the emitted mesh, never the input Pak."""

from .owned_presentation import owned_object_requests, verify_public_export
from scripts.sdk_mesh_slots import bind, slots


def collect_materials(contents):
    """Separate shared appearance metadata from the individual native adapters."""
    declarations = {}
    for cid, item in contents.items():
        detail = item['detail']
        if 'meshMaterials' not in detail:
            continue
        rule = detail.pop('meshMaterials')
        if not isinstance(rule, dict) or not rule:
            raise ValueError(f'{cid}: meshMaterials requires a nonempty mesh map')
        declarations[cid] = rule
    return declarations


def _targets(item):
    detail = item['detail']
    if item['kind'] == 'weapon':
        appearance = detail.get('appearance', {})
        yield appearance.get('mesh'), appearance.get('meshType', 'StaticMesh')
    if item['kind'] == 'attachment':
        for field in ('displayMesh', 'equippedMesh'):
            yield detail.get(field), 'StaticMesh'
    if item['kind'] == 'character':
        yield detail.get('firstPersonArms', {}).get('mesh'), 'SkeletalMesh'
        for variant in detail.get('meshVariants', []):
            yield variant.get('body'), 'SkeletalMesh'


def prepare_materials(contents, declarations, owned, decode):
    plans, decoded = {}, {}

    def resolve(owner, cid, path, kinds):
        request = {(owner, cid, 'meshMaterials'): (path, kinds[0])}
        _, _, _, _, member, _ = next(owned_object_requests(request))
        for suffix in ('.uasset', '.uexp'):
            part = member[:-7] + suffix
            if part not in owned or owned[part][2] != owner:
                raise ValueError(f'{cid}: missing owned meshMaterials asset {path}')
        if member not in decoded:
            decoded[member] = decode(owned[member][0], member, owner)
        asset = decoded[member]
        for kind in kinds:
            try:
                export = verify_public_export(asset, path, kind)
            except ValueError:
                continue
            return member, asset, export, kind
        raise ValueError(f'{cid}: expected {kinds} for {path}')

    for cid, mapping in declarations.items():
        item = contents[cid]
        owner = item['provenance']['modId']
        targets = dict(_targets(item))
        for mesh, overrides in mapping.items():
            if mesh not in targets or not isinstance(overrides, dict) or not overrides:
                raise ValueError(f'{cid}: meshMaterials needs a registered mesh and named slots')
            member, asset, export, kind = resolve(owner, cid, mesh, (targets[mesh],))
            plan = plans.setdefault(member, {'mesh': mesh, 'kind': kind, 'materials': {}})
            for name, path in overrides.items():
                if not isinstance(name, str) or not name.strip():
                    raise ValueError(f'{cid}: missing slot name')
                *_, cls = resolve(owner, cid, path, ('Material', 'MaterialInstanceConstant'))
                if plan['materials'].setdefault(name, (path, cls)) != (path, cls):
                    raise ValueError(f'{cid}: conflicting defaults for {mesh} slot {name}')
    for member, plan in plans.items():
        asset = decoded[member]
        export = verify_public_export(asset, plan['mesh'], plan['kind'])
        bind(asset, export, plan['kind'], plan['materials'])
        verify_materials(asset, plan)
    return {m: decoded[m] for m in plans}, plans


def verify_materials(asset, plan):
    export = verify_public_export(asset, plan['mesh'], plan['kind'])
    refs = slots(asset, export, plan['kind'])
    imports = asset['Imports']
    for name, (path, kind) in plan['materials'].items():
        ref = refs.get(name, 0)
        if not -len(imports) <= ref < 0 or ref not in export['CreateBeforeSerializationDependencies']:
            raise ValueError(f'{name}: missing material dependency')
        obj = imports[-ref - 1]
        outer = obj['OuterIndex']
        if not -len(imports) <= outer < 0:
            raise ValueError(f'{name}: missing material package')
        package = imports[-outer - 1]
        if (obj['ClassName'] != kind or package['ClassName'] != 'Package'
                or package['ObjectName'] + '.' + obj['ObjectName'] != path):
            raise ValueError(f'{name}: incorrect material reference')
