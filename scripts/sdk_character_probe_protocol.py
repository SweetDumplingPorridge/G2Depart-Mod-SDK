"""Dedicated diagnostic bank protocol; never interprets a normal world as a probe."""
from datetime import datetime, timezone
import json
import math
import struct
from pathlib import Path
from mods.save_infrastructure.broker import _decode_fields, DYNAMIC_CLASS_PATH

CLASS_PATH = DYNAMIC_CLASS_PATH
SLOT = 'G2SDK_CharacterProbe'
MAGIC = 0x47325052
MAGIC_FIELD = 'Point_skill_current_AYA'
CURRENT_FLOATS = dict(zip(('remaining', 'maximum', 'before', 'cost', 'lastMaximum', 'staggerDamage'),
                         ('HP_current_AYA', 'HP_current_MMJ', 'HP_current_NUE', 'HP_current_YUK', 'HP_current_TEN', 'HP_current_RES')))
PREVIOUS_FLOATS = {key: value.replace('HP_current_', 'Armor_current_') for key, value in CURRENT_FLOATS.items()}
CURRENT_FLOATS.update(health='AI_HP_current_AYA', healthMaximum='AI_armor_current_AYA')
PREVIOUS_FLOATS.update(health='AI_HP_current_MMJ', healthMaximum='AI_armor_current_MMJ')
CURRENT_INTS = dict(zip(('level', 'role', 'vit', 'sequence', 'lastEvent', 'costCalls'),
                       ('LV_current_AYA', 'LV_current_MMJ', 'LV_current_NUE', 'LV_current_RES', 'LV_current_TEN', 'LV_current_YUK')))
CURRENT_INTS.update(staggerCalls='Point_skill_total_AYA', resetCalls='Point_state_total_AYA',
                    resistanceAnimation='Point_state_current_AYA', resistanceDisabled='Point_state_current_MMJ',
                    resistanceInvulnerable='Point_state_current_NUE', gameBeginning='Point_state_current_YUK',
                    lastStaggerABS='Point_state_current_TEN')
CURRENT_INTS['isDown'] = 'Point_state_current_RES'
PREVIOUS_INTS = dict(zip(('level', 'role', 'vit', 'sequence', 'lastEvent', 'costCalls'),
                        ('EXP_current_AYA', 'EXP_current_MMJ', 'EXP_current_NUE', 'EXP_current_RES', 'EXP_current_TEN', 'EXP_current_YUK')))
COLUMNS = {**dict.fromkeys([*CURRENT_FLOATS.values(), *PREVIOUS_FLOATS.values(), *PREVIOUS_INTS.values()], 'FloatProperty'),
           **dict.fromkeys([*CURRENT_INTS.values(), MAGIC_FIELD], 'IntProperty')}


def normalize_v6_vit(snapshot):
    """Compatibility for v6's raw FloatProperty copied into an integer column.

    State_VIT is a native float. Keep the original bits so corrected exports
    remain auditable, including old JSONL records. No gameplay value changes.
    """
    result = dict(snapshot)
    if 'vitRawBits' not in result:
        bits = int(result.get('vit', 0))
        result['vitRawBits'] = bits
        result['vit'] = struct.unpack('<f', struct.pack('<I', bits & 0xffffffff))[0]
        if not math.isfinite(result['vit']):
            raise ValueError('non-finite legacy VIT value')
    return result


def decode_probe(data, defaults):
    fields = dict(defaults)
    fields.update(_decode_fields(data, CLASS_PATH, {k: (kind, None) for k, kind in COLUMNS.items()}))
    if fields.get(MAGIC_FIELD) != MAGIC:
        raise ValueError('not a marked SDK character diagnostic bank')
    def snapshot(floats, ints):
        result = {key: float(fields.get(name, 0)) for key, name in floats.items()}
        result.update({key: int(fields.get(name, 0)) for key, name in ints.items()})
        if any(not math.isfinite(v) for v in result.values()):
            raise ValueError('non-finite diagnostic value')
        return normalize_v6_vit(result)
    return dict(schema='g2sdk.character-probe.v1',
                current=snapshot(CURRENT_FLOATS, CURRENT_INTS),
                previous=snapshot(PREVIOUS_FLOATS, PREVIOUS_INTS),
                eventKinds={'0': 'none', '1': 'normal-endurance-cost', '2': 'stagger-montage',
                            '3': 'resistance-mode-reset', '4': 'test-full-heal'})


def append_probe(path, snapshot, *, source_sha256):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = dict(timestamp=datetime.now(timezone.utc).isoformat(), sourceSha256=source_sha256, **snapshot)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
