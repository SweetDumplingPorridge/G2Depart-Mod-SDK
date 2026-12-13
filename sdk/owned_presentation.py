"""Owner-scoped Cooked assets used by public appearance declarations."""

from collections import defaultdict
import re

from .asset_namespace import asset_namespace


PACKAGE = re.compile(r'(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+')


def owned_object_requests(requests):
    for (owner, cid, field), (path, kind) in requests.items():
        namespace = asset_namespace(owner)
        prefix = namespace['unrealRoot'] + '/'
        if not isinstance(path, str) or not path.startswith(prefix):
            raise ValueError(f'{cid}: {field} must be in its owner namespace')
        package, dot, export = path[len(prefix):].rpartition('.')
        suffix = '_C' if kind in {'AnimBlueprintGeneratedClass', 'BlueprintGeneratedClass'} else ''
        if not dot or not PACKAGE.fullmatch(package) or export != package.rsplit('/', 1)[-1] + suffix:
            raise ValueError(f'{cid}: {field} must be a canonical {kind} object path')
        yield cid, field, path, kind, namespace['pakRoot'] + '/' + package + '.uasset', owner


def verify_public_export(asset, path, kind):
    name = path.rsplit('.', 1)[-1]
    imports = asset['Imports']
    exports = [e for e in asset['Exports'] if e['ObjectName'] == name and e['OuterIndex'] == 0]
    if len(exports) == 1 and 'RF_Public' in exports[0]['ObjectFlags']:
        ref = exports[0]['ClassIndex']
        if -len(imports) <= ref < 0:
            cls = imports[-ref - 1]
            outer = cls['OuterIndex']
            package = '/Script/HairStrandsCore' if kind == 'GroomAsset' else '/Script/Engine'
            if (cls['ClassName'] == 'Class' and cls['ObjectName'] == kind
                    and -len(imports) <= outer < 0
                    and imports[-outer - 1]['ClassName'] == 'Package'
                    and imports[-outer - 1]['ObjectName'] == package):
                return exports[0]
    raise ValueError(f'{path}: expected a public Cooked {kind}')


def verify_owned_objects(requests, owned, decode, *, rig_report=None, visual_warnings=None, anchors=None, arm_sockets=None):
    verified, decoded = defaultdict(set), {}
    samples = []
    arm_rigs = {}
    for cid, field, path, kind, header, owner in owned_object_requests(requests):
        sidecar = header.removesuffix('.uasset') + '.uexp'
        if any(member not in owned or owned[member][2] != owner for member in (header, sidecar)):
            raise ValueError(f'{cid}: {field} requires a cooked {kind} in its owning Mod')
        if header not in decoded:
            decoded[header] = decode(owned[header][0], header, owner)
        export = verify_public_export(decoded[header], path, kind)
        if visual_warnings is not None or (anchors and cid in anchors) or field.startswith('firstPersonArms.'):
            from .visual_audit import inspect_mesh

            def skeleton_asset(reference):
                package = reference.rsplit('.', 1)[0]
                if not package.startswith('/Game/'):
                    return None
                member = 'G2_depart/Content/' + package[6:] + '.uasset'
                if any(m not in owned or owned[m][2] != owner
                       for m in (member, member[:-7] + '.uexp')):
                    return None
                if member not in decoded:
                    decoded[member] = decode(owned[member][0], member, owner)
                verify_public_export(decoded[member], reference, 'Skeleton')
                return decoded[member]

            if field.startswith('firstPersonArms.'):
                from .rigcheck import _sample_skeleton
                ref = _sample_skeleton(path, kind, decoded[header], export)
                if not ref or skeleton_asset(ref) is None:
                    raise ValueError(f'{cid}: {field} requires a verified owned Skeleton')
                if field == 'firstPersonArms.mesh' and arm_sockets and cid in arm_sockets:
                    names = {n.casefold() for obj in (decoded[header], skeleton_asset(ref))
                             for n in obj.get('NameMap', [])}
                    if arm_sockets[cid].casefold() not in names:
                        raise ValueError(f'{cid}: cannot resolve firstPersonArms.equipmentSocket')
                if arm_rigs.setdefault(cid, ref) != ref:
                    raise ValueError(f'{cid}: firstPersonArms rig mismatch')
            if anchors and cid in anchors and field.endswith('.body'):
                from .rigcheck import _sample_skeleton
                reference = _sample_skeleton(path, kind, decoded[header], export)
                skeleton = skeleton_asset(reference) if reference else None
                names = [name for asset in (decoded[header], skeleton or {}) for name in asset.get('NameMap', [])]
                if not any(name.casefold() == anchors[cid].casefold() for name in names):
                    raise ValueError(f'{cid}: {field} cannot resolve firstPersonAnchor {anchors[cid]}')
            if visual_warnings is not None:
                visual_warnings.extend(inspect_mesh(cid, field, path, kind, decoded[header], export, skeleton_asset))
        if rig_report is not None:
            samples.append((cid, field, path, kind, decoded[header], export))
        verified[cid].add(path)
    if samples:
        from .rigcheck import check_rigs
        rig_report.update(check_rigs(samples))
    return dict(verified)
