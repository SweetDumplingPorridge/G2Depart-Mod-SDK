"""Public daily build preflight and real declaration-to-runtime composition."""
import copy
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from sdk.daily_quest_build import build_daily_quest_candidate, compile_daily_quest_packages

ROOT = Path(__file__).resolve().parents[2]
STOCK = ROOT / 'build/Verification/SDK-Engineering/daily-quest-stock/json'


def package(tmp_path, owner, count=2):
    declaration = {'schema': 'g2.sdk-content.v1', 'registrations': [{
        'id': owner + ':daily-quest/patrol', 'kind': 'daily-quest', 'detail': {
            'schemaVersion': 1, 'displayName': owner + ' 清理', 'description': '正常事件推进',
            'objective': {'type': 'kill-hostiles', 'count': count},
            'rewards': {'experience': 0, 'credits': 123, 'research': 0, 'ammo': 0},
        }}]}
    data = json.dumps(declaration, ensure_ascii=False).encode()
    member = 'payload/declarations.json'
    manifest = {'formatVersion': 1, 'id': owner, 'name': owner, 'version': '1.0.0',
                'target': {'gameId': 'g2depart', 'gameVersion': '>=1.0.52 <1.0.53',
                           'engineVersion': '4.27', 'pakVersion': 'V11'},
                'files': [{'path': member, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}],
                'payloads': [{'type': 'sdk-declarations', 'path': member}],
                'extensions': {'g2sdk': declaration}}
    path = tmp_path / (owner + '.g2mod')
    with zipfile.ZipFile(path, 'x') as archive:
        archive.writestr('g2mod.json', json.dumps(manifest))
        archive.writestr(member, data)
    return path


@pytest.fixture(scope='module')
def sources():
    paths = {'questTable': STOCK / 'Table_quest_main.json',
             'poolTable': STOCK / 'Table_quest_day_random_info.json',
             'rewardTable': STOCK / 'Table_day_quest_bunos.json',
             'player': ROOT / 'build/Verification/SDK-Engineering/save-stock/json/Player_BP_Child.json'}
    return {key: json.loads(path.read_bytes()) for key, path in paths.items()}


def test_two_physical_declarations_compile_to_one_runtime(tmp_path, sources):
    first, second = package(tmp_path, 'mod.alpha'), package(tmp_path, 'mod.beta', 3)
    before = copy.deepcopy(sources)
    result = compile_daily_quest_packages([first, second], sources)
    reordered = compile_daily_quest_packages([second, first], sources)
    assert result == reordered
    assert sources == before
    assert set(result['bindings']) == {'mod.alpha:daily-quest/patrol', 'mod.beta:daily-quest/patrol'}
    assert len(result['assets']) == 4
    assert result['game'] == 'PENDING'
    lock = result['registry']['contentLock']
    retained = compile_daily_quest_packages([second], sources, previous=lock)
    assert retained['bindings']['mod.beta:daily-quest/patrol'] == result['bindings']['mod.beta:daily-quest/patrol']
    assert 'mod.alpha:daily-quest/patrol' in retained['registry']['contentLock']['tombstones']


def test_invalid_stock_stops_before_output_is_created(tmp_path):
    stock, repak, gui = (tmp_path / name for name in ('stock.pak', 'repak.exe', 'gui.exe'))
    for path in (stock, repak, gui):
        path.write_bytes(b'invalid')
    out = tmp_path / 'candidate'
    with pytest.raises(ValueError, match='(?i)(digest|sha|fingerprint)'):
        build_daily_quest_candidate([], stock_pak=stock, output=out, repak_path=repak, uassetgui_path=gui)
    assert not out.exists()


def test_existing_output_is_preserved(tmp_path):
    out = tmp_path / 'candidate'
    out.mkdir()
    marker = out / 'keep.txt'
    marker.write_text('existing evidence')
    with pytest.raises(ValueError, match='(?i)(fresh|exist|new)'):
        build_daily_quest_candidate([], stock_pak=tmp_path / 'missing', output=out,
                                    repak_path=tmp_path / 'repak', uassetgui_path=tmp_path / 'gui')
    assert marker.read_text() == 'existing evidence'
