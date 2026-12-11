"""Bind independent skill-tree names and visual styles in the stock tooltip."""
from copy import deepcopy

from scripts.r7_merged_cooked_common import function_export, switches_in, verify_blueprint_structure
from scripts.sdk_cooked_blink_module import _op
from scripts.sdk_cooked_graph_layout import capture_graph, relocate_graph


_UPDATE = 'update_info'
_LABEL = 28
_TINT = 78


def extend_independent_talent_tooltip(asset, tree_bindings):
    """Extend the native class label and tint selectors with registered ordinals."""
    labels = {}
    for binding in tree_bindings.values():
        ordinal = binding['ordinal']
        name = binding['name']
        if (type(ordinal) is not int or not 6 <= ordinal <= 254 or ordinal in labels
                or binding['member'] != f'spell_class_Enum::NewEnumerator{ordinal}'
                or not isinstance(name, str) or not name.strip() or '\0' in name):
            raise ValueError('invalid independent skill-tree tooltip binding')
        labels[ordinal] = name

    result = deepcopy(asset)
    if not labels:
        return result
    before = capture_graph(result, _UPDATE)
    code = function_export(result, _UPDATE)['ScriptBytecode']
    for index, local in ((_LABEL, '___byte_Variable_1'), (_TINT, '___byte_Variable')):
        selector, = switches_in(code[index])
        if (selector['IndexTerm']['Variable']['New']['Path'] != [local]
                or [c['CaseIndexValueTerm']['Value'] for c in selector['Cases']] != list(range(6))):
            raise ValueError('stock skill-tree tooltip selector changed')
        for ordinal, label in sorted(labels.items()):
            # Use the original support color for custom passive categories.
            case = deepcopy(selector['Cases'][3])
            case['CaseIndexValueTerm']['Value'] = ordinal
            if index == _LABEL:
                text = deepcopy(code[19]['Expression'])
                data = text['Value']
                if data['TextLiteralType'] != 'LocalizedText':
                    raise ValueError('stock skill-tree tooltip text donor changed')
                data.update(TextLiteralType='InvariantText',
                            InvariantLiteralString=_op('EX_UnicodeStringConst', Value=label),
                            LocalizedSource=None, LocalizedKey=None, LocalizedNamespace=None)
                case['CaseTerm'] = text
            selector['Cases'].append(case)
    relocate_graph(result, _UPDATE, before)
    verify_blueprint_structure(result)
    return result
