"""Extend the measured v1.0.52 player and companion mesh dispatch functions."""
from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass

from r7_merged_cooked_common import function_export
import r71_ammo_shoot_bytecode as D
from r7_heavy_dualammo_common import vm_size
from sdk.character_data_adapter import primary_hair_transform

FUNC = 'A0_update_character_mesh'

# Binding domain: added character ordinals and asset rows.
MIN_ORD, MAX_ORD, MIN_ROW = 6, 254, 19

# Measured instruction widths, identical in both proven layouts.
ENUM_TEST_SIZE, ENUM_JUMP_SIZE = 31, 14
STYLE_TEST_SIZE, STYLE_JUMP_SIZE = 34, 14
JUMP_SIZE = 5
STYLE_COUNT = 3
PAIR = ENUM_TEST_SIZE + ENUM_JUMP_SIZE            # 45 byte ordinal pair
STYLE_STRIDE = STYLE_TEST_SIZE + STYLE_JUMP_SIZE  # 48 byte style pair
IDENTITY = {'translation': (0, 0, 0), 'rotation': (0, 0, 0), 'scale': (1, 1, 1)}

# Stock text templates for the two dispatch comparisons.
ENUM_TEXT = 'NotEqual_ByteByte(player_charaeter_type, %d)'
STYLE_TEXT = 'NotEqual_IntInt(cloth_number_loco, %d)'


@dataclass(frozen=True)
class Layout:
    '''One measured stock layout of A0_update_character_mesh.'''

    export_name: str                            # ObjectName at the one-based OuterIndex
    nodes: int                                  # rendered stock nodes
    size: int                                   # stock bytecode size
    enum_index: int                             # first stock ordinal test
    enum_address: int                           # its address
    default_index: int                          # stock default EX_Jump
    default_address: int                        # its address
    style_index: int                            # first stock style test
    style_address: int                          # its address
    return_index: int                           # stock EX_Return
    return_address: int                         # its address and stock goto
    end_index: int                              # stock EX_EndOfScript
    end_address: int                            # its address
    row_indices: tuple[int, int, int, int]      # four measured row donors
    row_sizes: tuple[int, int, int, int]        # their measured widths
    body_table: str                             # stock body asset table FName
    hair_table: str                             # stock hair asset table FName

    @property
    def stock_ordinals(self) -> int:
        '''Ordinal comparisons already present in the stock function.'''
        return (self.default_index - self.enum_index) // 2

    @property
    def row_markers(self) -> tuple[str, str, str, str]:
        '''Measured leading text of the four stock row donors.'''
        return (
            'A0_get_asset_table("%s", 0,' % self.body_table,
            'Mesh.SetSkeletalMesh(',
            'A0_get_asset_table("%s", 1,' % self.hair_table,
            'attach_hair.SetSkeletalMesh(',
        )


LAYOUTS: tuple[Layout, ...] = (
    Layout(
        export_name='Player_BP_Child_C',
        nodes=1164,
        size=51720,
        enum_index=16,
        enum_address=519,
        default_index=28,
        default_address=789,
        style_index=38,
        style_address=1305,
        return_index=1162,
        return_address=51717,
        end_index=1163,
        end_address=51719,
        row_indices=(876, 877, 879, 880),
        row_sizes=(47, 46, 47, 46),
        body_table='1',
        hair_table='1',
    ),
    Layout(
        export_name='Player_BP_AI_friend_C',
        nodes=1407,
        size=59387,
        enum_index=6,
        enum_address=159,
        default_index=18,
        default_address=429,
        style_index=28,
        style_address=945,
        return_index=1405,
        return_address=59384,
        end_index=1406,
        end_address=59386,
        row_indices=(1043, 1044, 687, 688),
        row_sizes=(47, 46, 47, 46),
        body_table='1',
        hair_table='18',
    ),
)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _check(bindings):
    if not isinstance(bindings, Mapping) or any(not isinstance(k, int) or isinstance(k, bool) for k in bindings):
        raise ValueError('bindings must map integers to rows')
    seen, out = set(), {}
    for ordinal in sorted(bindings):
        rows = bindings[ordinal]
        if not MIN_ORD <= ordinal <= MAX_ORD or not isinstance(rows, (tuple, list)) or len(rows) != 3:
            raise ValueError('ordinal %r needs a valid ordinal and three rows' % (ordinal,))
        for row in rows:
            if not isinstance(row, str) or not (row.isascii() and row.isdigit()) or row != str(int(row)) or int(row) < MIN_ROW:
                raise ValueError('row must be canonical decimal >= 19: %r' % (row,))
            if row in seen:
                raise ValueError('row overlap: %r' % (row,))
            seen.add(row)
        out[ordinal] = tuple(rows)
    return out


def _add_names(asset, rows):
    names = asset.get('NameMap')
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError('asset has no NameMap list of strings')
    known = set(names)
    names.extend(row for row in rows if row not in known)


def _resolve_layout(asset, function):
    '''Pick the single measured layout named by the function's one-based OuterIndex.'''
    exports = asset.get('Exports')
    if not isinstance(exports, list) or not exports:
        raise ValueError('asset has no Exports list')
    outer = function.get('OuterIndex')
    if not isinstance(outer, int) or isinstance(outer, bool):
        raise ValueError('function OuterIndex must be an integer Export index')
    if not 1 <= outer <= len(exports):
        raise ValueError('function OuterIndex out of range: %r' % (outer,))
    export = exports[outer - 1]
    name = export.get('ObjectName') if isinstance(export, Mapping) else None
    if not isinstance(name, str):
        raise ValueError('outer export has no ObjectName: %r' % (outer,))
    matches = [layout for layout in LAYOUTS if layout.export_name == name]
    if len(matches) != 1:
        raise ValueError('unknown or ambiguous layout for export %r' % (name,))
    return matches[0]


def _check_stock(layout, info):
    '''Reject an asset whose stock function is not the measured layout.'''
    by = info['nodes']
    _need(info['size'] == layout.size and len(by) == layout.nodes,
          'stock function size changed: %r' % (layout.export_name,))
    stock = layout.stock_ordinals
    _need(stock > 0 and layout.default_index == layout.enum_index + 2 * stock
          and layout.default_address == layout.enum_address + PAIR * stock,
          'stock ordinal dispatch shape changed: %r' % (layout.export_name,))
    for ordinal in range(stock):
        test, jump = by[layout.enum_index + 2 * ordinal:layout.enum_index + 2 + 2 * ordinal]
        _need(test['address'] == layout.enum_address + ordinal * PAIR
              and test['size'] == ENUM_TEST_SIZE and test['kind'] == 'EX_LetBool'
              and test['text'].endswith(ENUM_TEXT % ordinal)
              and jump['kind'] == 'EX_JumpIfNot' and jump['size'] == ENUM_JUMP_SIZE,
              'stock ordinal dispatch changed: %r' % (layout.export_name,))
    default = by[layout.default_index]
    _need(default['address'] == layout.default_address and default['size'] == JUMP_SIZE
          and default['kind'] == 'EX_Jump'
          and default['text'] == 'goto %d' % layout.return_address,
          'stock default return changed: %r' % (layout.export_name,))
    ret, end = by[layout.return_index], by[layout.end_index]
    _need(layout.end_address > layout.return_address
          and ret['address'] == layout.return_address
          and ret['size'] == layout.end_address - layout.return_address
          and ret['kind'] == 'EX_Return',
          'stock return changed: %r' % (layout.export_name,))
    _need(end['address'] == layout.end_address and end['kind'] == 'EX_EndOfScript'
          and end['size'] == layout.size - layout.end_address,
          'stock end of script changed: %r' % (layout.export_name,))
    for style in range(STYLE_COUNT):
        test, jump = by[layout.style_index + 2 * style:layout.style_index + 2 + 2 * style]
        _need(test['address'] == layout.style_address + style * STYLE_STRIDE
              and test['size'] == STYLE_TEST_SIZE
              and test['text'].endswith(STYLE_TEXT % (style + 1))
              and jump['size'] == STYLE_JUMP_SIZE and jump['kind'] == 'EX_JumpIfNot',
              'stock style donor changed: %r' % (layout.export_name,))
    for index, size, marker in zip(layout.row_indices, layout.row_sizes, layout.row_markers):
        _need(by[index]['size'] == size and by[index]['text'].startswith(marker),
              'stock mesh donor changed: %r' % (layout.export_name,))


def _hair_component_ops(layout, code, nodes):
    if layout.export_name == 'Player_BP_Child_C':
        transform, apply, disable_sim, clear_physics, disable_collision, visibility = (881, 882, 883, 884, 885, 365)
    else:
        transform, apply, disable_sim, clear_physics, disable_collision, visibility = (1047, 1048, 57, 58, 59, 436)
    indices = (transform, apply, disable_sim, clear_physics, disable_collision, visibility)
    markers = ('MakeTransform(', 'attach_hair.K2_SetRelativeTransform(', 'attach_hair.SetSimulatePhysics(false)',
               'attach_hair.SetPhysicsAsset(none, false)', 'attach_hair.SetCollisionEnabled(0)',
               'attach_hair.SetVisibility(false, false)')
    _need(all(marker in nodes[i]['text'] for i, marker in zip(indices, markers)), 'primary hair donor changed')
    return [copy.deepcopy(code[i]) for i in indices]


def _fit_hair(donors, transform):
    ops = copy.deepcopy(donors)
    fit = IDENTITY if transform is None else transform
    for term, key, components in zip(ops[0]['Expression']['Parameters'], ('translation', 'rotation', 'scale'),
                                      (('X', 'Y', 'Z'), ('Pitch', 'Yaw', 'Roll'), ('X', 'Y', 'Z'))):
        term['Value'].update(zip(components, (float(value) if value else '+0' for value in fit[key])))
    if transform is not None:
        flag = ops[-1]['ContextExpression']['Parameters'][0]
        flag['$type'] = flag['$type'].replace('EX_False', 'EX_True')
    return ops


def extend_character_mesh_dispatch(asset, bindings: dict[int, tuple[str, str, str]], *, hair_transforms=None) -> dict:
    '''Return a deep copied asset with the character mesh dispatch extended.'''
    normalized = _check(bindings)
    rows = {row for styles in normalized.values() for row in styles}
    if hair_transforms is None:
        hair_transforms = {row: IDENTITY for row in rows}
    _need(isinstance(hair_transforms, Mapping) and set(hair_transforms) <= rows,
          'primary hair transforms must match registered rows')
    hair_transforms = {row: primary_hair_transform(transform) for row, transform in hair_transforms.items()}
    result = copy.deepcopy(asset)
    ordinals = sorted(normalized)
    _add_names(result, [row for ordinal in ordinals for row in normalized[ordinal]])
    function = function_export(result, FUNC)
    layout = _resolve_layout(result, function)
    info = D.decode(result, function)
    _check_stock(layout, info)
    code = function['ScriptBytecode']
    donor_indices = (layout.enum_index, layout.enum_index + 1, layout.default_index)
    donor_indices += tuple(range(layout.style_index, layout.style_index + 2 * STYLE_COUNT))
    donor_indices += tuple(layout.row_indices)
    donors = {index: copy.deepcopy(code[index]) for index in donor_indices}
    hair = _hair_component_ops(layout, code, info['nodes'])
    count = len(ordinals)
    rows_offset = STYLE_COUNT * STYLE_STRIDE + JUMP_SIZE
    row_set_size = sum(layout.row_sizes) + sum(vm_size(op, result) for op in hair) + JUMP_SIZE
    role_size = rows_offset + STYLE_COUNT * row_set_size
    role_nodes = 2 * STYLE_COUNT + 1 + STYLE_COUNT * (len(layout.row_indices) + len(hair) + 1)
    first, second = PAIR * count, role_size * count
    return_address = layout.return_address + first
    role_start = layout.end_address + first
    row_loaders = (layout.row_indices[0], layout.row_indices[2])
    D.relocate(function, layout.default_address, first)
    D.relocate(function, role_start, second)
    code = function['ScriptBytecode']
    enum_nodes = []
    for offset, ordinal in enumerate(ordinals):
        cmp_node = copy.deepcopy(donors[layout.enum_index])
        jmp_node = copy.deepcopy(donors[layout.enum_index + 1])
        cmp_node['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        jmp_node['CodeOffset'] = role_start + offset * role_size
        enum_nodes.extend((cmp_node, jmp_node))
    code[layout.default_index:layout.default_index] = enum_nodes
    blocks = []
    for offset, ordinal in enumerate(ordinals):
        base = role_start + offset * role_size
        row_base = base + rows_offset
        for style in range(STYLE_COUNT):
            blocks.append(copy.deepcopy(donors[layout.style_index + 2 * style]))
            jump = copy.deepcopy(donors[layout.style_index + 2 * style + 1])
            jump['CodeOffset'] = row_base + style * row_set_size
            blocks.append(jump)
        fallback = copy.deepcopy(donors[layout.default_index])
        fallback['CodeOffset'] = row_base
        blocks.append(fallback)
        for row in normalized[ordinal]:
            for index in layout.row_indices:
                node = copy.deepcopy(donors[index])
                if index in row_loaders:
                    node['Parameters'][0]['Value'] = row
                blocks.append(node)
            blocks.extend(_fit_hair(hair, hair_transforms.get(row)))
            jump = copy.deepcopy(donors[layout.default_index])
            jump['CodeOffset'] = return_address
            blocks.append(jump)
    _need(len(blocks) == role_nodes * count, 'role block size changed')
    insert_at = layout.end_index + 2 * count
    code[insert_at:insert_at] = blocks
    final = D.decode(result, function)
    _need(final['size'] == layout.size + first + second, 'final size changed')
    _need(len(final['nodes']) == layout.nodes + (2 + role_nodes) * count,
          'final shape changed')
    edges = final['edges']
    for offset in range(count):
        source = layout.default_address + offset * PAIR + ENUM_TEST_SIZE
        base = role_start + offset * role_size
        _need(('ifnot', base) in edges[source], 'enum edge changed')
        for style in range(STYLE_COUNT):
            row_base = base + rows_offset + style * row_set_size
            _need(('ifnot', row_base) in edges[base + style * STYLE_STRIDE + STYLE_TEST_SIZE],
                  'style edge changed')
            _need(('goto', return_address) in edges[row_base + row_set_size - JUMP_SIZE],
                  'row edge changed')
        _need(('goto', base + rows_offset) in edges[base + rows_offset - JUMP_SIZE],
              'fallback edge changed')
    return result
