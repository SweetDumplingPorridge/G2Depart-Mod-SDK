"""The daily and talent runtime edits must compose through one Player."""
import hashlib
import zipfile
from types import SimpleNamespace

import pytest

from sdk.daily_quest_build import MEMBERS
from sdk.talent_tree_build import PLAYER


def test_shared_player_and_daily_ids_flow_to_talent_compiler(monkeypatch):
    from sdk import mixed_build

    definition = {'schemaVersion': 1, 'displayName': 'First', 'description': 'Defeat a hostile',
                  'objective': {'type': 'kill-hostiles', 'count': 1},
                  'rewards': {'experience': 0, 'credits': 1, 'research': 0, 'ammo': 0}}
    registry = {'contents': {'test.mix:talent-tree/tree': {'kind': 'talent-tree'},
                             'test.mix:talent/field': {'kind': 'talent'},
                             'test.mix:daily-quest/first': {'kind': 'daily-quest', 'detail': definition}}}
    original = {'stock': True}
    daily_player = {'daily': True}
    effective_player = {'daily': True, 'talent': True}
    sources = {member: original for member in mixed_build.QUEST_TALENT_SOURCES}
    daily_bindings = {'test.mix:daily-quest/first': {'runtimeId': 6027}}

    def daily(current, daily_sources):
        assert current is registry
        assert set(daily_sources) == set(mixed_build.MEMBERS)
        assert all(source is original for source in daily_sources.values())
        assets = {member: original for member in mixed_build.MEMBERS.values()}
        assets[PLAYER] = daily_player
        return assets, daily_bindings, ()

    def talent(current, sources, daily_ids, *, verified_icons):
        assert current is registry
        assert sources[PLAYER] is daily_player
        assert daily_ids == {'test.mix:daily-quest/first': 6027}
        assert verified_icons == {'test.mix:talent/field': '/Game/G2SDK/m_test/Icon.Icon'}
        return {PLAYER: effective_player}, {'tree': 6}

    monkeypatch.setattr(mixed_build, 'compile_daily_assets', daily)
    monkeypatch.setattr(mixed_build, 'compile_talent_assets', talent)

    assets, bindings = mixed_build.compile_quest_talent_assets(
        registry, sources, verified_icons={'test.mix:talent/field': '/Game/G2SDK/m_test/Icon.Icon'})
    assert assets[PLAYER] is effective_player
    assert assets[MEMBERS['questTable']] is original
    assert bindings == {'daily': daily_bindings, 'talent': {'tree': 6}}
    assert sources[PLAYER] is original


def test_mixed_cli_uses_only_public_build_inputs():
    from sdk.author_cli import build_parser

    parsed = build_parser().parse_args([
        'build-mixed', 'alpha.g2mod', 'beta.g2mod', '--stock-pak', 'stock.pak',
        '--repak', 'repak.exe', '--uassetgui', 'UAssetGUI.exe', '--output', 'candidate',
    ])
    assert parsed.command == 'build-mixed'
    assert parsed.packages == ['alpha.g2mod', 'beta.g2mod']
    assert parsed.stock_pak == 'stock.pak'
    assert parsed.stock_cache is None
    assert not hasattr(parsed, 'host_receipt')


def test_mixed_stock_cache_reuses_only_matching_decoded_assets(tmp_path):
    from sdk.mixed_build import read_cached_stock_asset

    root = tmp_path / 'cache'
    root.mkdir()
    first_tools = ('stock-sha', 'repak-sha', 'gui-sha')
    member = 'G2_depart/Content/Stock.uasset'
    reads = []

    def decode():
        reads.append(member)
        return {'Exports': [{'ObjectName': '原版'}], 'NameMap': []}

    first = read_cached_stock_asset(root, first_tools, member, decode)
    first['Exports'].clear()
    assert read_cached_stock_asset(root, first_tools, member, decode)['Exports']
    assert reads == [member]

    entry, = list(root.glob('*.json.gz'))
    entry.write_bytes(b'incomplete gzip')
    assert read_cached_stock_asset(root, first_tools, member, decode)['Exports']
    assert read_cached_stock_asset(root, first_tools, member, decode)['Exports']
    read_cached_stock_asset(root, (*first_tools[:2], 'different-gui'), member, decode)
    read_cached_stock_asset(root, first_tools, 'G2_depart/Content/Other.uasset', decode)
    assert len(reads) == 4
    assert len(list(root.iterdir())) == 3


def test_mixed_cli_accepts_shared_stock_cache():
    from sdk.author_cli import build_parser

    args = build_parser().parse_args([
        'build-mixed', 'alpha.g2mod', '--stock-pak', 'stock.pak', '--repak', 'repak.exe',
        '--uassetgui', 'UAssetGUI.exe', '--output', 'candidate', '--stock-cache', 'shared',
    ])
    assert args.stock_cache == 'shared'


def test_mixed_stock_cache_publishes_complete_entries_concurrently(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sdk.mixed_build import read_cached_stock_asset

    barrier = Barrier(2, timeout=5)
    member = 'G2_depart/Content/Stock.uasset'
    toolchain = ('stock-sha', 'repak-sha', 'gui-sha')
    asset = {'Exports': [{'ObjectName': 'Stock'}]}

    def decode():
        barrier.wait()
        return asset

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert list(executor.map(lambda _: read_cached_stock_asset(tmp_path, toolchain, member, decode),
                                 range(2))) == [asset, asset]
    assert read_cached_stock_asset(tmp_path, toolchain, member, decode) == asset
    assert len(list(tmp_path.iterdir())) == 1


def test_mixed_owned_payload_is_reverified_and_scoped(tmp_path):
    from sdk.asset_namespace import asset_namespace
    from sdk.mixed_owned_assets import OWNED_PAYLOAD, prepare_owned_assets

    package = tmp_path / 'author.g2mod'
    raw = b'author pak'
    with zipfile.ZipFile(package, 'x') as archive:
        archive.writestr(OWNED_PAYLOAD, raw)
    inspection = SimpleNamespace(
        descriptor=SimpleNamespace(mod_id='test.owner'),
        payloads=(OWNED_PAYLOAD,),
        digests={OWNED_PAYLOAD: hashlib.sha256(raw).hexdigest()},
    )
    member = asset_namespace('test.owner')['pakRoot'] + '/visual.uasset'
    digest = hashlib.sha256(b'asset').hexdigest()

    class Tools:
        def info(self, pak):
            assert pak.read_bytes() == raw
            return SimpleNamespace(version='V11', mount_point='../../../', encrypted=False, entries=1)

        def list(self, pak):
            return ['Stock.uasset'] if pak == stock else [member]

        def hash_list(self, _):
            return {member: digest}

    stock = tmp_path / 'stock.pak'
    good = tmp_path / 'good'
    result = prepare_owned_assets(Tools(), [(package, inspection)], stock, good)
    assert {k: (v[1], v[2]) for k, v in result.items()} == {member: (digest, 'test.owner')}
    with pytest.raises(ValueError, match='outside'):
        member = asset_namespace('test.other')['pakRoot'] + '/visual.uasset'
        prepare_owned_assets(Tools(), [(package, inspection)], stock, tmp_path / 'foreign')
    with zipfile.ZipFile(package, 'w') as archive:
        archive.writestr(OWNED_PAYLOAD, b'other pak')
    with pytest.raises(ValueError, match='digest'):
        prepare_owned_assets(Tools(), [(package, inspection)], stock, tmp_path / 'changed')


def test_runtime_v1_rejects_components_not_owned_by_the_registering_mod():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import runtime_component_bindings

    owner = 'test.owner'
    scope = asset_namespace(owner)
    component = scope['unrealRoot'] + '/BP_Ability.BP_Ability_C'
    header = scope['pakRoot'] + '/BP_Ability.uasset'
    descriptor = SimpleNamespace(mod_id=owner, extensions={'g2runtime': {
        'version': 1, 'components': [{'attachTo': 'player', 'class': component}],
    }})
    owned = {header: (None, '0' * 64, owner)}
    assert runtime_component_bindings([descriptor], owned) == {
        'player': [(component, header)], 'companion': [],
    }
    with pytest.raises(ValueError, match='owned'):
        runtime_component_bindings([descriptor], {})
    descriptor.extensions['g2runtime']['components'][0]['class'] = '/Game/Stock.BP_Ability_C'
    with pytest.raises(ValueError, match='namespace'):
        runtime_component_bindings([descriptor], owned)


def test_runtime_is_the_only_extension_accepted_directly_from_author_source():
    from sdk.author_cli import DRAFT_TARGET, Failure, validate_source
    from sdk.asset_namespace import asset_namespace

    root = asset_namespace('test.owner')['unrealRoot']
    source = {'sourceVersion': 1, 'id': 'test.owner', 'name': 'Runtime', 'version': '1.0.0',
              'target': DRAFT_TARGET, 'registrations': []}
    source['extensions'] = {'g2runtime': {'version': 1, 'components': [
        {'attachTo': 'player', 'class': f'{root}/BP_Ability.BP_Ability_C'},
    ]}}
    descriptor, _ = validate_source(source, b'author source')
    assert 'g2runtime' in descriptor.extensions
    source['extensions']['other'] = {}
    with pytest.raises(Failure, match='extensions'):
        validate_source(source, b'author source')


def test_public_point_damage_requires_all_native_inputs():
    from sdk.runtime import final_point_damage

    pins = {pin: 'source.' + pin for pin in (
        'DamagedActor', 'BaseDamage', 'HitFromDirection', 'HitInfo',
        'EventInstigator', 'DamageCauser', 'DamageTypeClass',
    )}
    node, connections = final_point_damage('damage', execute='validated.then', **pins)
    assert node['params']['function'] == 'ApplyPointDamage'
    assert {item['to'] for item in connections} == {'damage.execute', *(f'damage.{p}' for p in pins)}
    pins.pop('EventInstigator')
    with pytest.raises(ValueError, match='EventInstigator'):
        final_point_damage('damage', execute='validated.then', **pins)


def test_runtime_fire_input_subscriptions_are_opt_in_and_player_only():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import gameplay_event, runtime_component_bindings, runtime_event_bindings

    owner = 'test.owner'
    scope = asset_namespace(owner)
    component = scope['unrealRoot'] + '/BP_Ability.BP_Ability_C'
    header = scope['pakRoot'] + '/BP_Ability.uasset'
    row = {'attachTo': 'player', 'class': component,
           'events': ['fire.released', 'fire.pressed']}
    descriptor = SimpleNamespace(mod_id=owner, extensions={'g2runtime': {
        'version': 2, 'components': [row],
    }})
    assert runtime_event_bindings([descriptor]) == {
        'player': {component: ('fire.pressed', 'fire.released')}, 'companion': {},
    }
    assert gameplay_event('fire', 'fire.pressed')['params']['event_name'] == 'G2SDK_OnFirePressed'
    assert runtime_component_bindings([descriptor], {header: (None, '0' * 64, owner)}) == {
        'player': [(component, header)], 'companion': [],
    }
    row['attachTo'] = 'companion'
    with pytest.raises(ValueError, match='player'):
        runtime_event_bindings([descriptor])
    row['attachTo'] = 'player'
    row['events'] = ['fire.pressed', 'fire.pressed']
    with pytest.raises(ValueError, match='duplicate'):
        runtime_event_bindings([descriptor])
    row['events'] = ['fire.unknown']
    with pytest.raises(ValueError, match='unsupported'):
        runtime_event_bindings([descriptor])


def test_weapon_trace_override_resolves_only_the_authors_registered_weapon_rows():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import gameplay_callback, runtime_weapon_trace_bindings

    owner = 'test.owner'
    prefix = asset_namespace(owner)['unrealRoot']
    weapon = 'test.owner:weapon/compact'
    component = f'{prefix}/BP_Trace.BP_Trace_C'
    row = {'attachTo': 'player', 'class': component, 'events': ['weapon.trace'], 'weaponIds': [weapon]}
    descriptor = SimpleNamespace(mod_id=owner, extensions={'g2runtime': {
        'version': 2, 'components': [row],
    }})
    weapons = {weapon: {'gunDataRow': 13}, 'test.other:weapon/donor': {'gunDataRow': 14}}
    assert runtime_weapon_trace_bindings([descriptor], weapons) == {'player': {13: component}, 'companion': {}}
    assert gameplay_callback('weapon.trace')['returns'] == ('ReturnValue', 'bool')
    with pytest.raises(ValueError, match='weapon'):
        runtime_weapon_trace_bindings([descriptor], {})
    row['weaponIds'] = ['test.other:weapon/donor']
    with pytest.raises(ValueError, match='owner'):
        runtime_weapon_trace_bindings([descriptor], weapons)
    row['weaponIds'] = [weapon]
    descriptor.extensions['g2runtime']['components'].append({**row, 'class': f'{prefix}/BP_Other.BP_Other_C'})
    with pytest.raises(ValueError, match='one trace handler'):
        runtime_weapon_trace_bindings([descriptor], weapons)


def test_fire_authorization_and_trace_can_use_separate_components_for_the_same_weapon():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import WEAPON_CAN_FIRE, WEAPON_TRACE, gameplay_callback, runtime_weapon_event_bindings

    owner = 'test.owner'
    prefix = asset_namespace(owner)['unrealRoot']
    weapon = f'{owner}:weapon/compact'
    auth = f'{prefix}/BP_Authorize.BP_Authorize_C'
    trace = f'{prefix}/BP_Trace.BP_Trace_C'
    row = {'attachTo': 'player', 'class': auth, 'events': [WEAPON_CAN_FIRE], 'weaponIds': [weapon]}
    cfg = {'version': 2, 'components': [row, {**row, 'class': trace, 'events': [WEAPON_TRACE]}]}
    descriptor = SimpleNamespace(mod_id=owner, extensions={'g2runtime': cfg})
    weapons = {weapon: {'gunDataRow': 17}}
    assert runtime_weapon_event_bindings([descriptor], weapons, WEAPON_CAN_FIRE)['player'] == {17: auth}
    assert runtime_weapon_event_bindings([descriptor], weapons, WEAPON_TRACE)['player'] == {17: trace}
    assert gameplay_callback(WEAPON_CAN_FIRE)['inputs'][-1] == ('AmmoInMagazine', 'int')
    row['attachTo'] = 'companion'
    with pytest.raises(ValueError, match='requires a player component'):
        runtime_weapon_event_bindings([descriptor], weapons, WEAPON_CAN_FIRE)


def test_reload_started_event_is_owned_and_player_scoped():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import WEAPON_RELOAD_STARTED, gameplay_callback, runtime_weapon_event_bindings

    owner = 'test.reload'
    path = asset_namespace(owner)['unrealRoot'] + '/BP_Reload.BP_Reload_C'
    weapon = f'{owner}:weapon/compact'
    component = {'attachTo': 'player', 'class': path, 'events': [WEAPON_RELOAD_STARTED],
                 'weaponIds': [weapon]}
    descriptor = SimpleNamespace(mod_id=owner, extensions={
        'g2runtime': {'version': 2, 'components': [component]}})
    callback = gameplay_callback(WEAPON_RELOAD_STARTED)
    assert callback['inputs'] == (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoInMagazine', 'int'))
    assert callback['returns'] is None
    weapons = {weapon: {'gunDataRow': 17}}
    assert runtime_weapon_event_bindings([descriptor], weapons, WEAPON_RELOAD_STARTED)['player'] == {17: path}
    component['attachTo'] = 'companion'
    with pytest.raises(ValueError, match='requires a player component'):
        runtime_weapon_event_bindings([descriptor], weapons, WEAPON_RELOAD_STARTED)


def test_reload_started_uses_both_original_commits_and_filters_reentry():
    import json
    from pathlib import Path

    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_graph_layout import audit_graph
    from scripts.sdk_cooked_runtime_weapon_trace import (
        extend_weapon_fire_authorization, extend_weapon_reload_started, extend_weapon_trace,
    )

    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    source = json.loads(stock.read_bytes())
    assert extend_weapon_reload_started(source, {}) is source
    source = extend_weapon_fire_authorization(source, {17: '/Game/Test/BP_CanFire.BP_CanFire_C'})
    source = extend_weapon_trace(source, {17: '/Game/Test/BP_Trace.BP_Trace_C'}, target='player')
    result = extend_weapon_reload_started(source, {17: '/Game/Test/BP_Reload.BP_Reload_C'})
    graph = 'ExecuteUbergraph_Player_BP_Child'
    assert audit_graph(result, graph)['exact']
    code = next(e for e in result['Exports'] if e['ObjectName'] == graph)['ScriptBytecode']
    lines = [render(result, op) for op in code]
    assert sum('G2SDKCanFireWeapon(' in line for line in lines) == 2
    assert sum('G2SDKHandleWeaponTrace(' in line for line in lines) == 2
    sites = [i for i, line in enumerate(lines) if 'G2SDKWeaponReloadStarted(' in line]
    assert len(sites) == 2
    for i in sites:
        region = lines[i - 14:i + 3]
        order = next(j for j, line in enumerate(region) if 'G2SDKWasReloading := Is_reloading?' in line)
        assert region[order + 1] == 'Is_reloading? := true'
        assert any('Not_PreBool(G2SDKWasReloading)' in line for line in region[order + 2:])
        assert 'EqualEqual_IntInt(Gun_type_number_current, 17)' in '\n'.join(region)
        assert 'G2SDKWeaponReloadStarted(weapon_in_used, Gun_type_number_current, Ammo_current_state)' in lines[i]
        assert lines[i + 1] == 'AOI_MMJ_skill_GunShield_reload(true)'


def test_fire_on_release_has_an_owned_player_callback():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import WEAPON_FIRE_ON_RELEASE, gameplay_callback, runtime_weapon_event_bindings

    owner = 'test.release'
    path = asset_namespace(owner)['unrealRoot'] + '/BP_Release.BP_Release_C'
    gun = f'{owner}:weapon/charged'
    component = {'attachTo': 'player', 'class': path, 'events': [WEAPON_FIRE_ON_RELEASE], 'weaponIds': [gun]}
    descriptor = SimpleNamespace(mod_id=owner, extensions={
        'g2runtime': {'version': 2, 'components': [component]}})
    callback = gameplay_callback(WEAPON_FIRE_ON_RELEASE)
    assert callback['inputs'] == (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoInMagazine', 'int'))
    assert callback['returns'] == ('ReturnValue', 'bool')
    assert runtime_weapon_event_bindings([descriptor], {gun: {'gunDataRow': 17}},
                                         WEAPON_FIRE_ON_RELEASE)['player'] == {17: path}


def test_reload_commit_reports_the_native_ammo_write_and_not_a_cancel():
    import json
    from pathlib import Path

    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_graph_layout import audit_graph
    from scripts.sdk_cooked_runtime_weapon_trace import extend_weapon_reload_committed
    from sdk.runtime import WEAPON_RELOAD_COMMITTED, gameplay_callback

    callback = gameplay_callback(WEAPON_RELOAD_COMMITTED)
    assert callback == {
        'name': 'G2SDKWeaponReloadCommitted',
        'inputs': (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoBefore', 'int'),
                   ('AmmoInMagazine', 'int'), ('AmmoInReserve', 'int')),
        'returns': None,
    }
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_weapon_reload_committed(asset, {}) is asset
    changed = extend_weapon_reload_committed(asset, {17: '/Game/Test/BP_Reload.BP_Reload_C'})
    name = 'ExecuteUbergraph_Player_BP_Child'
    assert audit_graph(changed, name)['exact']
    code = next(e['ScriptBytecode'] for e in changed['Exports'] if e['ObjectName'] == name)
    lines = [render(changed, op) for op in code]
    snapshots = [i for i, line in enumerate(lines)
                 if line.endswith('G2SDKMagazineBeforeReload := Ammo_current_state')]
    assert len(snapshots) == 10
    assert all(lines[i + 1].startswith('let Ammo_current_state := ') for i in snapshots)
    commits = [i for i, line in enumerate(lines) if 'G2SDKWeaponReloadCommitted(' in line]
    assert len(commits) == 8
    for i in commits:
        region = lines[i - 11:i + 1]
        assert 'save_ammo_mag_current_by_weapon()' in region
        assert 'UI_update_ammo_pack(Ammo_pack_current)' in region
        assert any('Greater_IntInt(Ammo_current_state, G2SDKMagazineBeforeReload)' in line for line in region)
        assert not any(line == 'Is_reloading? := false' for line in region)


def test_fire_on_release_reuses_native_edges_and_invalidates_pending_shots():
    import json
    from pathlib import Path

    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_graph_layout import audit_graph
    from scripts.sdk_cooked_runtime_events import FIRE_BINDINGS
    from scripts.sdk_cooked_runtime_weapon_release import extend_weapon_fire_on_release

    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    source = json.loads(stock.read_bytes())
    assert extend_weapon_fire_on_release(source, {}) is source
    changed = extend_weapon_fire_on_release(source, {17: '/Game/Test/BP_Release.BP_Release_C'})
    current = {export['ObjectName']: export for export in changed['Exports']}
    press, release = (name for name, _ in FIRE_BINDINGS.values())
    graph = 'ExecuteUbergraph_Player_BP_Child'
    for name in (press, release, graph):
        assert audit_graph(changed, name)['exact']
    begin, end = (current[name]['ScriptBytecode'] for name in (press, release))
    native_press, native_release = (current[name]['ScriptBytecode'][-3] for name in (press, release))
    assert begin.count(native_press) == 1 and end.count(native_press) == 1
    assert end.count(native_release) == 1 and end.index(native_press) < end.index(native_release)
    release_lines = [render(changed, op) for op in end]
    request = next(i for i, line in enumerate(release_lines) if 'G2SDKShouldFireOnRelease(' in line)
    assert any(x.startswith('G2SDKPendingFireComponent := none') for x in release_lines[:request])
    assert any('EqualEqual_ObjectObject(' in x for x in release_lines[:request])
    assert any('EqualEqual_ObjectObject(' in x for x in release_lines[request + 1:end.index(native_press)])
    assert 'if !(FireDelayComplete)' in '\n'.join(release_lines)
    code = current[graph]['ScriptBytecode']
    lines = [render(changed, op) for op in code]
    commits = [i for i,line in enumerate(lines) if line in ('Is_changeing_weapon? := true', 'Is_reloading? := true')
               or line.startswith(('Is_down? := ', 'handle_weapon := '))]
    assert len(commits) == 21
    assert all(lines[i + 1] == 'G2SDKPendingFireComponent := none' for i in commits)
    for index in commits:
        reset_row = code[index + 2]
        assert reset_row['Value']['New']['Path'] == ['G2SDKPendingFireRow']
        assert reset_row['Expression']['Value'] == -1


def test_bound_fire_event_keeps_native_input_and_guards_callback():
    import json
    from pathlib import Path

    from scripts.sdk_cooked_runtime_components import extend_runtime_components
    from scripts.sdk_cooked_runtime_events import FIRE_BINDINGS, extend_fire_input_events
    from scripts.sdk_cooked_graph_layout import audit_graph
    from sdk.asset_namespace import asset_namespace

    fixture = Path('build/Verification/SDK-Engineering/public-damage-camera-author'
                   '/fusion/source/stock/Player_BP_Child.uasset.json')
    if not fixture.is_file():
        pytest.skip('retail Cooked readback fixture is not installed')
    stock = json.loads(fixture.read_bytes())
    path = asset_namespace('test.owner')['unrealRoot'] + '/BP_Ability.BP_Ability_C'
    attached = extend_runtime_components(stock, [path])
    result = extend_fire_input_events(attached, {path: ('fire.pressed',)})
    source, changed = ({x['ObjectName']: x for x in a['Exports']} for a in (attached, result))
    press, release = (FIRE_BINDINGS[e][0] for e in ('fire.pressed', 'fire.released'))
    assert source[release] == changed[release]
    code = changed[press]['ScriptBytecode']
    assert code[:2] == source[press]['ScriptBytecode'][:2]
    assert [n['$type'].split('.')[-1].split(',')[0] for n in code[2:-2]] == [
        'EX_JumpIfNot', 'EX_LetObj', 'EX_JumpIfNot', 'EX_Context',
    ]
    assert audit_graph(result, press)['exact']
    assert changed[press] is not source[press]


def test_fire_callback_uses_cooked_blueprint_event_export_visibility():
    from scripts.sdk_cooked_runtime_events import verify_component_events

    callback = {'$type': 'UAssetAPI.ExportTypes.FunctionExport, UAssetAPI',
                'ObjectName': 'G2SDK_OnFirePressed', 'OuterIndex': 1,
                'ObjectFlags': 'RF_Public',
                'FunctionFlags': 'FUNC_BlueprintCallable, FUNC_BlueprintEvent',
                'ScriptBytecode': [{}], 'LoadedProperties': []}
    asset = {'Exports': [{'ObjectName': 'BP_Ability_C'}, callback]}
    path = '/Game/Author/BP_Ability.BP_Ability_C'
    verify_component_events(asset, path, ('fire.pressed',))
    callback['FunctionFlags'] += ', FUNC_Net'
    with pytest.raises(ValueError, match='local event'):
        verify_component_events(asset, path, ('fire.pressed',))


def test_damage_callbacks_have_typed_native_signatures():
    from sdk.runtime import gameplay_callback, gameplay_event

    before = gameplay_callback('damage.before')
    assert before['name'] == 'G2SDKDamageBefore'
    assert before['returns'] == ('ReturnValue', 'float')
    with pytest.raises(ValueError, match='Blueprint function'):
        gameplay_event('damage', 'damage.before')
    kill = gameplay_event('killed', 'kill.confirmed')
    assert [arg['name'] for arg in kill['params']['parameters']] == [
        'Victim', 'EnemyRow', 'DamageAmount', 'DamageType',
    ]
    assert kill['params']['parameters'][0]['type'] == {
        'category': 'object', 'sub_category_object': '/Script/Engine.Actor',
    }


def test_consumable_effect_event_has_one_native_byte_parameter():
    from sdk.runtime import gameplay_event
    from scripts.sdk_cooked_runtime_events import verify_component_events

    event = 'consumable.effect-applied'
    graph_node = gameplay_event('applied', event)
    assert graph_node['params'] == {
        'event_name': 'G2SDKConsumableEffectApplied',
        'parameters': [{'name': 'Kind', 'type': {'category': 'byte', 'sub_category_object': ''}}],
    }
    kind = {'$type': 'UAssetAPI.FieldTypes.FByteProperty, UAssetAPI',
            'Name': 'Kind', 'PropertyFlags': 'CPF_Parm', 'Enum': 0}
    callback = {'$type': 'UAssetAPI.ExportTypes.FunctionExport, UAssetAPI',
                'ObjectName': 'G2SDKConsumableEffectApplied', 'OuterIndex': 1,
                'ObjectFlags': 'RF_Public', 'FunctionFlags': 'FUNC_BlueprintEvent',
                'ScriptBytecode': [{}], 'LoadedProperties': [kind]}
    asset = {'Exports': [{'ObjectName': 'BP_Ability_C'}, callback]}
    path = '/Game/Author/BP_Ability.BP_Ability_C'
    verify_component_events(asset, path, (event,))
    kind['Enum'] = -1
    with pytest.raises(ValueError, match='Kind must have native type byte'):
        verify_component_events(asset, path, (event,))


def test_cooked_damage_callback_rejects_drift_in_parameter_types_and_return_slot():
    from scripts.sdk_cooked_runtime_events import verify_component_events

    def prop(kind, name, **extra):
        wire_kind = 'FGenericProperty' if kind == 'FFloatProperty' else kind
        return {'$type': 'UAssetAPI.FieldTypes.' + wire_kind + ', UAssetAPI',
                'SerializedType': kind[1:],
                'Name': name, 'PropertyFlags': 'CPF_Parm', **extra}

    output = prop('FFloatProperty', 'ReturnValue',
                  PropertyFlags='CPF_Parm, CPF_OutParm, CPF_ReturnParm')
    callback = {'$type': 'UAssetAPI.ExportTypes.FunctionExport, UAssetAPI',
                'ObjectName': 'G2SDKDamageBefore', 'OuterIndex': 1, 'ObjectFlags': 'RF_Public',
                'FunctionFlags': 'FUNC_BlueprintCallable, FUNC_Public', 'ScriptBytecode': [{}],
                'LoadedProperties': [
                    prop('FFloatProperty', 'BaseDamage'),
                    prop('FObjectProperty', 'DamageCauser', PropertyClass=-2),
                    prop('FObjectProperty', 'DamageType', PropertyClass=-3),
                    prop('FByteProperty', 'Channel', Enum=0), output,
                ]}
    asset = {'Exports': [{'ObjectName': 'BP_Ability_C'}, callback],
             'Imports': [{'ObjectName': '/Script/Engine', 'OuterIndex': 0, 'ClassName': 'Package'},
                         {'ObjectName': 'Actor', 'OuterIndex': -1, 'ClassName': 'Class'},
                         {'ObjectName': 'DamageType', 'OuterIndex': -1, 'ClassName': 'Class'}]}
    path = '/Game/Author/BP_Ability.BP_Ability_C'
    verify_component_events(asset, path, ('damage.before',))
    callback['LoadedProperties'][2]['PropertyClass'] = -2
    with pytest.raises(ValueError, match='DamageType'):
        verify_component_events(asset, path, ('damage.before',))
    callback['LoadedProperties'][2]['PropertyClass'] = -3
    output['PropertyFlags'] = 'CPF_Parm'
    with pytest.raises(ValueError, match='ReturnValue'):
        verify_component_events(asset, path, ('damage.before',))


def test_world_state_owns_component_and_preserves_frozen_slots():
    from sdk.asset_namespace import asset_namespace
    from sdk.content_lock import allocate
    from sdk.runtime import bind_world_state
    from sdk.talent_tree_build import LIMITS

    owner = 'test.owner'
    path = asset_namespace(owner)['unrealRoot'] + '/BP_Ability.BP_Ability_C'
    state_id = owner + ':world-state/counter'
    prior = allocate([state_id], LIMITS)
    disabled = allocate([], LIMITS, prior)
    assert disabled['tombstones'][state_id] == prior['slots'][state_id]
    assert allocate([state_id], LIMITS, disabled)['slots'] == prior['slots']

    entry = {'kind': 'world-state', 'slot': 1,
             'detail': {'component': path, 'property': 'SavedCounter',
                        'version': 1, 'default': 0}}
    runtime = {'player': [(path, 'owned.uasset')], 'companion': []}
    configs, components = bind_world_state({state_id: entry}, runtime)
    assert configs == {1: {'version': 1, 'default': 0}}
    assert components == {path: [{'id': 1, 'property': 'SavedCounter'}]}
    with pytest.raises(ValueError, match='owned'):
        bind_world_state({'different.mod:world-state/counter': entry}, runtime)
    with pytest.raises(ValueError, match='player'):
        bind_world_state({state_id: entry}, {'player': [], 'companion': runtime['player']})
    entry['detail']['version'] = True
    with pytest.raises(ValueError, match='version'):
        bind_world_state({state_id: entry}, runtime)
def test_daily_lifecycle_binds_only_registered_owned_quests():
    from types import SimpleNamespace
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import DAILY_LIFECYCLE, gameplay_event, runtime_daily_lifecycle_bindings

    owner = 'test.author'
    prefix = asset_namespace(owner)['unrealRoot']
    quest = f'{owner}:daily-quest/inspection'
    row = {'attachTo': 'player', 'class': f'{prefix}/BP_Daily.BP_Daily_C',
           'events': [DAILY_LIFECYCLE], 'dailyIds': [quest]}
    rows = [row]
    descriptor = SimpleNamespace(mod_id=owner, extensions={'g2runtime': {'version': 2, 'components': rows}})
    daily = {quest: {'runtimeId': 6001}}
    assert runtime_daily_lifecycle_bindings([descriptor], daily) == {6001: (quest, row['class'])}
    assert gameplay_event('quest_event', DAILY_LIFECYCLE)['params']['event_name'] == 'G2SDKDailyLifecycle'
    with pytest.raises(ValueError, match='registered and fused'):
        runtime_daily_lifecycle_bindings([descriptor], {})
    rows.append({**row, 'class': f'{prefix}/BP_Other.BP_Other_C'})
    with pytest.raises(ValueError, match='one lifecycle'):
        runtime_daily_lifecycle_bindings([descriptor], daily)
    rows.pop()
    row['attachTo'] = 'companion'
    with pytest.raises(ValueError, match='player component'):
        runtime_daily_lifecycle_bindings([descriptor], daily)
    row['attachTo'] = 'player'
    row['dailyIds'] = ['other.author:daily-quest/inspection']
    with pytest.raises(ValueError, match='owner'):
        runtime_daily_lifecycle_bindings([descriptor], daily)

def test_roll_request_is_bound_to_an_owned_character_and_runs_after_stock_guards():
    import json
    from pathlib import Path

    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import CHARACTER_ROLL_REQUEST, gameplay_callback, runtime_character_event_bindings
    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_blink_module import _export
    from scripts.sdk_cooked_character_roll import extend_character_roll_requests
    from scripts.sdk_cooked_graph_layout import audit_graph

    cid = 'example.roll:character/scout'
    path = asset_namespace('example.roll')['unrealRoot'] + '/BP_Evade.BP_Evade_C'
    descriptor = SimpleNamespace(mod_id='example.roll', extensions={'g2runtime': {'version': 2, 'components': [
        {'attachTo': 'player', 'class': path, 'events': [CHARACTER_ROLL_REQUEST], 'characterIds': [cid]},
    ]}})
    bindings = runtime_character_event_bindings([descriptor], {cid: {'ordinal': 6}}, CHARACTER_ROLL_REQUEST)
    assert bindings == {6: (cid, path)}
    assert gameplay_callback(CHARACTER_ROLL_REQUEST)['returns'] == ('ReturnValue', 'bool')
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_character_roll_requests(asset, {}) is asset
    changed = extend_character_roll_requests(asset, bindings)
    graph = 'ExecuteUbergraph_Player_BP_Child'
    assert audit_graph(changed, graph)['exact']
    code = _export(changed, graph)['ScriptBytecode']
    lines = [render(changed, op) for op in code]
    index, = [i for i, line in enumerate(lines) if 'G2SDKHandleRollRequest(' in line]
    assert 'move_F/B, move_L/R, IsSprinting' in lines[index]
    assert lines[index + 2] == 'pop' and lines[index + 3].startswith('push')
    assert lines.count('play_rolling()') == lines.count('play_sprint_rolling()') == 1


def test_locomotion_input_intercepts_only_jump_and_sprint_press():
    import json
    from pathlib import Path

    from sdk.runtime import CHARACTER_LOCOMOTION_INPUT, gameplay_callback
    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_blink_module import _export
    from scripts.sdk_cooked_character_roll import extend_character_locomotion_inputs
    from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph

    event = gameplay_callback(CHARACTER_LOCOMOTION_INPUT)
    assert event['returns'] == ('ReturnValue', 'bool')
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_character_locomotion_inputs(asset, {}) is asset
    changed = extend_character_locomotion_inputs(asset, {
        6: ('example.motion:character/scout', '/Game/G2SDK/Test/BP_Posture.BP_Posture_C'),
    })
    graph = 'ExecuteUbergraph_Player_BP_Child'
    assert audit_graph(changed, graph)['exact']
    layout = capture_graph(changed, graph)
    code = _export(changed, graph)['ScriptBytecode']
    lines = [render(changed, op) for op in code]
    address = {layout[id(op)][0]: i for i, op in enumerate(code)}
    for action, wrapper, press, release, first_stock_op in (
        ('jump', 'Jump', 8, 9, 'NotEqual_ByteByte(character_type, 0)'),
        ('sprint', 'Sprint', 10, 11, 'Sprint_press := true'),
    ):
        start = _export(changed, f'InpActEvt_{wrapper}_K2Node_InputActionEvent_{press}')['ScriptBytecode'][1]
        end = _export(changed, f'InpActEvt_{wrapper}_K2Node_InputActionEvent_{release}')['ScriptBytecode'][1]
        first = address[start['Parameters'][0]['Value']]
        last = address[end['Parameters'][0]['Value']]
        native = next(i for i in range(first + 1, last) if first_stock_op in lines[i])
        callback, = [i for i in range(first, native) if 'G2SDKHandleLocomotionInput(' in lines[i]]
        assert f'"{action}"' in lines[callback]
        assert lines[callback + 2] == 'pop'
        assert 'K2Node_InputActionEvent_Key_' in lines[first]
        assert 'K2Node_InputActionEvent_Key_' in lines[last]
    assert sum('G2SDKHandleLocomotionInput(' in line for line in lines) == 2


def test_movement_speed_scales_only_regular_native_speed_exits():
    import json
    from pathlib import Path

    from sdk.runtime import CHARACTER_MOVEMENT_SPEED, gameplay_callback
    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_blink_module import _export
    from scripts.sdk_cooked_character_speed import (
        MOVEMENT_SPEED_GRAPH, SPEED_FIELDS, extend_character_movement_speed,
    )
    from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph

    assert gameplay_callback(CHARACTER_MOVEMENT_SPEED)['returns'] == ('ReturnValue', 'float')
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_character_movement_speed(asset, {}) is asset
    cid = 'example.motion:character/scout'
    bindings = {6: (cid, '/Game/G2SDK/Test/BP_Posture.BP_Posture_C')}
    changed = extend_character_movement_speed(asset, bindings)
    assert audit_graph(changed, MOVEMENT_SPEED_GRAPH)['exact']
    layout = capture_graph(changed, MOVEMENT_SPEED_GRAPH)
    code = _export(changed, MOVEMENT_SPEED_GRAPH)['ScriptBytecode']
    end = layout[id(code[-2])][0]
    lines = [render(changed, op) for op in code]
    assert sum('G2SDKGetMovementSpeedMultiplier(' in line for line in lines) == 1
    scale_index = next(i for i, line in enumerate(lines) if 'G2SDKGetMovementSpeedMultiplier(' in line)
    for field in SPEED_FIELDS:
        assert sum(line.startswith(f'let {field} := Multiply_FloatFloat({field},') for line in lines) == 1
    normal, scripted = set(), set()
    for i, line in enumerate(lines[:scale_index]):
        if line.startswith('let move_speed_crouch_aim := ') and lines[i + 1].startswith('goto '):
            targets = normal if 'CallFunc_Multiply_' in line else scripted
            targets.add(code[i + 1]['CodeOffset'])
    assert len(normal) == 1 and end not in normal
    assert scripted == {end}


def test_character_action_state_preserves_native_tick_and_recovery_adapter():
    import json
    from pathlib import Path

    from sdk.runtime import CHARACTER_ACTION_STATE, CHARACTER_RECOVERY, gameplay_callback
    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_blink_module import _export
    from scripts.sdk_cooked_character_action_state import extend_character_action_state
    from scripts.sdk_cooked_graph_layout import audit_graph
    from scripts.sdk_cooked_runtime_recovery import TICK, extend_recovery_requests

    assert gameplay_callback(CHARACTER_ACTION_STATE)['name'] == 'G2SDKOnCharacterActionState'
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_character_action_state(asset, {}) is asset
    path = '/Game/G2SDK/Test/BP_Posture.BP_Posture_C'
    asset = extend_recovery_requests(asset, {path: (CHARACTER_RECOVERY,)}, target='player')
    changed = extend_character_action_state(asset, {6: ('example.motion:character/scout', path)}, speed_roles={6})
    assert audit_graph(changed, TICK)['exact']
    lines = [render(changed, op) for op in _export(changed, TICK)['ScriptBytecode']]
    assert lines[1].startswith('call(')
    state, = [i for i, line in enumerate(lines) if 'G2SDKOnCharacterActionState(' in line]
    assert any('G2SDKActionStatePublished' in line and 'NotEqual_IntInt' in line for line in lines[2:state])
    assert all(any(flag in line for line in lines[2:state]) for flag in ('Is_down?', 'Is_death?', 'Is_down/GetUp_anim'))
    refresh, = [i for i, line in enumerate(lines) if line == 'CC_player_update_movement_speed()']
    assert state < refresh < next(i for i, line in enumerate(lines) if 'G2SDKRequestCharacterRecovery(' in line)


def test_character_dot_cleanse_uses_native_cleanup_after_a_true_request():
    import json
    from pathlib import Path

    from sdk.runtime import CHARACTER_DOT_CLEANSE, gameplay_callback
    from scripts.r71_ammo_shoot_bytecode import render
    from scripts.sdk_cooked_blink_module import _export
    from scripts.sdk_cooked_character_cleanse import extend_character_dot_cleanse
    from scripts.sdk_cooked_graph_layout import audit_graph

    event = gameplay_callback(CHARACTER_DOT_CLEANSE)
    assert event['returns'] == ('ReturnValue', 'bool')
    stock = Path('build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/'
                 'fusion/source/stock/Player_BP_Child.uasset.json')
    if not stock.is_file():
        pytest.skip('verified retail player decode unavailable')
    asset = json.loads(stock.read_bytes())
    assert extend_character_dot_cleanse(asset, {}) is asset
    mod = extend_character_dot_cleanse(asset, {6: (
        'example.cleanse:character/scout', '/Game/G2SDK/Test/BP_Cleanse.BP_Cleanse_C',
    )})
    assert audit_graph(mod, 'ReceiveTick')['exact']
    graph = 'ExecuteUbergraph_Player_BP_Child'
    assert _export(mod, graph)['ScriptBytecode'] == _export(asset, graph)['ScriptBytecode']
    lines = [render(mod, op) for op in _export(mod, 'ReceiveTick')['ScriptBytecode']]
    request, = [i for i, line in enumerate(lines) if 'G2SDKRequestDotCleanse(' in line]
    cleanup, = [i for i, line in enumerate(lines) if line == 'DOT_remove_all_dot()']
    assert 1 < request < cleanup
    assert any('if !(G2SDKDotCleanseRequested)' in s for s in lines[request:cleanup])
    assert any('EqualEqual_ByteByte(character_type, 6)' in s for s in lines[:request])


def test_character_skill_links_only_the_owning_fused_character():
    from sdk.asset_namespace import asset_namespace
    from sdk.runtime import CHARACTER_SKILL, gameplay_callback, runtime_character_skill_bindings

    owner = 'test.author'
    role = f'{owner}:character/explorer'
    prefix = asset_namespace(owner)['unrealRoot']
    row = {'attachTo': 'player', 'class': f'{prefix}/BP_Ability.BP_Ability_C',
           'events': [CHARACTER_SKILL], 'characterIds': [role]}
    author = SimpleNamespace(mod_id=owner, extensions={'g2runtime': {'version': 2, 'components': [row]}})
    assert gameplay_callback(CHARACTER_SKILL)['returns'] == ('ReturnValue', 'float')
    assert runtime_character_skill_bindings([author], {role: {'ordinal': 6}}) == {6: (role, row['class'])}
    with pytest.raises(ValueError, match='registered and fused'):
        runtime_character_skill_bindings([author], {role: {'ordinal': 0}})
    row['attachTo'] = 'companion'
    with pytest.raises(ValueError, match='player component'):
        runtime_character_skill_bindings([author], {role: {'ordinal': 6}})

