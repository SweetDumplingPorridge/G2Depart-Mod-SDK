"""Register standard character profiles in the enemy's incoming damage path.

The stock function leaves its output float at zero for unknown character IDs.
Normalize only its comparison operands; never change attacker identity or the
enemy's authored monster/resistance branches. Shared API lookup covers both
controlled players and AI companions.
"""
from copy import deepcopy

from scripts.r7_heavy_dualammo_common import type_name
from scripts.sdk_cooked_character_player_support import _profile
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function

FUNCTION = 'set_DMG_rate_script'
PACKAGE = 'G2_depart/Content/AA_actor_1/00_actor/MG_AI_enemy_slasher_main.uasset'


def extend_enemy_damage(enemy, profiles):
    if not isinstance(profiles, dict) or not all(
        type(role) is int and 6 <= role <= 254
        and type(donor) is int and 0 <= donor <= 5
        for role, donor in profiles.items()
    ):
        raise ValueError('invalid enemy damage profiles')
    result = deepcopy(enemy)
    if not profiles:
        return result
    functions = [e for e in result['Exports'] if e['ObjectName'] == FUNCTION]
    if len(functions) != 1:
        raise ValueError('missing or duplicate enemy damage function')
    comparisons = []
    for root in functions[0]['ScriptBytecode']:
        if type_name(root) != 'EX_LetBool':
            continue
        call = root['AssignmentExpression']
        if type_name(call) != 'EX_CallMath':
            continue
        args = call.get('Parameters', [])
        if len(args) != 2 or type_name(args[0]) != 'EX_Context':
            continue
        context = args[0]
        field = context['ContextExpression'].get('Variable', {}).get('New', {})
        if field.get('Path') != ['character_type']:
            continue
        reference = context['ObjectExpression'].get('Variable', {}).get('New', {}).get('Path')
        index = call.get('StackNode', 0)
        if not (reference == ['CallFunc_API_get_player_main_player_main_REF']
                and index < 0
                and result['Imports'][-index - 1]['ObjectName'] == 'NotEqual_ByteByte'
                and type_name(args[1]) == 'EX_ByteConst'):
            raise ValueError('enemy damage attacker comparator drift')
        comparisons.append(call)
    if [call['Parameters'][1]['Value'] for call in comparisons] != list(range(6)):
        raise ValueError('enemy damage requires six native attacker role comparisons')

    def mutate(_function):
        for call in comparisons:
            call['Parameters'][0] = _profile(call['Parameters'][0], profiles)

    rewrite_vm_function(result, FUNCTION, mutate)
    return result
