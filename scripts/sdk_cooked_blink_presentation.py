"""Pure AYA animation expressions for blink, without AYA skill gameplay.

The original montage and its underlying sequence have no serialized Notifies.
The sequence enables root motion: callers MUST stop this specific montage with
zero blend time before restoring movement, including interrupted blink exits.
Only the observed AYA skeleton/profile is supported by this helper.
"""
from copy import deepcopy
import math

from scripts.sdk_character_action_audit import expression_size
from scripts import r7_heavy_dualammo_common as C

MONTAGE = '/Game/player_character_BP/01_aya_F/montage/skill/Frank_RPG_Dual_Combo07_5_Montage'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _op(kind, **fields):
    return {'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.' + kind + ', UAssetAPI', **fields}


def _empty_pointer():
    return {'$type': 'UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI',
            'New': {'$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI',
                    'Path': [], 'ResolvedOwner': 0}}


def _context(target, body):
    return _op('EX_Context', ObjectExpression=deepcopy(target),
               Offset=expression_size(body), PropertyType=0,
               RValuePointer=_empty_pointer(), ContextExpression=body)


def _native(asset, name):
    found = []
    for i, item in enumerate(asset['Imports']):
        outer = item.get('OuterIndex', 0)
        if item['ObjectName'] == name and item['ClassName'] == 'Function' and outer < 0:
            owner = asset['Imports'][-outer - 1]
            if owner['ObjectName'] in ('SkeletalMeshComponent', 'AnimInstance'):
                found.append(-i - 1)
    _require(len(found) == 1, 'missing or ambiguous native animation import: ' + name)
    return found[0]


def build_blink_presentation(player, *, action_profile=0, play_rate=1.0):
    """Return ``start``/``stop`` statement lists for the caller's function body.

    Expressions contain no Ubergraph locals or absolute branch addresses and
    require no added imports/properties. The original asset is never mutated.
    This establishes AST binding only; visible animation remains an L4 check.
    """
    _require(type(action_profile) is int and action_profile == 0,
             'blink presentation only verifies AYA profile 0')
    _require(type(play_rate) in (int, float) and math.isfinite(play_rate)
             and 0 < play_rate <= 20, 'invalid blink presentation play rate')
    graphs = [e for e in player['Exports'] if e.get('ObjectName') == 'ExecuteUbergraph_Player_BP_Child']
    _require(len(graphs) == 1, 'missing Player graph')
    # Anchor to the observed original AYA skill's GetAnimInstance donor, not a
    # mutable root index or a new function's graph-local variables.
    donors = [n for n in graphs[0]['ScriptBytecode']
              if C.type_name(n) == 'EX_LetObj'
              and n.get('VariableExpression', {}).get('Variable', {}).get('New', {}).get('Path')
              == ['CallFunc_GetAnimInstance_ReturnValue_31']]
    _require(len(donors) == 1, 'missing or ambiguous AYA animation donor')
    donor = donors[0]['AssignmentExpression']
    _require(C.type_name(donor) == 'EX_Context'
             and C.type_name(donor['ObjectExpression']) == 'EX_InstanceVariable'
             and donor['ObjectExpression']['Variable']['New']['Path'] == ['Mesh']
             and donor['ObjectExpression']['Variable']['New']['ResolvedOwner'] < 0,
             'AYA animation donor no longer uses inherited Mesh')
    getter = donor['ContextExpression']
    _require(C.type_name(getter) == 'EX_FinalFunction'
             and getter['StackNode'] == _native(player, 'GetAnimInstance')
             and getter['Parameters'] == [], 'unverified AYA animation instance getter')
    instance = _context(donor['ObjectExpression'], deepcopy(getter))
    packages = [-i - 1 for i, item in enumerate(player['Imports'])
                if item['ObjectName'] == MONTAGE and item['OuterIndex'] == 0]
    _require(len(packages) == 1, 'missing or ambiguous AYA montage package')
    montages = [-i - 1 for i, item in enumerate(player['Imports'])
                if item['ObjectName'] == MONTAGE.rsplit('/', 1)[-1]
                and item['OuterIndex'] == packages[0] and item['ClassName'] == 'AnimMontage']
    _require(len(montages) == 1, 'missing or ambiguous AYA montage object')
    montage = _op('EX_ObjectConst', Value=montages[0])
    play = _op('EX_FinalFunction', StackNode=_native(player, 'Montage_Play'), Parameters=[
        deepcopy(montage), _op('EX_FloatConst', Value=float(play_rate)),
        _op('EX_ByteConst', Value=1), _op('EX_FloatConst', Value='+0'), _op('EX_False')])
    stop = _op('EX_FinalFunction', StackNode=_native(player, 'Montage_Stop'), Parameters=[
        _op('EX_FloatConst', Value='+0'), deepcopy(montage)])
    return dict(start=[_context(instance, play)], stop=[_context(instance, stop)],
                requiredPackages=[MONTAGE], rootMotionEnabledInSource=True,
                stopMustPrecedeMovementRestore=True,
                skeletonPackage='/Game/AA_actor_2/01_aya_04/aya_06_Skeleton')
