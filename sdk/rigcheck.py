'''Read-only rig checks for cooked UAssetAPI JSON samples.'''

_SKELETON_FIELDS = {
    'SkeletalMesh': 'Skeleton',
    'AnimSequence': 'Skeleton',
    'AnimMontage': 'Skeleton',
    'AnimBlueprintGeneratedClass': 'TargetSkeleton',
}


def _sample_skeleton(path, kind, asset, export):
    # Only the selected export's direct reference is evidence. Assets may
    # import other skeletons for unrelated objects.
    refs = [p.get('Value') for p in export.get('Data') or ()
            if isinstance(p, dict) and p.get('Name') == _SKELETON_FIELDS[kind]]
    if len(refs) != 1 or type(refs[0]) is not int:
        return None
    ref = refs[0]
    imports = asset['Imports']
    if -len(imports) <= ref < 0:
        item = imports[-ref - 1]
        outer = item.get('OuterIndex')
        if item.get('ClassName') != 'Skeleton' or type(outer) is not int or not -len(imports) <= outer < 0:
            return None
        parent = imports[-outer - 1]
        if parent.get('ClassName') != 'Package' or parent.get('OuterIndex') != 0:
            return None
        package = parent.get('ObjectName')
    elif 0 < ref <= len(asset['Exports']):
        item = asset['Exports'][ref - 1]
        cls = item.get('ClassIndex')
        if item.get('OuterIndex') != 0 or type(cls) is not int or not -len(imports) <= cls < 0:
            return None
        klass = imports[-cls - 1]
        if klass.get('ClassName') != 'Class' or klass.get('ObjectName') != 'Skeleton':
            return None
        package = path.rsplit('.', 1)[0]
    else:
        return None
    name = item.get('ObjectName')
    if not isinstance(package, str) or not package.startswith('/') or not isinstance(name, str) or not name:
        return None
    return f'{package}.{name}'


def check_rigs(samples):
    '''Return rig status for each animated cid without mutating any sample.'''
    groups = {}
    for cid, field, path, kind, asset, export in samples:
        if field not in ('animationClass', 'idleAnimation') and not field.endswith('.body') and not field.startswith('actionMontages.'):
            continue
        reference = _sample_skeleton(path, kind, asset, export)
        groups.setdefault(cid, []).append((field, kind, reference))

    result = {}
    for cid, entries in groups.items():
        animated = [entry for entry in entries if entry[0] in ('animationClass', 'idleAnimation')
                    or entry[0].startswith('actionMontages.')]
        if not animated:
            continue
        fields = {}
        for field, _field_kind, reference in entries:
            fields[field] = reference
        bodies = [
            (field, reference)
            for field, field_kind, reference in entries
            if field.endswith('.body')
        ]
        for body_field, body_reference in bodies:
            if body_reference is None:
                continue
            for anim_field, _anim_kind, anim_reference in animated:
                if anim_reference is None:
                    continue
                if body_reference.casefold() != anim_reference.casefold():
                    raise ValueError(
                        'rig mismatch for cid %r: %s -> %s != %s -> %s'
                        % (cid, body_field, body_reference, anim_field, anim_reference)
                    )
        if any(field.startswith('actionMontages.') for field in fields) and (not bodies or not all(fields.values())):
            raise ValueError(f'{cid}: unresolved actionMontages skeleton')
        complete = bool(bodies) and all(fields.values())
        result[cid] = {'status': 'MATCH' if complete else 'UNKNOWN', 'fields': fields}
    return result
