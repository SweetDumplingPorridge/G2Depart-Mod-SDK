"""Compose the independent world selector with a resolved SDK Mod Profile."""

from manager.g2mod_manager.world_profile import build_world_profile
from scripts import r7_merged_cooked_common as cooked
from scripts import save_infra_slot_transport as transport
from scripts.save_infra_title_logic import wire_save_slot_title
from scripts.save_infra_title_widget import add_save_slot_widgets
from scripts.sdk_cooked_world_profile import extend_world_profile


TITLE = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_main_menu_start/UI_main_menu_start_001.uasset'
MODAL = 'G2_depart/Content/TD_Dynamic_Crosshair/UI_main_menu_start/UI_main_menu_new_game_check.uasset'
INSTANCE = 'G2_depart/Content/MP_System/Level/MAP_N_play/gamemode/MP_gameinstacne.uasset'
MENU_PAWN = 'G2_depart/Content/MP_System/Game/Blueprints/menu_menu_start/character_main_menu.uasset'
STATIC = 'G2_depart/Content/player_character_BP/00_char_bp/save/GG_save_S.uasset'
MAP_TABLE = 'G2_depart/Content/Z_map/01_map_data/Table_map_info_text.uasset'
SOURCES = (TITLE, MODAL, INSTANCE, MENU_PAWN, STATIC, MAP_TABLE)


def compile_save_menu(sources):
    title = transport.patch_title_slots(sources[TITLE])
    add_save_slot_widgets(title, sources[MODAL])
    wire_save_slot_title(title, sources[STATIC])
    return {
        TITLE: title,
        INSTANCE: transport.patch_game_instance(sources[INSTANCE]),
        MENU_PAWN: transport.patch_menu_pawn_inheritance(sources[MENU_PAWN], sources[TITLE]),
    }


def bind_save_profile(player, dynamic_save, registry):
    resolution = registry['resolution']
    snapshot = build_world_profile(resolution['gameVersion'], resolution['selected'], registry['contentLock'],
                                   order=resolution['resolvedOrder'])
    player, bank = extend_world_profile(player, dynamic_save, snapshot)
    return player, bank, snapshot


def compile_preview_locations(table):
    locations = {}
    for row in cooked.table_rows(table):
        fields = {cooked.property_key(item['Name']): item['Value'] for item in row['Value']}
        map_id = fields.get('map_name', '').casefold()
        name = fields.get('map_name_show_CN', '')
        if map_id and name:
            if locations.setdefault(map_id, name) != name:
                raise ValueError(f'conflicting preview map name: {map_id}')
    if not locations:
        raise ValueError('original map name table is empty')
    return locations
