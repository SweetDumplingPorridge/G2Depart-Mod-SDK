"""Parallel worlds autosave in place; legacy history is preserved."""
import pytest
from frameworks.save_framework import SaveRepository, SaveError, _mods_snapshot

def test_repeated_autosaves_update_only_the_selected_world(tmp_path):
    repo=SaveRepository(tmp_path/'repo')
    repo.save_manual(1,b'new run')
    repo.save_manual(2,b'graduated world')
    for tick in range(20):
        result=repo.autosave(str(tick).encode(),world_slot='manual-001')
        assert result.slot_id=='manual-001'
    assert repo.read_slot('manual-001').payload==b'19'
    assert repo.read_slot('manual-002').payload==b'graduated world'
    assert len(repo.list_slots())==2
    assert not list(repo.slots_dir.glob('auto-*.g2sav'))
    assert not list(repo.backups_dir.rglob('*.g2sav'))

def test_switch_and_reopen_preserve_each_world_progress(tmp_path):
    root=tmp_path/'repo';repo=SaveRepository(root)
    repo.save_manual(1,b'A');repo.save_manual(2,b'B')
    repo.autosave(b'A next',world_slot='manual-001')
    repo.autosave(b'B next',world_slot='manual-002')
    reopened=SaveRepository(root)
    assert reopened.read_slot('manual-001').payload==b'A next'
    assert reopened.read_slot('manual-002').payload==b'B next'

@pytest.mark.parametrize('target',['manual-999','auto-0001','../manual-001'])
def test_autosave_requires_an_existing_world(tmp_path,target):
    repo=SaveRepository(tmp_path/'repo');repo.save_manual(1,b'keep')
    with pytest.raises(SaveError):repo.autosave(b'bad',world_slot=target)
    assert repo.read_slot('manual-001').payload==b'keep'
    assert len(repo.list_slots())==1

def test_legacy_auto_archives_are_not_pruned_by_recovery_or_new_saves(tmp_path):
    repo=SaveRepository(tmp_path/'repo');repo.save_manual(1,b'world')
    with repo.writer():
        for seq in range(1,13):repo._write_slot('autosave',seq,str(seq).encode(),_mods_snapshot(None))
    before={p.name:p.read_bytes() for p in repo.slots_dir.glob('auto-*.g2sav')}
    repo.recover();repo.autosave(b'updated',world_slot='manual-001')
    assert before=={p.name:p.read_bytes() for p in repo.slots_dir.glob('auto-*.g2sav')}

def test_failed_autosave_preserves_the_previous_world_state(tmp_path):
    repo=SaveRepository(tmp_path/'repo');repo.save_manual(1,b'old')
    def fail(stage,path):
        if stage=='slot-after-replace':raise RuntimeError('injected failure')
    repo.fault_hook=fail
    with pytest.raises(RuntimeError):repo.autosave(b'new',world_slot='manual-001')
    repo.fault_hook=None
    assert repo.read_slot('manual-001').payload==b'old'


@pytest.mark.parametrize("replace_profile", [False, True])
def test_autosave_keeps_world_mod_profile_unless_explicitly_replaced(tmp_path, replace_profile):
    from frameworks.save_framework import ModProfile

    repo = SaveRepository(tmp_path / "repo")
    original = ModProfile(profile_id="world-original", game_version="1.0.0").effective()
    replacement = ModProfile(profile_id="world-updated", game_version="1.0.0").effective()
    repo.save_manual(1, b"old", mods=original)
    repo.save_manual(2, b"other", mods=original)
    options = {"mods": replacement} if replace_profile else {}
    repo.autosave(b"new", world_slot="manual-001", **options)
    expected = replacement if replace_profile else original
    assert repo.read_slot("manual-001").mods == expected.to_snapshot()
    assert repo.read_slot("manual-002").mods == original.to_snapshot()
