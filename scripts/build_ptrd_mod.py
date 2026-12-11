"""Build the PTRD data, enum, actor and picker patches from preserved baselines."""

import copy
import importlib.util
import json
from pathlib import Path
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PTRD_ENUM = "00_gun_type::NewEnumerator13"
SNIPER_ENUM = "00_gun_type::NewEnumerator5"
PTRD_ACTOR = "/Game/MCPGenerated/PTRD41/BP_PTRD41.BP_PTRD41_C"
PTRD_BODY_SCALE = 1.25
PTRD_GRIP_DROP_CM = 12.6
# PTRS-41 conversion kit: a magazine-slot attachment that raises the magazine
# to six rounds and slows the carrier by ten percent. Its row must stay above
# every donor id because attachment ids double as data-table row keys.
#
# DISABLED by default: the r28 build that enabled it crashed the isolated game
# a few seconds after the main menu appeared (silent termination, no minidump,
# log stops mid-frame; r27 with the same save runs fine). Re-enable only
# together with a split test that adds one piece at a time, and prefer a real
# attachment mesh class over the "None" path used by r28.
PTRS_KIT_ENABLED = False
PTRD_KIT_ATTACH = 108
PTRD_KIT_SLOT = "attach_slot_05_mag"
MAG_ATTACH_CLASS = "MP_weapon_attach_type_Enum::NewEnumerator4"
STANDARD_MAG = "08_specal_mag_type::NewEnumerator0"
MAG_MAX_GAIN = "MP_weapon_attach_gain_Enum::NewEnumerator24"
MOVE_SPEED_GAIN = "MP_weapon_attach_gain_Enum::NewEnumerator22"
PTRD_KIT_GAINS = ((MAG_MAX_GAIN, 5.0), (MOVE_SPEED_GAIN, -0.1))
PTRD_KIT_NAME = "PTRS-41 半自动改件"
PTRD_KIT_TEXT = "改为 6 发弹匣供弹的半自动射击，移动速度 -10%"
SPEC = importlib.util.spec_from_file_location("ptrd_data", Path(__file__).with_name("ptrd_cooked_data.py"))
DATA = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DATA)


def load_asset(name):
    return json.loads((ROOT / "research/PTRD/json" / (name + ".json")).read_text(encoding="utf-8-sig"))


def rows(asset):
    return asset["Exports"][0]["Table"]["Data"]


def field(row, name):
    return DATA.find_property(row, name)


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from all_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from all_strings(child)


def add_import(asset, template_index, package, object_name):
    imports = asset["Imports"]
    template = imports[-template_index - 1]
    outer = copy.deepcopy(imports[-template["OuterIndex"] - 1])
    outer["ObjectName"] = package
    imports.append(outer)
    obj = copy.deepcopy(template)
    obj["ObjectName"] = object_name
    obj["OuterIndex"] = -len(imports)
    imports.append(obj)
    return -len(imports)


def set_text(prop, text, key):
    prop["CultureInvariantString"] = text
    prop["Namespace"] = "G2Mods.PTRD41"
    prop["Value"] = key


def patch_gun_data(original):
    asset = copy.deepcopy(original)
    row = DATA.build_ptrd_gun_patch(rows(original))["raw_row"]
    field(row, "gun_type")["EnumValue"] = PTRD_ENUM
    reload_time = struct.unpack("<f", struct.pack("<f", DATA.RELOAD_SECONDS))[0]
    for name, value in {"ammo_max": 1, "ammo_current": 0, "ammo_pack": 195, "shooting_delay": 1.0,
                        "reload_time": reload_time, "reload_time_on_hook": reload_time}.items():
        field(row, name)["Value"] = value
    field(row, "shooting_mode_auto?")["Value"] = False
    field(row, "shooting_range")["Value"] = 15000.0
    field(row, "shooting_recoil_up")["Value"] *= 4.0
    for direction in ("left", "right"):
        field(row, f"shooting_recoil_{direction}")["Value"] *= 6.0
    set_text(field(row, "gun_name"), "PTRD-41", "Name")
    set_text(field(row, "gun_text"), "默认使用穿甲弹的单发反坦克步枪。150 米开始衰减，后坐力极强。蹲下并静止时才能精确射击。", "Description")
    for prop in row["Value"]:
        if prop["Name"].startswith("attach_slot_"):
            # The kit is the only attachment the prototype exposes. Empty
            # slots stay at zero, which the picker treats as "no slot".
            kit = PTRS_KIT_ENABLED and prop["Name"].startswith(PTRD_KIT_SLOT)
            prop["Value"] = PTRD_KIT_ATTACH if kit else 0
    class_path = next(node for node in walk(field(row, "weapon_class_path")) if node.get("$type", "").startswith("UAssetAPI.PropertyTypes.Objects.FTopLevelAssetPath"))
    class_path["AssetName"] = PTRD_ACTOR
    image = field(row, "gun_image")
    image["Value"] = add_import(asset, image["Value"], "/Game/MCPGenerated/PTRD41/T_PTRD41_Icon_v2", "T_PTRD41_Icon_v2")
    rows(asset).append(row)
    return asset


def patch_enum(original):
    asset = copy.deepcopy(original)
    export = asset["Exports"][0]
    names = export["Enum"]["Names"]
    assert names[-1]["Item2"] == 13
    member = copy.deepcopy(names[-2])
    member["Item1"] = PTRD_ENUM
    member["Item2"] = 13
    names[-1]["Item2"] = 14
    names.insert(-1, member)
    display = next(prop for prop in export["Data"] if prop["Name"] == "DisplayNameMap")["Value"]
    label = copy.deepcopy(display[-1])
    label[0]["Value"] = "NewEnumerator13"
    set_text(label[1], "PTRD-41", "Enum")
    display.append(label)
    return asset


def patch_select(original):
    asset = copy.deepcopy(original)
    row = copy.deepcopy(rows(asset)[4])
    assert row["Name"] == "5"
    row["Name"] = "11"
    field(row, "gun_type")["EnumValue"] = PTRD_ENUM
    set_text(field(row, "gun_name_CN"), "PTRD-41", "SelectCN")
    set_text(field(row, "gun_name_EN"), "PTRD-41", "SelectEN")
    rows(asset).append(row)
    return asset


def patch_sniper_row(original, row_name):
    asset = copy.deepcopy(original)
    donor = next(row for row in rows(asset) if any(prop.get("EnumValue") == SNIPER_ENUM for prop in row["Value"]))
    row = copy.deepcopy(donor)
    row["Name"] = row_name
    for prop in row["Value"]:
        if prop.get("EnumValue") == SNIPER_ENUM:
            prop["EnumValue"] = PTRD_ENUM
    rows(asset).append(row)
    return asset


def patch_left_grip(original):
    asset = copy.deepcopy(original)
    row = copy.deepcopy(next(row for row in rows(asset) if row["Name"] == "6"))
    assert all(existing["Name"] != "10" for existing in rows(asset))
    row["Name"] = "10"
    translation = next(prop["Value"][0]["Value"] for prop in walk(row)
                       if prop.get("Name") == "Translation")
    # Match the reference's forward, under-barrel support. PTRD's runtime
    # attachment moves this marker under the root before applying the row.
    translation.update(X=-6.0, Y=72.0, Z=11.0)
    rotation = next(prop["Value"][0]["Value"] for prop in walk(row)
                    if prop.get("Name") == "Rotation")
    rotation.update(X=0.5, Y=0.5, Z=0.5, W=0.5)
    rows(asset).append(row)
    return asset


def patch_attach_data(original):
    """Add the PTRS-41 conversion kit as a magazine-slot attachment row."""
    asset = copy.deepcopy(original)
    assert all(row["Name"] != str(PTRD_KIT_ATTACH) for row in rows(asset))
    # Donor row 70 is the sniper's extended magazine: same slot, same gain key.
    row = copy.deepcopy(next(row for row in rows(asset) if row["Name"] == "70"))
    row["Name"] = str(PTRD_KIT_ATTACH)
    field(row, "attach_type")["Value"] = PTRD_KIT_ATTACH
    field(row, "attach_type_class")["EnumValue"] = MAG_ATTACH_CLASS
    field(row, "gun_type_class")["EnumValue"] = PTRD_ENUM
    field(row, "set_specal_mag")["EnumValue"] = STANDARD_MAG
    # UAssetGUI writes zeroed floats back as the string "+0", so store that
    # form directly to keep the read-back comparison byte-faithful.
    field(row, "attach_need_point")["Value"] = "+0"
    set_text(field(row, "attach_name"), PTRD_KIT_NAME, "KitName")
    set_text(field(row, "attach_text"), PTRD_KIT_TEXT, "KitText")
    # The prototype ships no PTRS mesh yet, so the slot applies its gains
    # without spawning a separate attachment actor.
    field(row, "attach_actor_class_path")["Value"][0]["Value"]["AssetPath"]["AssetName"] = "None"
    gains = field(row, "attach_gain_typevalue")
    template = copy.deepcopy(gains["Value"][0])
    gains["Value"] = []
    for name, amount in PTRD_KIT_GAINS:
        key, value = copy.deepcopy(template[0]), copy.deepcopy(template[1])
        key["EnumValue"] = name
        value["Value"] = struct.unpack("<f", struct.pack("<f", amount))[0]
        gains["Value"].append([key, value])
    rows(asset).append(row)
    return asset


def patch_attach_select(original):
    """Declare one selectable row per attachment slot for the PTRD-41."""
    asset = copy.deepcopy(original)
    donor = next(row for row in rows(asset)
                 if field(row, "weapon_type")["EnumValue"] == SNIPER_ENUM
                 and field(row, "attach_type")["EnumValue"] == MAG_ATTACH_CLASS)
    kit = copy.deepcopy(field(donor, "attach_number_array")["Value"][0])
    kit["Value"] = PTRD_KIT_ATTACH
    for slot in range(8):
        row = copy.deepcopy(donor)
        row["Name"] = str(len(rows(asset)) + 1)
        field(row, "weapon_type")["EnumValue"] = PTRD_ENUM
        field(row, "attach_type")["EnumValue"] = f"MP_weapon_attach_type_Enum::NewEnumerator{slot}"
        numbers = field(row, "attach_number_array")
        if slot == 4:
            numbers["Value"] = [copy.deepcopy(kit)]
        else:
            numbers["Value"] = []
            # UAssetGUI serializes an empty array with this explicit marker.
            numbers.setdefault("DummyStruct", None)
        rows(asset).append(row)
    return asset


def patch_actor(original):
    def rename(value):
        if isinstance(value, str):
            return value.replace("/Game/WeaponFactory/00_Blueprints_main/Z_GUN_child/MP_bp_RF_child", "/Game/MCPGenerated/PTRD41/BP_PTRD41").replace("MP_bp_RF_child", "BP_PTRD41")
        if isinstance(value, list):
            return [rename(child) for child in value]
        if isinstance(value, dict):
            return {key: rename(child) for key, child in value.items()}
        return value

    asset = rename(copy.deepcopy(original))
    grip = next(export for export in asset["Exports"] if export["ObjectName"] == "GunBase_grip_GEN_VARIABLE")
    grip_scale = next(prop for prop in grip["Data"] if prop["Name"] == "RelativeScale3D")
    grip_rotation = next(prop for prop in grip["Data"] if prop["Name"] == "RelativeRotation")
    grip_location = next(prop["Value"][0]["Value"] for prop in grip["Data"] if prop["Name"] == "RelativeLocation")
    scaled_markers = {
        "aim_point_GEN_VARIABLE", "actor_muzzle_GEN_VARIABLE",
        "Muzzle_GEN_VARIABLE", "W_shoot_point_GEN_VARIABLE", "actor_butt_GEN_VARIABLE",
        "shell_GEN_VARIABLE",
    }
    for export in asset["Exports"]:
        name = export["ObjectName"]
        if name in scaled_markers or name == "SightCam_GEN_VARIABLE":
            location = next(prop["Value"][0]["Value"] for prop in export["Data"] if prop["Name"] == "RelativeLocation")
            axes = "XYZ"
            if name == "SightCam_GEN_VARIABLE":
                # Scale the left sight alignment while keeping existing eye relief.
                location.update(X=4.5, Z=23.75)
                axes = "XZ"
            for axis in axes:
                anchor = float(grip_location[axis])
                scaled = anchor + PTRD_BODY_SCALE * (float(location[axis]) - anchor)
                if axis == "Z":
                    scaled -= PTRD_GRIP_DROP_CM
                location[axis] = struct.unpack("<f", struct.pack("<f", scaled))[0]
        if name == "SM_XPR50_body_GEN_VARIABLE":
            mesh = next(prop for prop in export["Data"] if prop["Name"] == "SkeletalMesh")
            body_import = asset["Imports"][-mesh["Value"] - 1]
            package_import = asset["Imports"][-body_import["OuterIndex"] - 1]
            body_import["ObjectName"] = "SK_PTRD41_v2"
            package_import["ObjectName"] = "/Game/MCPGenerated/PTRD41/SK_PTRD41_v2"
            export["Data"] = [prop for prop in export["Data"] if prop["Name"] not in ("AnimClass", "AnimBlueprintGeneratedClass")]
            # The replacement mesh is in centimeters. Apply its scale before
            # the actor table scale while compensating for the donor grip.
            body_scale = copy.deepcopy(grip_scale)
            vector = body_scale["Value"][0]["Value"]
            for axis in "XYZ":
                vector[axis] = 25.0 * PTRD_BODY_SCALE
            export["Data"].append(body_scale)
            # The cooked PTRD's barrel axis is Y, the same as the actor's
            # muzzle and aim markers. Undo the donor grip's quarter turn.
            body_rotation = copy.deepcopy(grip_rotation)
            yaw = body_rotation["Value"][0]["Value"]
            assert yaw["Pitch"] == yaw["Roll"] == "+0" and yaw["Yaw"] == 90.0
            yaw["Yaw"] = -yaw["Yaw"]
            export["Data"].append(body_rotation)
            # Place the measured wooden trigger grip at the donor grip origin.
            # A -90 degree yaw maps the mesh's -Y grip coordinate to -X.
            body_location = next(prop for prop in export["Data"] if prop["Name"] == "RelativeLocation")
            grip_center_y_cm = -25.5
            grip_center_z_cm = -4.45
            inherited_z_scale = float(grip_scale["Value"][0]["Value"]["Z"])
            body_z = -grip_center_z_cm * vector["Z"] - PTRD_GRIP_DROP_CM / inherited_z_scale
            body_location["Value"][0]["Value"].update(
                X=-grip_center_y_cm * vector["X"], Y="+0",
                Z=struct.unpack("<f", struct.pack("<f", body_z))[0],
            )
            materials = copy.deepcopy(next(prop for source in original["Exports"] if source["ObjectName"] == "GunBase_grip_GEN_VARIABLE" for prop in source["Data"] if prop["Name"] == "OverrideMaterials"))
            template_material = copy.deepcopy(materials["Value"][0])
            materials["Value"] = []
            for index, family in enumerate(("DarkIron", "FrozenMetal", "Leather", "Wood")):
                material_name = "M_PTRD_" + family
                reference = add_import(asset, -86, "/Game/MCPGenerated/PTRD41/" + material_name, material_name)
                asset["Imports"][-reference - 1]["ClassName"] = "Material"
                element = copy.deepcopy(template_material)
                element["Name"] = str(index)
                element["Value"] = reference
                materials["Value"].append(element)
            export["Data"].append(materials)
        if name == "GunBase_grip_GEN_VARIABLE" or name.startswith("SM_XPR50_attach_"):
            for prop in export.get("Data", []):
                if prop["Name"] in ("SkeletalMesh", "StaticMesh", "AnimClass"):
                    prop["Value"] = 0
        if name == "creat_gun_material_loco":
            export["ScriptBytecode"] = [
                {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_Return, UAssetAPI", "ReturnExpression": {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_Nothing, UAssetAPI"}},
                {"$type": "UAssetAPI.Kismet.Bytecode.Expressions.EX_EndOfScript, UAssetAPI"},
            ]
    return asset


def verify_asset_readback(expected, actual):
    """Compare runtime content, excluding offsets regenerated by serialization."""
    assert actual["Imports"] == expected["Imports"], "Asset imports differ after conversion"
    assert len(actual["Exports"]) == len(expected["Exports"]), "Export count differs"
    fields = ("ObjectName", "OuterIndex", "ClassIndex", "SuperIndex", "TemplateIndex",
              "Data", "Table", "Enum", "ScriptBytecode", "LoadedProperties", "FuncMap", "Children")
    for wanted, got in zip(expected["Exports"], actual["Exports"]):
        for key in fields:
            assert got.get(key) == wanted.get(key), f"{wanted['ObjectName']}: {key} differs after conversion"


def convert_asset(original, patched, name, content_path):
    # JSON deserialization creates dummy FNames for new names until added here.
    new_strings = set(all_strings(patched)) - set(all_strings(original))
    for value in sorted(new_strings):
        if value and len(value) < 1024 and value not in patched["NameMap"]:
            patched["NameMap"].append(value)
    folder = ROOT / "build/ptrd-patch"
    json_path = folder / "json" / (name + ".json")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(patched, ensure_ascii=False, indent=2), encoding="utf-8")
    destination = folder / "G2_depart/Content" / content_path / (name + ".uasset")
    destination.parent.mkdir(parents=True, exist_ok=True)
    gui = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
    subprocess.run([str(gui), "fromjson", str(json_path), str(destination)], check=True, timeout=60)
    if not destination.exists():
        raise RuntimeError(f"UAssetGUI conversion failed for {name}. Inspect its generated clipboard exception.")
    readback_path = json_path.with_suffix(".readback.json")
    subprocess.run([str(gui), "tojson", str(destination), str(readback_path), "VER_UE4_27"], check=True, timeout=60)
    actual = json.loads(readback_path.read_text(encoding="utf-8-sig"))
    verify_asset_readback(patched, actual)
    print(f"Built and read back {name}")


def build():
    table_folder = "player_character_BP/00_char_bp/weapon_table"
    patches = [
        ("00_gun_type", patch_enum, "WeaponFactory/Z_GunType_Enum"),
        ("Table_gun_data", patch_gun_data, table_folder + "/table"),
        ("Table_gun_select_table", patch_select, table_folder + "/table"),
        ("Table_gun_info_table", lambda asset: patch_sniper_row(asset, "10"), table_folder + "/table"),
        ("Table_weapon_hand_R_location", lambda asset: patch_sniper_row(asset, "13"), table_folder),
        ("Table_weapon_actor_3D_Scale", lambda asset: patch_sniper_row(asset, "13"), table_folder),
        ("Table_attach_grip_location_DEF", patch_left_grip, table_folder),
        ("tabel_bullet_make", lambda asset: patch_sniper_row(asset, "10"), "player_character_BP/00_char_bp/Damage_type"),
    ]
    if PTRS_KIT_ENABLED:
        patches[-1:-1] = [
            ("Table_attach_data", patch_attach_data, table_folder + "/table"),
            ("Table_attach_select_data", patch_attach_select, table_folder),
        ]
    for name, patch, folder in patches:
        original = load_asset(name)
        convert_asset(original, patch(original), name, folder)
    original = load_asset("MP_bp_RF_child")
    convert_asset(original, patch_actor(original), "BP_PTRD41", "MCPGenerated/PTRD41")


if __name__ == "__main__":
    build()
