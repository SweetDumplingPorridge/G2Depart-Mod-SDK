'''pytest coverage for the cooked weapon picker scroll wrapper.'''

from __future__ import annotations

from copy import deepcopy

import pytest

from scripts.sdk_cooked_weapon_scroll import verify_picker_scroll, wrap_picker


CONTENT_ID = 88
CANVAS_ID = 196
TREE_ID = 483
OUTER_SLOT_ID = 188
STOCK_ROW_COUNT = 6
EXPORT_COUNT = 483
ROW_BASE = 300
SLOT_BASE = 400


def _prop(name, value):
    return {'Name': name, 'Value': value}


def _data_property(export, name):
    matches = [item for item in export.get('Data', []) if item.get('Name') == name]
    assert len(matches) == 1, (export.get('ObjectName'), name)
    return matches[0]


def _data_value(export, name):
    return _data_property(export, name)['Value']


def _import(name, outer, class_name, class_package):
    return {
        '$type': 'UAssetAPI.Import, UAssetAPI',
        'ObjectName': name,
        'OuterIndex': outer,
        'ClassName': class_name,
        'ClassPackage': class_package,
        'PackageName': None,
        'bImportOptional': False,
    }


def _empty_export(index):
    return {
        'ObjectName': f'Filler_{index}',
        'OuterIndex': 0,
        'ClassIndex': -1,
        'TemplateIndex': -6,
        'Data': [],
        'CreateBeforeCreateDependencies': [],
        'CreateBeforeSerializationDependencies': [],
        'SerializationBeforeSerializationDependencies': [],
        'SerializationBeforeCreateDependencies': [],
    }


def _imports():
    return [
        _import('WidgetBlueprintGeneratedClass', 0, 'Class', '/Script/CoreUObject'),
        _import('VerticalBox', -1, 'Class', '/Script/UMG'),
        _import('CanvasPanel', -2, 'Class', '/Script/UMG'),
        _import('CanvasPanelSlot', -3, 'Class', '/Script/UMG'),
        _import('VerticalBoxSlot', -4, 'Class', '/Script/UMG'),
        _import('WidgetTree', -5, 'Class', '/Script/UMG'),
        _import('TextBlock', -6, 'Class', '/Script/UMG'),
        _import('Image', -7, 'Class', '/Script/UMG'),
        _import('Button', -8, 'Class', '/Script/UMG'),
        _import('SizeBox', -9, 'Class', '/Script/UMG'),
    ]


def _names():
    return [
        'WidgetTree', 'CanvasPanel_196', 'CanvasPanelSlot_1', 'VerticalBox_88',
        'Slots', 'Slot', 'Parent', 'Content', 'LayoutData', 'Anchors',
        'Offsets', 'Minimum', 'Maximum', 'Left', 'Top', 'Right', 'Bottom',
        'Alignment', 'bIsVariable', 'RootWidget', 'Widget', 'Class',
        '/Script/UMG', '/Script/CoreUObject',
    ]


def make_picker_asset(row_count=STOCK_ROW_COUNT):
    exports = [_empty_export(index) for index in range(1, EXPORT_COUNT + 1)]
    depends = [[] for _ in range(EXPORT_COUNT)]
    names = _names()
    slot_ids = []
    for offset in range(row_count):
        row_id = ROW_BASE + offset
        slot_id = SLOT_BASE + offset
        slot_ids.append(slot_id)
        row = exports[row_id - 1]
        row.update(
            ObjectName=f'WeaponRow_{offset}',
            OuterIndex=TREE_ID,
            Data=[_prop('Slot', slot_id)],
            CreateBeforeCreateDependencies=[TREE_ID],
            CreateBeforeSerializationDependencies=[slot_id],
            SerializationBeforeSerializationDependencies=[],
            SerializationBeforeCreateDependencies=[-1, -6],
        )
        slot = exports[slot_id - 1]
        slot.update(
            ObjectName=f'VerticalBoxSlot_{offset}',
            OuterIndex=CONTENT_ID,
            Data=[_prop('Parent', CONTENT_ID), _prop('Content', row_id)],
            CreateBeforeCreateDependencies=[CONTENT_ID],
            CreateBeforeSerializationDependencies=[row_id],
            SerializationBeforeSerializationDependencies=[],
            SerializationBeforeCreateDependencies=[-4, -8],
        )
        names.extend((row['ObjectName'], slot['ObjectName']))
    content = exports[CONTENT_ID - 1]
    content.update(
        ObjectName='VerticalBox_88',
        OuterIndex=TREE_ID,
        ClassIndex=-2,
        TemplateIndex=-7,
        Data=[
            _prop('Slots', [{'Value': slot_id} for slot_id in slot_ids]),
            _prop('Slot', OUTER_SLOT_ID),
            _prop('bIsVariable', True),
        ],
        CreateBeforeCreateDependencies=[TREE_ID],
        CreateBeforeSerializationDependencies=[OUTER_SLOT_ID],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-2, -7],
    )
    canvas = exports[CANVAS_ID - 1]
    canvas.update(
        ObjectName='CanvasPanel_196',
        OuterIndex=TREE_ID,
        ClassIndex=-3,
        TemplateIndex=-8,
        Data=[_prop('Slots', [{'Value': OUTER_SLOT_ID}])],
        CreateBeforeCreateDependencies=[TREE_ID],
        CreateBeforeSerializationDependencies=[OUTER_SLOT_ID],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-3, -8],
    )
    outer = exports[OUTER_SLOT_ID - 1]
    outer.update(
        ObjectName='CanvasPanelSlot_1',
        OuterIndex=CANVAS_ID,
        ClassIndex=-4,
        TemplateIndex=-9,
        Data=[
            _prop('Parent', CANVAS_ID),
            _prop('Content', CONTENT_ID),
            _prop('LayoutData', [
                _prop('Anchors', [
                    _prop('Minimum', {'X': 0.0, 'Y': 0.0}),
                    _prop('Maximum', {'X': 1.0, 'Y': 1.0}),
                ]),
                _prop('Offsets', [
                    _prop('Left', 0.0),
                    _prop('Top', 0.0),
                    _prop('Right', 1700.0),
                    _prop('Bottom', 640.0),
                ]),
            ]),
        ],
        CreateBeforeCreateDependencies=[CANVAS_ID],
        CreateBeforeSerializationDependencies=[CONTENT_ID],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-4, -9],
    )
    tree = exports[TREE_ID - 1]
    tree.update(
        ObjectName='WidgetTree',
        OuterIndex=0,
        ClassIndex=-6,
        TemplateIndex=-10,
        Data=[_prop('RootWidget', CANVAS_ID)],
        CreateBeforeCreateDependencies=[],
        CreateBeforeSerializationDependencies=[CANVAS_ID],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-6, -10],
    )
    names.extend((
        content['ObjectName'],
        canvas['ObjectName'],
        outer['ObjectName'],
        tree['ObjectName'],
    ))
    return {
        'NameMap': list(dict.fromkeys(names)),
        'Imports': _imports(),
        'Exports': exports,
        'DependsMap': depends,
    }


def make_donor():
    exports = [_empty_export(index) for index in range(1, 132)]
    imports = [
        _import(f'DonorImport_{index}', 0, 'Widget', '/Script/UMG')
        for index in range(1, 301)
    ]
    box = exports[127]
    box.update(
        ObjectName='ScrollBox_quest_cunos',
        OuterIndex=0,
        ClassIndex=-55,
        TemplateIndex=-246,
        Data=[
            _prop('Slots', [{'Value': 131}]),
            _prop('Slot', 0),
            {
                '$type': 'UAssetAPI.PropertyTypes.Objects.BytePropertyData, UAssetAPI',
                'Name': 'Alignment',
                'ByteType': 'FName',
                'EnumType': 'EHorizontalAlignment',
                'EnumValue': 'HAlign_Fill',
            },
        ],
        CreateBeforeCreateDependencies=[],
        CreateBeforeSerializationDependencies=[],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-55, -246],
    )
    slot = exports[130]
    slot.update(
        ObjectName='ScrollBoxSlot_0',
        OuterIndex=128,
        ClassIndex=-56,
        TemplateIndex=-247,
        Data=[_prop('Parent', 128), _prop('Content', 0)],
        CreateBeforeCreateDependencies=[128],
        CreateBeforeSerializationDependencies=[0],
        SerializationBeforeSerializationDependencies=[],
        SerializationBeforeCreateDependencies=[-56, -247],
    )
    return {
        'NameMap': [
            'ScrollBox_quest_cunos',
            'ScrollBoxSlot_0',
            'Slots',
            'Slot',
            'Parent',
            'Content',
            'Alignment',
        ],
        'Imports': imports,
        'Exports': exports,
        'DependsMap': [[] for _ in range(131)],
    }



@pytest.mark.parametrize('count', [5, 6, 7, 11, 48])
def test_only_overflow_scrolls(count):
    asset = make_picker_asset(count)
    donor = make_donor()
    before = deepcopy(asset)
    wrap_picker(asset, donor, STOCK_ROW_COUNT)
    verify_picker_scroll(asset, STOCK_ROW_COUNT)
    assert donor == make_donor()
    if count <= STOCK_ROW_COUNT:
        assert asset == before
        return
    assert len(asset['Exports']) == EXPORT_COUNT + 2
    assert _data_value(asset['Exports'][OUTER_SLOT_ID-1], 'LayoutData') == _data_value(
        before['Exports'][OUTER_SLOT_ID-1], 'LayoutData')
    assert _data_value(asset['Exports'][CONTENT_ID-1], 'Slots') == _data_value(
        before['Exports'][CONTENT_ID-1], 'Slots')
    with pytest.raises(ValueError):
        wrap_picker(asset, donor, STOCK_ROW_COUNT)


@pytest.mark.parametrize('damage', ['content', 'slot', 'dependency', 'orientation', 'rows'])
def test_readback_rejects_broken_links(damage):
    asset = make_picker_asset(11)
    wrap_picker(asset, make_donor(), STOCK_ROW_COUNT)
    exports = asset['Exports']
    if damage == 'content':
        _data_property(exports[-1], 'Content')['Value'] = TREE_ID
    elif damage == 'slot':
        _data_property(exports[CONTENT_ID-1], 'Slot')['Value'] = OUTER_SLOT_ID
    elif damage == 'dependency':
        exports[-2]['CreateBeforeSerializationDependencies'] = []
    elif damage == 'orientation':
        _data_property(exports[-2], 'Orientation')['EnumValue'] = 'Orient_Horizontal'
    else:
        _data_value(exports[CONTENT_ID-1], 'Slots').pop()
    with pytest.raises(ValueError):
        verify_picker_scroll(asset, STOCK_ROW_COUNT)
