"""Add the native save management controls to the stock title WidgetTree."""

from copy import deepcopy
import struct

from r7_merged_cooked_common import walk
from r72_research_dropdown_widget import add_names, append_export, prop, remap_import


def _index(asset, name, *, outer=None):
    matches = [i for i, node in enumerate(asset["Exports"], 1)
               if node["ObjectName"] == name and (outer is None or node["OuterIndex"] == outer)]
    if len(matches) != 1:
        raise ValueError(f"expected one stock title export named {name}: {matches}")
    return matches[0]


def _field(export, name):
    matches = [node for node in export["Data"] if node["Name"] == name]
    if len(matches) != 1:
        raise ValueError(f"expected one {export['ObjectName']}.{name}")
    return matches[0]


def _set_visibility(asset, export, value):
    enum_value = f"ESlateVisibility::{value}"
    previous = next((p for p in export["Data"] if p["Name"] == "Visibility"), None)
    if previous is None:
        previous = deepcopy(_field(asset["Exports"][_index(asset, "Border_BG") - 1], "Visibility"))
        export["Data"].append(previous)
    previous["Value"] = enum_value
    add_names(asset, ("Visibility", "ESlateVisibility", enum_value))


def _set_text(export, value, key, *, prototype=None):
    if prototype is not None:
        export["Data"].append(deepcopy(_field(prototype, "Text")))
    text = _field(export, "Text")
    text.update(CultureInvariantString=value, Namespace="G2SaveInfrastructure", Value=key)


def _float(value):
    # Match UAssetAPI's binary32 and signed-zero JSON representation.
    return struct.unpack("<f", struct.pack("<f", value))[0] if value else "+0"


def _set_font(export, size, brightness):
    fields = _field(export, "Font")["Value"]
    existing = next((node for node in fields if node["Name"] == "Size"), None)
    if existing is None:
        fields.append(prop("Int", "Size", size))
    else:
        existing["Value"] = size
    color = _field(export, "ColorAndOpacity")["Value"][0]["Value"][0]["Value"]
    color.update(dict.fromkeys(("R", "G", "B"), _float(brightness)))


def _use_modal_brush(asset, widget, modal, stock):
    for name in ("Background", "BrushColor"):
        style = deepcopy(_field(stock, name))
        for node in walk(style):
            add_names(asset, (node[key] for key in ("Name", "StructType", "EnumType", "EnumValue") if node.get(key)))
            if node.get("Name") == "ResourceObject":
                resource = remap_import(asset, modal, node["Value"])
                node["Value"] = resource
                if resource not in widget["CreateBeforeSerializationDependencies"]:
                    widget["CreateBeforeSerializationDependencies"].append(resource)
        widget["Data"] = [field for field in widget["Data"] if field["Name"] != name]
        widget["Data"].append(style)


def _use_title_button_brush(button, stock, slate_color):
    brush = deepcopy(_field(stock, "Background"))
    tint = dict(deepcopy(slate_color), Name="TintColor")
    tint["Value"][0]["Value"][0]["Value"] = deepcopy(_field(stock, "BrushColor")["Value"][0]["Value"])
    tint["Value"][0]["Value"][0]["Value"]["A"] = 1.0
    brush["Value"].append(tint)
    resource = next(field["Value"] for field in brush["Value"] if field["Name"] == "ResourceObject")
    dependencies = button["CreateBeforeSerializationDependencies"]
    if resource not in dependencies:
        dependencies.append(resource)
    style = _field(button, "WidgetStyle")["Value"]
    for state in style:
        if state["Name"] in ("Hovered", "Pressed"):
            state["Value"] = deepcopy(brush["Value"])


def add_save_slot_widgets(asset, modal):
    """Modify a decoded stock title asset, returning native widget export indices.

    Manage visibility through SavePanel and the action rows so button labels
    and click targets move together. Event bindings are owned by the menu VM.
    """
    exports = asset["Exports"]
    tree = _index(asset, "WidgetTree")
    title = exports[_index(asset, "UI_main_menu_start_001_C") - 1]
    background_parent = _index(asset, "CanvasPanel_buttom")
    main_buttons = _index(asset, "CanvasPanel_buttom_child")
    if _field(title, "WidgetTree")["Value"] != tree or len(asset["DependsMap"]) != len(exports):
        raise ValueError("title WidgetTree or dependency table differs from stock")
    source_canvas = exports[main_buttons - 1]
    center_slot = exports[_field(source_canvas, "Slot")["Value"] - 1]
    new_group = exports[_index(asset, "CanvasPanel_new_game") - 1]
    top_left_slot = exports[_field(new_group, "Slot")["Value"] - 1]
    new_button = exports[_index(asset, "Button_new_game") - 1]
    combo = exports[_index(asset, "ComboBoxString_language") - 1]
    chinese = exports[_index(asset, "Text_new_game_CN") - 1]
    english = exports[_index(asset, "Text_new_game_EN") - 1]
    menu_info = exports[_index(asset, "TextBlock_menu_info") - 1]
    title_brush = exports[_index(asset, "Border_BG_new_game_01") - 1]
    native_fields = {node["Name"]: node for node in title["LoadedProperties"]}
    indices = {}

    def add_widget(name, prototype, parent, layout, *, field=None, centered=False, z=0):
        if name in indices or name in asset["NameMap"]:
            raise ValueError(f"duplicate save UI widget {name}")
        widget = deepcopy(prototype)
        slot = deepcopy(center_slot if centered else top_left_slot)
        widget_idx = len(exports) + 1
        slot_idx = widget_idx + 1
        widget.update(ObjectName=name, OuterIndex=tree)
        widget["CreateBeforeCreateDependencies"] = [tree]
        widget["CreateBeforeSerializationDependencies"] = [
            k for k in widget["CreateBeforeSerializationDependencies"] if k < 0
        ] + [slot_idx]
        _field(widget, "Slot")["Value"] = slot_idx
        children = next((p for p in widget["Data"] if p["Name"] == "Slots"), None)
        if children is not None:
            children["Value"] = []
        if field:
            variable = next((p for p in widget["Data"] if p["Name"] == "bIsVariable"), None)
            if variable is None:
                widget["Data"].append(prop("Bool", "bIsVariable", True))
            else:
                variable["Value"] = True
            descriptor = deepcopy(native_fields[field])
            if descriptor["PropertyClass"] != widget["ClassIndex"]:
                raise ValueError(f"invalid class property donor for {name}")
            title["LoadedProperties"].append(dict(descriptor, Name=name))
        slot.update(ObjectName=name + "Slot", OuterIndex=parent)
        slot["CreateBeforeCreateDependencies"] = [parent]
        slot["CreateBeforeSerializationDependencies"] = [widget_idx]
        _field(slot, "Parent")["Value"] = parent
        _field(slot, "Content")["Value"] = widget_idx
        offsets = next(f for f in _field(slot, "LayoutData")["Value"] if f["Name"] == "Offsets")
        components = {f["Name"]: f for f in offsets["Value"]}
        offsets["Value"] = [dict(components[label] if label in components else prop("Float", label, value),
                                 Value=_float(value))
                            for label, value in zip(("Left", "Top", "Right", "Bottom"), layout)]
        if z:
            slot["Data"].append(prop("Int", "ZOrder", z))
        append_export(asset, widget)
        append_export(asset, slot)
        expected = exports[parent - 1]
        slots = _field(expected, "Slots")["Value"]
        index_name = str(len(slots))
        add_names(asset, (index_name, "ZOrder", "bIsVariable"))
        slots.append(prop("Object", index_name, slot_idx))
        expected["CreateBeforeSerializationDependencies"].append(slot_idx)
        indices[name] = widget_idx
        return widget, widget_idx

    save_panel, panel = add_widget("G2Infra_SavePanel", source_canvas, background_parent,
                                  (0.0, 0.0, 688.0, 408.0), field="CanvasPanel_buttom_child", centered=True, z=20)
    _set_visibility(asset, save_panel, "Collapsed")
    border = exports[_index(asset, "Border_BG_option_02") - 1]
    for name, donor, layout in (
        ("PanelBackground", "Border_5", (0.0, 0.0, 688.0, 408.0)),
        ("PanelTopRule", "Border_7", (0.0, 0.0, 688.0, 2.0)),
        ("PanelBottomRule", "Border_8", (0.0, 406.0, 688.0, 2.0)),
    ):
        decoration, _ = add_widget("G2Infra_" + name, border, panel, layout)
        _use_modal_brush(asset, decoration, modal, modal["Exports"][_index(modal, donor) - 1])
        _set_visibility(asset, decoration, "HitTestInvisible")
    save_list, _ = add_widget("G2Infra_SaveList", combo, panel, (36.0, 32.0, 616.0, 52.0),
                              field="ComboBoxString_language", z=2)
    save_list["Data"].append(prop("Float", "MaxListHeight", 350.0))
    status, _ = add_widget("G2Infra_Status", menu_info, panel, (38.0, 88.0, 610.0, 30.0),
                           field="TextBlock_menu_info", z=1)
    _set_text(status, "", "SaveStatus", prototype=chinese)
    _set_visibility(asset, status, "HitTestInvisible")
    preview, _ = add_widget("G2Infra_Preview", menu_info, panel, (38.0, 122.0, 610.0, 108.0),
                            field="TextBlock_menu_info", z=1)
    _set_text(preview, "", "SavePreview", prototype=chinese)
    _set_font(preview, 16, 0.95)
    _field(preview, "Justification")["EnumValue"] = "ETextJustify::Left"
    _set_visibility(asset, preview, "HitTestInvisible")
    hint, _ = add_widget("G2Infra_Hint", menu_info, panel, (38.0, 287.0, 610.0, 28.0),
                         field="TextBlock_menu_info", z=1)
    _set_text(hint, "", "SaveActionHint", prototype=chinese)
    _set_visibility(asset, hint, "HitTestInvisible")
    add_names(asset, ("MaxListHeight", "Size", "TintColor", "ETextJustify::Left"))

    actions = (
        ("Continue", "继续游戏", 36.0, 232.0, 188.0),
        ("NewGame", "开始新游戏", 36.0, 232.0, 188.0),
        ("Backup", "备份存档", 250.0, 232.0, 188.0),
        ("Recycle", "移到回收站", 464.0, 232.0, 188.0),
        ("Back", "返回", 36.0, 320.0, 148.0),
    )
    for action, label, x, y, width in actions:
        name = f"G2Infra_{action}"
        row, row_idx = add_widget(name + "Row", source_canvas, panel, (x, y, width, 52.0),
                                  field="CanvasPanel_buttom_child")
        _set_visibility(asset, row, "SelfHitTestInvisible" if action == "Back" else "Collapsed")
        button, _ = add_widget(name, new_button, row_idx, (0.0, 0.0, width, 52.0), field="Button_new_game", z=1)
        _use_title_button_brush(button, title_brush, _field(menu_info, "ColorAndOpacity"))
        text, _ = add_widget(name + "Label", chinese, row_idx, (16.0, 13.0, width - 24.0, 32.0), z=2)
        _set_text(text, label, action)
        _set_font(text, 20, 0.95)
        _set_visibility(asset, text, "HitTestInvisible")

    _set_text(chinese, "开始游戏", "TitleStartGameChinese")
    _set_text(english, "Start Game", "TitleStartGameEnglish")
    _set_visibility(asset, exports[_index(asset, "CanvasPanel_load_game") - 1], "Collapsed")
    return indices
