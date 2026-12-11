'''Offline passive-talent data adapter for G2 SDK M2 (schema v1 only).

Clones a verified stock donor row, rewrites values in place, and appends one row
per active talent content. Inputs are never mutated; no Pak or game process is
touched. Pending routes: UILayout, acquisition, runtimeEffects, persistence,
events, exclusivity, plus asset/UI/game diagnostics.
'''

from __future__ import annotations

import copy
import math
import re
import struct

from scripts.sdk_cooked_imports import texture_import

from .asset_namespace import asset_namespace
from .content_lock import ContentID
from .content_registry import REGISTRY_SCHEMA
from .character_data_adapter import _compile_enum
from .talent_unlocks import validate_unlock
from .weapon_extension_sdk import _sync_namemap
from .weapon_id_allocator import key, rows, value

NAMESPACE = 'G2ModSDK'
FLOAT32_MAX = 3.4028234663852886e38
PENDING_ROUTES = ('UILayout', 'acquisition', 'runtimeEffects', 'persistence',
                  'events', 'exclusivity', 'diagnostic:assets',
                  'diagnostic:ui', 'diagnostic:game')
_FIELDS = {'category', 'floor', 'maxLevel', 'cost', 'name', 'description',
           'gains', 'requires'}


class TalentAdapterError(ValueError):
    pass


def _int(raw, low, high):
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise TalentAdapterError('invalid integer')
    return raw


def _text(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise TalentAdapterError('invalid text')
    return raw


def _prop(row, field):
    for prop in row['Value']:
        if key(prop['Name']) == field:
            return prop
    raise TalentAdapterError('missing property ' + field)


def _detail(item):
    detail = item['detail']
    if not _FIELDS <= detail.keys() or detail.keys() - _FIELDS - {'unlock', 'icon'}:
        raise TalentAdapterError('detail fields')
    if 'unlock' in detail:
        validate_unlock(detail['unlock'])
    _text(detail['category'])
    _text(detail['name'])
    _text(detail['description'])
    _int(detail['floor'], 1, 10)
    _int(detail['maxLevel'], 1, 3)
    _int(detail['cost'], 1, 2 ** 31 - 1)
    if not isinstance(detail['gains'], dict):
        raise TalentAdapterError('gains')
    for label, amount in detail['gains'].items():
        if not isinstance(label, str) or not label or label == 's00_none':
            raise TalentAdapterError('gain label')
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise TalentAdapterError('gain type')
        if abs(amount) > FLOAT32_MAX:
            raise TalentAdapterError('gain range')
        if amount == 0 or not math.isfinite(amount):
            raise TalentAdapterError('gain value')
    requires = detail['requires']
    if requires is not None:
        if not isinstance(requires, dict) or set(requires) != {'id', 'level'}:
            raise TalentAdapterError('requires')
        if not isinstance(requires['id'], str) or requires['id'].isdigit():
            raise TalentAdapterError('requires id')
        _int(requires['level'], 1, 2 ** 31 - 1)
    return detail


def talent_icon_assets(registry):
    """Map explicitly declared icons to their original, owner-scoped Pak headers."""
    result = {}
    for cid, item in registry['contents'].items():
        if item['kind'] != 'talent' or 'icon' not in item['detail']:
            continue
        owner = item['provenance']['modId']
        scope = asset_namespace(owner)
        prefix = scope['unrealRoot'] + '/'
        path = item['detail']['icon']
        if not isinstance(path, str) or not path.startswith(prefix):
            raise TalentAdapterError(f'{cid}: talent icon must be in its owning Mod namespace')
        package, separator, name = path[len(prefix):].rpartition('.')
        if (not separator or not re.fullmatch(r'(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+', package)
                or name != package.rsplit('/', 1)[-1]):
            raise TalentAdapterError(f'{cid}: invalid talent icon object path')
        result[cid] = (path, f'{scope["pakRoot"]}/{package}.uasset', owner)
    return result


def verify_talent_icon(asset, path):
    name = path.rsplit('.', 1)[-1]
    entries = [entry for entry in asset['Exports'] if entry['ObjectName'] == name
               and entry['OuterIndex'] == 0]
    if len(entries) == 1:
        entry = entries[0]
        imports = asset['Imports']
        ref = entry['ClassIndex']
        if -len(imports) <= ref < 0 and 'RF_Public' in entry['ObjectFlags']:
            cls = imports[-ref - 1]
            outer = cls['OuterIndex']
            if (cls['ObjectName'] == 'Texture2D' and cls['ClassName'] == 'Class'
                    and -len(imports) <= outer < 0
                    and imports[-outer - 1]['ObjectName'] == '/Script/Engine'):
                return
    raise TalentAdapterError(f'{path}: expected a public native Texture2D export')


def _members(enum):
    numbers, shorts = {}, {}
    for entry in enum['Exports'][0]['Enum']['Names']:
        full = entry['Item1']
        number = entry['Item2']
        _int(number, -2 ** 31, 2 ** 31 - 1)
        numbers[full] = number
        shorts[full.rsplit('::', 1)[-1]] = full
    return numbers, shorts


def _display(enum, shorts):
    for prop in enum['Exports'][0]['Data']:
        if key(prop['Name']) != 'DisplayNameMap':
            continue
        labels = {}
        for pair in prop['Value']:
            full = shorts.get(pair[0]['Value'].rsplit('::', 1)[-1])
            if full is None:
                raise TalentAdapterError('unknown display member')
            text = pair[1]['CultureInvariantString']
            if full.endswith('_MAX') or not isinstance(text, str) or not text.strip():
                continue
            if text in labels:
                raise TalentAdapterError('duplicate display label')
            labels[text] = full
        return labels
    raise TalentAdapterError('missing DisplayNameMap')


def _validate(contents):
    ids = {cid for cid, item in contents.items() if item['kind'] == 'talent'}
    graph = {}
    for cid in sorted(ids):
        item = contents[cid]
        ContentID.parse(cid, owner=item['provenance']['modId'])
        requires = _detail(item)['requires']
        if requires is None:
            graph[cid] = ()
            continue
        ref = requires['id']
        if ref not in ids:
            raise TalentAdapterError('unknown prerequisite')
        if requires['level'] > _detail(contents[ref])['maxLevel']:
            raise TalentAdapterError('level exceeds prerequisite')
        graph[cid] = (ref,)
    state = {}

    def visit(node):
        state[node] = 1
        for child in graph[node]:
            if state.get(child) == 1:
                raise TalentAdapterError('prerequisite cycle')
            if child not in state:
                visit(child)
        state[node] = 2

    for cid in graph:
        if cid not in state:
            visit(cid)


def _stock(data):
    found = []
    for row in data:
        name = key(row['Name'])
        if not name.isascii() or not name.isdigit() or value(row, 'spill_type') != int(name):
            raise TalentAdapterError('stock talent row and spill_type disagree')
        found.append((int(name), row))
    found.sort(key=lambda item: item[0])
    return found


def _donor(stock, full):
    for _, row in stock:
        if _prop(row, 'spill_class')['EnumValue'] != full:
            continue
        if value(row, 'spell_have_script') is not False:
            continue
        if value(row, 'spell_only_script') is not False:
            continue
        if value(row, 'Is_team_spell?'):
            continue
        for pair in value(row, 'spell_gain_typevalue_per_LV'):
            amount = pair[1]['Value']
            if (isinstance(amount, (int, float)) and not isinstance(amount, bool)
                    and abs(amount) <= FLOAT32_MAX and math.isfinite(amount)):
                return row, pair
    raise TalentAdapterError('no verified donor')


def _fill(row, cid, rid, full, detail, template, labels, bindings):
    _prop(row, 'spill_class')['EnumValue'] = full
    _prop(row, 'spill_type')['Value'] = rid
    _prop(row, 'spill_floor')['Value'] = detail['floor']
    _prop(row, 'spell_max_Lv')['Value'] = detail['maxLevel']
    _prop(row, 'spell_need_point')['Value'] = detail['cost']
    requires = detail['requires']
    _prop(row, 'spell_need_spell_type')['Value'] = bindings[requires['id']] if requires else 0
    _prop(row, 'spell_need_spell_type_LV')['Value'] = requires['level'] if requires else 0
    for field, suffix, body in (
        ('spill_name', 'name', detail['name']),
        ('spell_text', 'description', detail['description']),
        ('spell_chat', 'chat', ''),
        ('spell_check', 'check', detail['name']),
        ('spell_text_2', 'secondary', ''),
    ):
        text = _prop(row, field)
        text['HistoryType'] = 'Base'
        text['CultureInvariantString'] = body
        text['Namespace'] = NAMESPACE
        text['Value'] = cid + '.' + suffix
    pairs = []
    for label in sorted(detail['gains']):
        member = labels.get(label)
        if member is None:
            raise TalentAdapterError('unknown gain ' + label)
        key_prop = copy.deepcopy(template[0])
        amount_prop = copy.deepcopy(template[1])
        key_prop['EnumValue'] = member
        amount = struct.unpack('<f', struct.pack('<f', detail['gains'][label]))[0]
        if not amount:
            raise TalentAdapterError('gain rounds to zero in the native FloatProperty')
        amount_prop['Value'] = amount
        pairs.append([key_prop, amount_prop])
    gain_map = _prop(row, 'spell_gain_typevalue_per_LV')
    gain_map['Value'] = pairs
    if not pairs:
        # A populated map can infer its tag types from entries. Match the retail
        # empty maps explicitly when a talent has only author-scripted effects.
        gain_map.update(KeyType='ByteProperty', ValueType='FloatProperty')


def _compile_tree_enum(registry, class_enum):
    trees = []
    slots = set()
    for cid, item in sorted(registry['contents'].items()):
        if item['kind'] != 'talent-tree':
            continue
        parsed = ContentID.parse(cid, owner=item['provenance']['modId'])
        detail = item['detail']
        if parsed.kind != 'talent-tree' or 'name' not in detail or set(detail) - {'name', 'unlock', 'conditions'}:
            raise TalentAdapterError('invalid talent tree registration')
        if 'unlock' in detail:
            validate_unlock(detail['unlock'])
        label = _text(detail['name'])
        slot = _int(item['slot'], 1, 249)
        if slot in slots:
            raise TalentAdapterError('duplicate talent tree slot')
        slots.add(slot)
        trees.append({'id': cid, 'label': label, 'slot': slot})
    if not trees:
        return copy.deepcopy(class_enum), {}

    names = class_enum['Exports'][0]['Enum']['Names']
    if [(entry['Item1'], entry['Item2']) for entry in names] != [
        *((f'spell_class_Enum::NewEnumerator{i}', i) for i in range(6)),
        ('spell_class_Enum::spell_class_MAX', 6),
    ]:
        raise TalentAdapterError('unexpected native skill class enum')
    return _compile_enum(class_enum, trees, max(slots))


def compile_talent_table(registry, table, class_enum, gain_enum, *, verified_icons=None):
    if registry.get('schema') != REGISTRY_SCHEMA:
        raise TalentAdapterError('schema')
    contents = registry['contents']
    _validate(contents)
    icons = {cid: path for cid, (path, _, _) in talent_icon_assets(registry).items()}
    if icons != (verified_icons or {}):
        raise TalentAdapterError('talent icon requires a verified owned Texture2D from build-mixed')
    stock = _stock(rows(table))
    if not stock:
        raise TalentAdapterError('stock rows')
    base = stock[-1][0]
    _, class_shorts = _members(class_enum)
    classes = _display(class_enum, class_shorts)
    class_ordinals = {entry['Item1']: entry['Item2'] for entry in class_enum['Exports'][0]['Enum']['Names']}
    stock_categories = {label: class_ordinals[member] for label, member in classes.items()
                        if 0 <= class_ordinals[member] <= 3}
    output_enum, trees = _compile_tree_enum(registry, class_enum)
    providers = {}
    for tree in trees:
        conditions = contents[tree]['detail'].get('conditions', {})
        if not isinstance(conditions, dict):
            raise TalentAdapterError('tree conditions must be an object')
        owner = ContentID.parse(tree).mod_id
        for ident, definition in conditions.items():
            validate_unlock({'type': 'custom', 'id': ident})
            if not ident.startswith(owner + ':condition/') or ident in providers:
                raise TalentAdapterError('custom talent condition has wrong owner or duplicate ID')
            providers[ident] = validate_unlock(definition)
    _, gain_shorts = _members(gain_enum)
    gains = _display(gain_enum, gain_shorts)
    ids = [cid for cid in sorted(contents) if contents[cid]['kind'] == 'talent']
    bindings = {}
    for cid in ids:
        slot = contents[cid]['slot']
        _int(slot, 1, 2 ** 31 - 1 - base)
        bindings[cid] = base + slot
    if len(set(bindings.values())) != len(bindings):
        raise TalentAdapterError('duplicate runtime id')
    out = copy.deepcopy(table)
    out_data = rows(out)
    unlock_rules = {}
    for cid in ids:
        detail = _detail(contents[cid])
        category = detail['category']
        if category in trees:
            full = trees[category]['member']
            donor_class = classes['02_battle']
            conditions = [d['unlock'] for d in (contents[category]['detail'], detail) if 'unlock' in d]
            if conditions:
                rule = conditions[0] if len(conditions) == 1 else {'type': 'all', 'conditions': conditions}
                unlock_rules[bindings[cid]] = validate_unlock(rule)
        else:
            if 'unlock' in detail:
                raise TalentAdapterError('custom unlock requires an independent talent tree')
            full = classes.get(category)
            if full is None:
                reason = 'unknown talent tree' if ':talent-tree/' in category else 'unknown category'
                raise TalentAdapterError(reason)
            donor_class = full
        donor, template = _donor(stock, donor_class)
        row = copy.deepcopy(donor)
        row['Name'] = str(bindings[cid])
        _fill(row, cid, bindings[cid], full, detail, template, gains, bindings)
        if cid in icons:
            ref = texture_import(out, icons[cid])
            _prop(row, 'spell_icon')['Value'] = ref
            dependencies = out['Exports'][0]['CreateBeforeSerializationDependencies']
            if ref not in dependencies:
                dependencies.append(ref)
        out_data.append(row)
    _sync_namemap(out)
    return {'table': out, 'bindings': bindings, 'classEnum': output_enum,
            'treeBindings': trees, 'stockCategories': stock_categories,
            'icons': {bindings[cid]: path for cid, path in icons.items()},
            'unlockRules': unlock_rules, 'conditionProviders': providers,
            'pendingRoutes': PENDING_ROUTES}
