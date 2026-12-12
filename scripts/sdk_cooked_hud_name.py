"""Route both localized combat name branches without changing native labels."""
from copy import deepcopy

from scripts.sdk_cooked_hud_portrait import C, GRAPH, PREFIX, _routes, audit_player_asset, rewrite_vm_function

_NAMES = (('AYA', 'Shameimaru'), ('MOMIJI', 'Inubashiri'), ('NUE', 'houjuu'),
          ('YUUKA', 'Kazami'), ('TENSHI', 'Hinanawi'), ('REISEN', 'Udongein Inaba'))


def _text(label):
    return {'$type': PREFIX + 'EX_TextConst, UAssetAPI', 'Value': {
        '$type': 'UAssetAPI.Kismet.Bytecode.FScriptText, UAssetAPI',
        'TextLiteralType': 'InvariantText',
        'InvariantLiteralString': {'$type': PREFIX + 'EX_UnicodeStringConst, UAssetAPI', 'Value': label},
        'LocalizedSource': None, 'LocalizedKey': None, 'LocalizedNamespace': None,
        'LiteralString': None, 'StringTableAsset': None, 'StringTableId': None, 'StringTableKey': None}}


def make_text_switch(selector, donor, original, entries):
    if type(donor) is not int or not 0 <= donor < 6:
        raise ValueError('invalid donor')
    terms = {donor: deepcopy(original)}
    for key, label in entries:
        if (type(key) is not int or key in terms or not 6 <= key <= 254 or
                not isinstance(label, str) or not label.strip() or '\x00' in label):
            raise ValueError('invalid HUD name binding')
        terms[key] = _text(label)
    return {'$type': PREFIX + 'EX_SwitchValue, UAssetAPI', 'IndexTerm': deepcopy(selector),
            'EndGotoOffset': 0, 'DefaultTerm': deepcopy(original),
            'Cases': [{'$type': PREFIX + 'FKismetSwitchCase, UAssetAPI', 'NextOffset': 0,
                       'CaseIndexValueTerm': {'$type': PREFIX + 'EX_ByteConst, UAssetAPI', 'Value': key},
                       'CaseTerm': term} for key, term in sorted(terms.items())]}


def _apply(asset, labels, verify):
    code = next(e for e in asset['Exports'] if e['ObjectName'] == GRAPH)['ScriptBytecode']
    for donor, _, selector, entries, _ in _routes(asset, labels):
        for branch, expected in enumerate(_NAMES[donor]):
            node = code[109 + donor * 21 + branch * 6]
            call = node.get('ContextExpression', {})
            if (C.variable_name(node.get('ObjectExpression')) != ('TextBlock_player_name', 'TextBlock_player_name_2')[branch]
                    or call.get('VirtualFunctionName') != 'SetText' or len(call.get('Parameters', [])) != 1):
                raise ValueError('unsupported HUD name setter')
            params = call['Parameters']
            old = params[0]['DefaultTerm'] if verify else params[0]
            if C.type_name(old) != 'EX_TextConst' or old['Value']['LocalizedSource']['Value'] != expected:
                raise ValueError('unexpected HUD donor label')
            switch = make_text_switch(selector, donor, old, entries)
            if branch:
                for case in switch['Cases'][1:]:
                    case['CaseTerm'] = _text('')
            if not verify:
                params[0] = switch
                continue
            actual = params[0]
            if C.type_name(actual) != 'EX_SwitchValue' or actual['IndexTerm'] != selector:
                raise ValueError('HUD name selector changed')
            for left, right in zip(actual['Cases'], switch['Cases'], strict=True):
                if any(left[k] != right[k] for k in ('CaseIndexValueTerm', 'CaseTerm')):
                    raise ValueError('HUD name binding changed')


def bind_hud_names(asset, labels):
    rewrite_vm_function(asset, GRAPH, lambda _: _apply(asset, labels, False))
    verify_hud_names(asset, labels)


def verify_hud_names(asset, labels):
    if not audit_player_asset(asset, GRAPH)['exact']:
        raise ValueError('invalid HUD name VM offsets')
    _apply(asset, labels, True)
