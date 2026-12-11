"""Tool-free declaration authoring with strict source validation."""
import importlib
import json
import pytest
from sdk.author_cli import DRAFT_TARGET, main
from manager.g2mod_manager.content_packages import compile_package_registry
from manager.g2mod_manager.container import inspect_container
from sdk.content_lock import KINDS

def source_document():
    return {'sourceVersion': 1, 'id': 'mod.alpha', 'name': 'Daily tasks', 'version': '1.0.0',
            'target': DRAFT_TARGET, 'registrations': [{
                'id': 'mod.alpha:daily-quest/first', 'kind': 'daily-quest',
                'detail': {'schemaVersion': 1, 'displayName': 'Daily', 'description': 'Defeat enemies',
                           'objective': {'type': 'kill-hostiles', 'count': 7},
                           'rewards': {'experience': 1, 'credits': 2, 'research': 3, 'ammo': 4}}}]}

@pytest.fixture
def inputs(tmp_path):
    source = tmp_path / 'g2mod.source.json'
    source.write_text(json.dumps(source_document()), encoding='utf-8')
    return source, tmp_path / 'daily.g2mod'

def module():
    return importlib.import_module('sdk.daily_quest_package')

def test_roundtrip_without_tools(inputs):
    mod = module()
    source, output = inputs
    result = mod.package_daily_quest_mod(source.parent, output)
    verified = inspect_container(output)
    assert verified.payloads == ('payload/declarations.json',)
    assert result['sha256'] == verified.descriptor.artifact_sha256
    assert result['runtime'] == 'NOT_RUN' and result['readiness']['game_claim'] is False
    assert not output.with_suffix('.authoring').exists()
    with pytest.raises(ValueError):
        mod.package_daily_quest_mod(source, output)


def test_public_package_carries_talent_tree_and_custom_provider(inputs, capfd):
    source, output = inputs
    document = source_document()
    tree_id = 'mod.alpha:talent-tree/training'
    provider_id = 'mod.alpha:condition/at-training-ground'
    document['registrations'] += [
        {'id': tree_id, 'kind': 'talent-tree', 'detail': {
            'name': 'Training', 'conditions': {provider_id: {'type': 'map-is', 'name': 'MP_036_HV_main'}},
        }},
        {'id': 'mod.alpha:talent/training', 'kind': 'talent', 'detail': {
            'category': tree_id, 'floor': 1, 'maxLevel': 1, 'cost': 1,
            'name': 'Training', 'description': 'Training', 'gains': {'s03_HP_max_gain%': 0.1},
            'requires': None, 'unlock': {'type': 'custom', 'id': provider_id},
        }},
    ]
    source.write_text(json.dumps(document), encoding='utf-8')

    assert main(['package', str(source), '--declarations-only', '--output', str(output)]) == 0
    assert json.loads(capfd.readouterr().out)['ok']
    registry, inspection = compile_package_registry([output], dict.fromkeys(KINDS, 8))
    assert inspection[0].payloads == ('payload/declarations.json',)
    contents = registry['contents']
    assert contents[tree_id]['detail']['conditions'] == document['registrations'][1]['detail']['conditions']
    assert contents['mod.alpha:talent/training']['detail']['unlock']['id'] == provider_id


def test_public_package_roundtrips_all_content_families(inputs, capfd):
    source, output = inputs
    document = source_document()
    owner = 'fresh.mixed-author'
    daily = document['registrations'][0]
    daily['id'] = f'{owner}:daily-quest/patrol'
    document['id'] = owner
    document['name'] = 'Mixed author example'
    weapon_id = f'{owner}:weapon/scout-rifle'
    tree_id = f'{owner}:talent-tree/training'
    document['registrations'] += [
        {'id': f'{owner}:character/scout', 'kind': 'character', 'detail': {
            'displayName': 'Scout', 'actionProfile': 'aya',
            'meshVariants': [{'body': '/Game/Example/Scout.Scout'}] * 3,
        }},
        {'id': weapon_id, 'kind': 'weapon', 'detail': {
            'displayCN': '侦察步枪', 'displayEN': 'Scout Rifle',
            'donorGunDataRow': 1, 'donorGunSelectRow': 7, 'donorHandRow': 2, 'donorScaleRow': 2,
        }},
        {'id': f'{owner}:attachment/scout-mag', 'kind': 'attachment', 'detail': {
            'weaponId': weapon_id, 'donorAttachRow': 22, 'displayName': 'Scout Magazine',
            'description': 'A spare magazine', 'researchPoints': 30,
        }},
        {'id': tree_id, 'kind': 'talent-tree', 'detail': {'name': 'Training'}},
        {'id': f'{owner}:talent/training', 'kind': 'talent', 'detail': {
            'category': tree_id, 'floor': 1, 'maxLevel': 1, 'cost': 1,
            'name': 'Training', 'description': 'Training', 'gains': {'s03_HP_max_gain%': 0.1},
            'requires': None, 'unlock': {'type': 'quest-complete', 'quest': daily['id']},
        }},
    ]
    source.write_text(json.dumps(document), encoding='utf-8')

    assert main(['package', str(source), '--declarations-only', '--output', str(output)]) == 0
    result = json.loads(capfd.readouterr().out)
    assert result['runtime'] == 'NOT_RUN'
    assert result['payload_type'] == 'sdk-declarations'
    registry, (inspection,) = compile_package_registry([output], dict.fromkeys(KINDS, 8))
    assert inspection.payloads == ('payload/declarations.json',)
    assert set(registry['contents']) == {item['id'] for item in document['registrations']}
    for item in document['registrations']:
        record = registry['contents'][item['id']]
        assert (record['kind'], record['detail']) == (item['kind'], item['detail'])
        assert record['provenance']['modId'] == owner
        assert record['provenance']['artifactSha256'] == result['sha256']


@pytest.mark.parametrize('change', ['empty', 'kind', 'owner', 'detail'])
def test_invalid_source_creates_no_output(inputs, change):
    mod = module()
    source, output = inputs
    document = source_document()
    if change == 'empty':
        document['registrations'] = []
    elif change == 'kind':
        document['registrations'][0].update(kind='weapon', id='mod.alpha:weapon/first')
    elif change == 'owner':
        document['registrations'][0]['id'] = 'mod.beta:daily-quest/first'
    else:
        document['registrations'][0]['detail']['objective']['count'] = 0
    source.write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(ValueError):
        mod.package_daily_quest_mod(source, output)
    assert not output.exists()

def test_traversal_and_symlink_rejected(inputs):
    mod = module()
    source, output = inputs
    with pytest.raises(ValueError):
        mod.package_daily_quest_mod(source, output.parent / '..' / 'escape.g2mod')
    link = source.parent / 'linked'
    try:
        link.symlink_to(source.parent, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation unavailable')
    with pytest.raises(ValueError):
        mod.package_daily_quest_mod(link, output)
