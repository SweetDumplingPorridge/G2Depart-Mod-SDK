from types import SimpleNamespace

import pytest

from mods.save_infrastructure.backend import NativeSaveMenuError, inspect_native_save_menu


def write_bank(folder, bank, slot, header=b'GVAS'):
    path = folder / f'GG_save_{bank}_{slot}.sav'
    path.write_bytes(header + b'fixture')
    return path


def test_menu_lists_real_pairs_and_one_empty_slot(tmp_path):
    for slot in (0, 13, 27):
        for bank in ('D', 'S'):
            write_bank(tmp_path, bank, slot)
    protected = ('GG_save_D_AI_5.sav', 'GG_save_S_ACHI.sav', 'GG_save_S_NGBU_0.sav',
                 'GG_save_D_BK_999.sav', 'GG_save_S_9.sav.bak')
    for name in protected:
        (tmp_path / name).write_bytes(b'untouched')
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    slots = inspect_native_save_menu(tmp_path)

    assert [(slot.slot_id, slot.status, slot.actions) for slot in slots] == [
        (0, 'occupied', ('continue', 'recycle', 'backup')),
        (13, 'occupied', ('continue', 'recycle', 'backup')),
        (27, 'occupied', ('continue', 'recycle', 'backup')),
        (1, 'empty', ('new_game',)),
    ]
    assert slots[1].route.dynamic_slot_name == 'GG_save_D_13'
    assert slots[1].route.static_slot_name == 'GG_save_S_13'
    assert slots[1].route.user_index == 0
    assert slots[1].route.gameplay_slot_id == 13
    assert slots[-1].route.static_slot_name == 'GG_save_S_1'
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_partial_invalid_or_alias_banks_reserve_slot_without_actions(tmp_path):
    write_bank(tmp_path, 'D', 0)
    write_bank(tmp_path, 'D', 1)
    write_bank(tmp_path, 'S', 1, b'BAD!')
    (tmp_path / 'GG_save_D_2.sav').mkdir()
    (tmp_path / 'GG_SAVE_S_3.SAV').write_bytes(b'GVASfixture')
    write_bank(tmp_path, 'S', '004')

    slots = inspect_native_save_menu(tmp_path)

    assert [(slot.slot_id, slot.status) for slot in slots] == [
        (0, 'partial'), (1, 'unavailable'), (2, 'unavailable'),
        (3, 'unavailable'), (4, 'unavailable'), (5, 'empty'),
    ]
    assert all(not slot.actions and slot.route is None for slot in slots[:-1])


def test_no_manual_ten_slot_cap(tmp_path):
    for slot in range(12):
        for bank in ('D', 'S'):
            write_bank(tmp_path, bank, slot)
    slots = inspect_native_save_menu(tmp_path)
    assert len(slots) == 13 and slots[-1].slot_id == 12


def test_rejects_relative_nonlocal_and_non_directory_roots(tmp_path):
    file = tmp_path / 'file.sav'
    file.write_bytes(b'GVAS')
    for root in ('relative', r'\\host\share\saves', file):
        with pytest.raises(NativeSaveMenuError):
            inspect_native_save_menu(root)


def test_rejects_reparse_points_without_opening_them(tmp_path, monkeypatch):
    from mods.save_infrastructure import backend as native_save_menu

    original_lstat = native_save_menu.Path.lstat
    target = write_bank(tmp_path, 'D', 0)
    write_bank(tmp_path, 'S', 0)

    def simulate_reparse_point(path):
        if path in (target, tmp_path / 'linked_root'):
            return SimpleNamespace(st_file_attributes=0x400, st_mode=0)
        return original_lstat(path)

    monkeypatch.setattr(native_save_menu.Path, 'lstat', simulate_reparse_point)
    slots = inspect_native_save_menu(tmp_path)
    assert (slots[0].status, slots[0].actions) == ('unavailable', ())
    with pytest.raises(NativeSaveMenuError, match='reparse'):
        inspect_native_save_menu(tmp_path / 'linked_root')


def test_backup_verifies_selected_pair_and_refuses_to_overwrite(tmp_path):
    from frameworks.native_save_pair import decode_native_save_pair
    from mods.save_infrastructure.backend import backup_native_save_slot

    folder = tmp_path / 'saves'
    folder.mkdir()
    for slot in (0, 8):
        for bank in ('D', 'S'):
            write_bank(folder, bank, slot).write_bytes(f'GVAS{bank}{slot}'.encode())
    archive = tmp_path / 'eight.g2pair'
    snapshot = backup_native_save_slot(folder, 8, archive)
    assert snapshot.slot_id == 8
    assert decode_native_save_pair(archive.read_bytes()) == {'dynamic': b'GVASD8', 'static': b'GVASS8'}
    with pytest.raises(NativeSaveMenuError, match='already exists'):
        backup_native_save_slot(folder, 0, archive)
    with pytest.raises(NativeSaveMenuError, match='outside'):
        backup_native_save_slot(folder, 8, folder / 'eight.g2pair')
    assert decode_native_save_pair(archive.read_bytes())['dynamic'] == b'GVASD8'


def test_backup_refuses_pair_changed_between_bank_reads(tmp_path, monkeypatch):
    from mods.save_infrastructure import backend

    folder = tmp_path / 'saves'
    folder.mkdir()
    dynamic = write_bank(folder, 'D', 8)
    static = write_bank(folder, 'S', 8)
    read = backend._read_native_bank

    def read_with_update(path):
        if path == static:
            dynamic.write_bytes(b'GVASchanges before static read')
        return read(path)

    monkeypatch.setattr(backend, '_read_native_bank', read_with_update)
    archive = tmp_path / 'eight.g2pair'
    with pytest.raises(NativeSaveMenuError, match='changed'):
        backend.backup_native_save_slot(folder, 8, archive)
    assert not archive.exists()


def test_recycle_reports_partial_and_retains_inheritance_bank(tmp_path):
    from mods.save_infrastructure.backend import recycle_native_save_slot

    folder = tmp_path / 'saves'
    folder.mkdir()
    fake_bin = tmp_path / 'fake-bin'
    fake_bin.mkdir()
    dynamic = write_bank(folder, 'D', 8)
    static = write_bank(folder, 'S', 8)
    inherited = folder / 'GG_save_S_NGBU_8.sav'
    inherited.write_bytes(b'shared')

    def fake_recycle(bank):
        if bank == static:
            raise OSError('Recycle Bin unavailable')
        bank.rename(fake_bin / bank.name)

    result = recycle_native_save_slot(folder, 8, recycle=fake_recycle)

    assert result.status == 'partial'
    assert result.recycled == (dynamic.name,)
    assert result.unconfirmed == (static.name,)
    assert 'unavailable' in result.error
    assert (fake_bin / dynamic.name).read_bytes() == b'GVASfixture'
    assert set(tmp_path.iterdir()) == {folder, fake_bin}
    assert inherited.read_bytes() == b'shared'
    assert not dynamic.exists() and static.is_file()


def test_recycle_without_complete_pair_never_calls_shell(tmp_path):
    from mods.save_infrastructure.backend import recycle_native_save_slot

    write_bank(tmp_path, 'D', 2)
    with pytest.raises(NativeSaveMenuError, match='complete numbered pair'):
        recycle_native_save_slot(tmp_path, 2, recycle=lambda _: pytest.fail('adapter called'))


def test_recycle_reports_bank_change_before_moving_either_bank(tmp_path, monkeypatch):
    from mods.save_infrastructure import backend as native_save_menu

    for bank in ('D', 'S'):
        write_bank(tmp_path, bank, 2)
    selected = native_save_menu._read_native_bank
    calls = 0

    def changed_on_recheck(path):
        nonlocal calls
        calls += 1
        data = selected(path)
        return data + b'changed' if calls == 4 else data

    monkeypatch.setattr(native_save_menu, '_read_native_bank', changed_on_recheck)
    result = native_save_menu.recycle_native_save_slot(tmp_path, 2, recycle=lambda _: pytest.fail('adapter called'))
    assert result.status == 'failed'
    assert result.recycled == ()
    assert result.unconfirmed == ('GG_save_D_2.sav', 'GG_save_S_2.sav')
