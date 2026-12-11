from pathlib import Path
from struct import pack

import pytest

from mods.save_infrastructure.broker import (
    ACTION_BACKUP, ACTION_RECYCLE, ACTION_REFRESH, CLASS_PATH, REQUEST_FILE,
    STATUS_EMPTY, STATUS_OCCUPIED, STATE_FILE, PacketError, SaveMenuBroker,
    decode_packet, encode_packet,
)


def ue_string(value):
    return pack('<i', len(value) + 1) + value.encode('ascii') + b'\0'


HEADER = (b'GVAS' + pack('<iiHHHI', 2, 522, 4, 27, 2, 0)
          + ue_string('Test4.27') + pack('<ii', 3, 0) + ue_string(CLASS_PATH))


def test_native_packet_round_trip_skips_unrelated_property():
    unknown = ue_string('native_float') + ue_string('FloatProperty') + pack('<iiBf', 4, 0, 0, 1.2)
    encoded = encode_packet(HEADER, {
        'MP_map_arrive_array': ['存档 17', '空槽 0', 'Emoji 🗂'], 'GG_storage_index_array': [17, 0, 8],
        'EQ_index': 17, 'QS_quest_stage': ACTION_BACKUP, 'S_game_language': 'test-token',
    })
    decoded = decode_packet(HEADER + unknown + encoded[len(HEADER):])
    assert decoded['MP_map_arrive_array'] == ['存档 17', '空槽 0', 'Emoji 🗂']
    assert decoded['GG_storage_index_array'] == [17, 0, 8]
    assert decoded['EQ_index'] == 17
    assert decoded['QS_quest_stage'] == ACTION_BACKUP
    assert decoded['S_game_language'] == 'test-token'
    assert 'native_float' not in decoded
    with pytest.raises(PacketError):
        decode_packet(encoded[:-8])


def bank(folder, kind, slot, value=b'fixture'):
    target = folder / f'GG_save_{kind}_{slot}.sav'
    target.write_bytes(b'GVAS' + value)
    return target


@pytest.fixture
def workspace(tmp_path):
    folder = tmp_path / 'user/Saved/SaveGames'
    folder.mkdir(parents=True)
    backups = tmp_path / 'backups'
    backups.mkdir()
    return folder, backups


def issue(folder, state, action, slot):
    (folder / REQUEST_FILE).write_bytes(encode_packet(HEADER, {
        'S_game_language': state['S_game_language'], 'EQ_index': slot, 'QS_quest_stage': action,
    }))


def test_backup_refresh_and_duplicate_replay(workspace):
    folder, backups = workspace
    for kind in ('D', 'S'):
        bank(folder, kind, 17)
    original = {path.name: path.read_bytes() for path in folder.iterdir()}
    broker = SaveMenuBroker(folder, backups, HEADER)
    state = decode_packet((folder / STATE_FILE).read_bytes())
    assert state['GG_storage_index_array'] == [17, 0]
    assert state['LT_loot_specal_item_array'] == [STATUS_OCCUPIED, STATUS_EMPTY]
    issue(folder, state, ACTION_BACKUP, 17)
    assert broker.step()
    assert len(list(backups.glob('*.g2pair'))) == 1
    after = decode_packet((folder / STATE_FILE).read_bytes())
    assert after['S_game_language'] != state['S_game_language']
    assert not broker.step()
    issue(folder, state, ACTION_BACKUP, 17)
    assert not broker.step()
    assert len(list(backups.glob('*.g2pair'))) == 1
    assert all((folder / name).read_bytes() == data for name, data in original.items())
    issue(folder, after, ACTION_REFRESH, 0)
    assert broker.step()


def test_native_backup_request_omits_the_stock_default_action(workspace):
    folder, backups = workspace
    for kind in ('D', 'S'):
        bank(folder, kind, 13)
    broker = SaveMenuBroker(folder, backups, HEADER)
    initial = decode_packet((folder / STATE_FILE).read_bytes())
    (folder / REQUEST_FILE).write_bytes(encode_packet(HEADER, {
        'S_game_language': initial['S_game_language'], 'EQ_index': 13,
    }))
    assert broker.step()
    assert len(list(backups.glob('slot-13-*.g2pair'))) == 1


def test_slot_previews_are_aligned_read_only_and_optional(workspace):
    from mods.save_infrastructure.broker import DYNAMIC_CLASS_PATH

    folder, backups = workspace
    dynamic_header = HEADER[:-len(ue_string(CLASS_PATH))] + ue_string(DYNAMIC_CLASS_PATH)
    footer = ue_string('None') + b'\0' * 4
    for slot, level in ((4, 18), (17, 7)):
        level_tag = ue_string('LV_current_AYA' if slot == 4 else 'LV_current_MMJ')
        level_tag += ue_string('IntProperty') + pack('<iiBi', 4, 0, 0, level)
        (folder / f'GG_save_D_{slot}.sav').write_bytes(dynamic_header + level_tag + footer)
        points = ue_string('ECO_money') + ue_string('FloatProperty') + pack('<iiBf', 4, 0, 0, slot * 100.0)
        if slot == 17:
            member = ue_string('01_character_type_Enum::NewEnumerator1')
            points += (ue_string('character_current') + ue_string('ByteProperty')
                       + pack('<ii', len(member), 0) + ue_string('01_character_type_Enum') + b'\0' + member)
        static = encode_packet(HEADER, {
            'born_map': 'MP_056_site_139_train',
            'MP_map_arrive_array': ['MP_055_site_139', 'MP_056_site_139_train', 'mp_056_SITE_139_TRAIN'],
        })
        (folder / f'GG_save_S_{slot}.sav').write_bytes(HEADER + points + static[len(HEADER):])
    for kind in ('D', 'S'):
        bank(folder, kind, 21)
    bank(folder, 'D', 26)
    original = {path.name: path.read_bytes() for path in folder.iterdir()}

    SaveMenuBroker(folder, backups, HEADER, locations={'mp_056_site_139_train': '139号避难所-训练区'})
    state = decode_packet((folder / STATE_FILE).read_bytes())
    assert state['GG_storage_index_array'] == [4, 17, 21, 26, 0]
    first, second, invalid, partial, empty = state['MP_map_first_enter_array']
    assert 'LV.18' in first and '信用点 400' in first
    assert 'LV.7' in second and '信用点 1,700' in second
    assert '科研点 1,000' in first and '子弹原料 500' in first
    assert '已到访 2' in first and '139号避难所-训练区' in first
    assert invalid == '无法读取存档预览'
    assert partial == empty == ''
    assert all((folder / name).read_bytes() == data for name, data in original.items())


def test_native_refresh_uses_fname_casing_and_keeps_strict_token(workspace):
    folder, backups = workspace
    broker = SaveMenuBroker(folder, backups, HEADER)
    state = decode_packet((folder / STATE_FILE).read_bytes())
    request = encode_packet(HEADER, {
        'S_game_language': state['S_game_language'], 'QS_quest_stage': ACTION_REFRESH,
    })
    native = request.replace(ue_string('S_game_language'), ue_string('S_Game_Language'))
    (folder / REQUEST_FILE).write_bytes(native)
    assert broker.step()
    assert decode_packet((folder / STATE_FILE).read_bytes())['S_game_language'] != state['S_game_language']
    token_tag = request[len(HEADER):request.index(ue_string('QS_quest_stage'))]
    duplicate = native[:len(HEADER)] + token_tag + native[len(HEADER):]
    with pytest.raises(PacketError, match='S_game_language'):
        decode_packet(duplicate)


def test_recycle_rejects_stale_selection(workspace, monkeypatch):
    from mods.save_infrastructure import broker as module

    folder, backups = workspace
    dynamic = bank(folder, 'D', 17)
    static = bank(folder, 'S', 17)
    host = SaveMenuBroker(folder, backups, HEADER)
    state = decode_packet((folder / STATE_FILE).read_bytes())
    dynamic.write_bytes(b'GVASnew content')
    issue(folder, state, ACTION_RECYCLE, 17)
    monkeypatch.setattr(module, 'recycle_native_save_slot', lambda *args: pytest.fail('stale selection recycled'))
    assert host.step()
    assert dynamic.is_file() and static.is_file()
    current = decode_packet((folder / STATE_FILE).read_bytes())
    assert current['S_game_language'] != state['S_game_language']
    assert '刷新' in current['born_map']


def test_continue_grant_is_bound_to_slot_and_recomputed_after_bank_change(workspace):
    from mods.save_infrastructure.broker import ACTION_CONTINUE, DYNAMIC_CLASS_PATH

    folder, backups = workspace
    dynamic = folder / 'GG_save_D_17.sav'
    dynamic_header = HEADER[:-len(ue_string(CLASS_PATH))] + ue_string(DYNAMIC_CLASS_PATH)
    dynamic.write_bytes(dynamic_header + ue_string('None') + b'\0' * 4)
    (folder / 'GG_save_S_17.sav').write_bytes(encode_packet(HEADER, {}))
    broker = SaveMenuBroker(folder, backups, HEADER, continue_check=lambda fields: '')
    before = decode_packet((folder / STATE_FILE).read_bytes())
    issue(folder, before, ACTION_CONTINUE, 17)
    assert broker.step()
    grant = decode_packet((folder / STATE_FILE).read_bytes())
    assert grant['S_game_language'] != before['S_game_language']
    assert grant['born_map'] == before['S_game_language']
    assert (grant['QS_quest_stage'], grant['EQ_index']) == (ACTION_CONTINUE, 17)
    issue(folder, grant, ACTION_CONTINUE, 17)
    dynamic.write_bytes(dynamic.read_bytes() + b'changed')
    assert broker.step()
    denied = decode_packet((folder / STATE_FILE).read_bytes())
    assert 'QS_quest_stage' not in denied and '刷新' in denied['born_map']


def test_continue_failure_preserves_backup_and_does_not_issue_grant(workspace):
    from mods.save_infrastructure.broker import ACTION_CONTINUE, DYNAMIC_CLASS_PATH

    folder, backups = workspace
    dynamic_header = HEADER[:-len(ue_string(CLASS_PATH))] + ue_string(DYNAMIC_CLASS_PATH)
    dynamic = folder / 'GG_save_D_17.sav'
    prop = ue_string('G2SDKWorldProfile') + ue_string('StrProperty')
    payload = ue_string('profile-for-this-world')
    dynamic.write_bytes(dynamic_header + prop + pack('<iiB', len(payload), 0, 0) + payload
                        + ue_string('None') + b'\0' * 4)
    (folder / 'GG_save_S_17.sav').write_bytes(encode_packet(HEADER, {}))
    original = dynamic.read_bytes()

    def require_active_profile(fields):
        assert fields == 'profile-for-this-world'
        return '缺少 Mod example.beta'

    broker = SaveMenuBroker(folder, backups, HEADER, continue_check=require_active_profile)
    before = decode_packet((folder / STATE_FILE).read_bytes())
    assert '缺少 Mod example.beta' in before['MP_map_first_enter_array'][0]
    issue(folder, before, ACTION_CONTINUE, 17)
    assert broker.step()
    denied = decode_packet((folder / STATE_FILE).read_bytes())
    assert 'QS_quest_stage' not in denied and denied['born_map'] == '缺少 Mod example.beta'
    issue(folder, denied, ACTION_BACKUP, 17)
    assert broker.step()
    assert len(list(backups.glob('*.g2pair'))) == 1
    assert dynamic.read_bytes() == original


def test_compatible_profile_preview_keeps_version_and_order_in_one_line(workspace):
    from functools import partial
    import json

    from manager.g2mod_manager.world_profile import (
        SLOT_LIMITS, build_world_profile, saved_world_profile_denial, saved_world_profile_notice,
    )
    from mods.save_infrastructure.broker import ACTION_CONTINUE, DYNAMIC_CLASS_PATH
    from sdk.content_lock import allocate

    folder, backups = workspace
    lock = allocate([], SLOT_LIMITS)
    beta = {'id': 'example.beta', 'version': '1.0.0', 'artifactSha256': '1' * 64}
    other = {'id': 'example.other', 'version': '1.0.0', 'artifactSha256': '2' * 64}
    upgraded = {**beta, 'version': '1.1.0', 'artifactSha256': '3' * 64}
    saved = build_world_profile('1.0.52', [beta, other], lock, order=[beta['id'], other['id']])
    active = build_world_profile('1.0.52', [upgraded, other], lock, order=[other['id'], beta['id']])
    dynamic_header = HEADER[:-len(ue_string(CLASS_PATH))] + ue_string(DYNAMIC_CLASS_PATH)
    payload = ue_string(json.dumps(saved))
    original = (dynamic_header + ue_string('G2SDKWorldProfile') + ue_string('StrProperty')
                + pack('<iiB', len(payload), 0, 0) + payload + ue_string('None') + b'\0' * 4)
    dynamic = folder / 'GG_save_D_17.sav'
    dynamic.write_bytes(original)
    (folder / 'GG_save_S_17.sav').write_bytes(encode_packet(HEADER, {}))
    broker = SaveMenuBroker(folder, backups, HEADER,
                            continue_check=partial(saved_world_profile_denial, active=active),
                            profile_notice=partial(saved_world_profile_notice, active=active))
    state = decode_packet((folder / STATE_FILE).read_bytes())
    notice = state['MP_map_first_enter_array'][0].splitlines()[0]
    assert '版本或包哈希有变更' in notice and 'example.beta' in notice
    assert '加载顺序有变更' in notice
    issue(folder, state, ACTION_CONTINUE, 17)
    assert broker.step()
    granted = decode_packet((folder / STATE_FILE).read_bytes())
    assert (granted['EQ_index'], granted['QS_quest_stage']) == (17, ACTION_CONTINUE)
    assert dynamic.read_bytes() == original


def test_recycle_refreshes_rows_without_touching_inherited_bank(workspace, monkeypatch):
    from mods.save_infrastructure import backend, broker as module

    folder, backups = workspace
    dynamic = bank(folder, 'D', 0)
    static = bank(folder, 'S', 0)
    inherited = bank(folder, 'S', 'NGBU_0')
    test_bin = folder.parent / 'test-bin'
    test_bin.mkdir()
    monkeypatch.setattr(module, 'recycle_native_save_slot', lambda path, slot: backend.recycle_native_save_slot(
        path, slot, recycle=lambda file: file.rename(test_bin / file.name)))
    host = SaveMenuBroker(folder, backups, HEADER)
    state = decode_packet((folder / STATE_FILE).read_bytes())
    issue(folder, state, ACTION_RECYCLE, 0)
    assert host.step()
    assert {path.name for path in test_bin.iterdir()} == {static.name, dynamic.name}
    assert inherited.read_bytes() == b'GVASfixture'
    assert not list(backups.iterdir())
    current = decode_packet((folder / STATE_FILE).read_bytes())
    assert current['GG_storage_index_array'] == [0]
    assert current['LT_loot_specal_item_array'] == [STATUS_EMPTY]
    assert current['born_map'] == '已移到系统回收站'


def test_retries_reply_without_repeating_backup(workspace, monkeypatch):
    folder, backups = workspace
    for kind in ('D', 'S'):
        bank(folder, kind, 1)
    host = SaveMenuBroker(folder, backups, HEADER)
    issue(folder, decode_packet((folder / STATE_FILE).read_bytes()), ACTION_BACKUP, 1)
    publish = host._publish
    attempts = 0

    def temporarily_busy(response):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise PermissionError('packet currently open')
        publish(response)

    monkeypatch.setattr(host, '_publish', temporarily_busy)
    with pytest.raises(PermissionError):
        host.step()
    assert len(list(backups.glob('*.g2pair'))) == 1
    assert host.step()
    assert len(list(backups.glob('*.g2pair'))) == 1
    assert not host.step()


def test_declines_existing_unrelated_ipc_file(workspace):
    folder, backups = workspace
    (folder / STATE_FILE).write_bytes(b'existing unrelated file')
    with pytest.raises(PacketError):
        SaveMenuBroker(folder, backups, HEADER)
    assert (folder / STATE_FILE).read_bytes() == b'existing unrelated file'


def test_real_isolated_save_header_and_tag_compatibility():
    source = (Path(__file__).resolve().parents[2] / 'build/Verification/SDK-Engineering'
              / 'character-talent-tree-isolated-v11/user/Saved/SaveGames/GG_save_S_0.sav')
    if not source.is_file():
        pytest.skip('local UE4.27 fixture not staged')
    original = source.read_bytes()
    data = decode_packet(original)
    assert isinstance(data['MP_map_arrive_array'], list)
    assert isinstance(data['EQ_index'], int)
