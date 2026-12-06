"""Read-only clarification of selected pollutant and cost criteria."""
from copy import deepcopy
import re

from clicomap.reporting.integrated_policy_tradeoff import COSTS, build

from .conversation_parse import SPECIES_PATTERNS


OPEN = '감축량과 비용 절충 비교'
BACK = '원래 정책 결과로 돌아가기'
ALL = '각 기준 함께 보기'
_MARK = re.compile(r'절충|파레토|(?:같이|함께|동시에|나란히)\s*(?:비교|봐|보여)')
_COST = re.compile(r'비용|총지출|총사업비')
_GROSS = re.compile(r'총\s*(?:지출|사업비)')
_NET = re.compile(r'순\s*현재\s*비용')
_UNSUPPORTED = re.compile(r'(?<![a-z0-9])(?:CO[2₂]|N[2₂]O|CH[4₄]|O[3₃]|온실가스|이산화탄소|메탄|오존)(?![a-z0-9])', re.I)
_NON_EMISSIONS = re.compile(r'농도|건강|노출|사회적|편익|B/C|형평|(?:톤|t|kg)당|보조금|공공지원|실제\s*(?:총)?사업비', re.I)
_EDIT = re.compile(r'새\s*질문|처음부터|다른\s*정책|(?:바꿔|바꾸|변경|추가|빼고|제외|재계산)|'
                   r'20\d{2}-\d{1,2}-\d{1,2}|\d\s*(?:[천백십]?만\s*)?(?:억|원|%|년|월|일|kg|톤)|'
                   r'(?:목표|예산|기간|지역)\s*(?:을|를|도)?\s*(?:늘|줄|설정|조정)', re.I)
_ALIASES = {item: re.compile(r'(?<![a-z0-9])(?:' + pattern + r')(?![a-z0-9.])', re.I)
            for item, pattern in SPECIES_PATTERNS.items()}
_JOIN = re.compile(r'(?:(?:만|으로|기준|이랑|랑|하고|그리고|와|과|및|요|볼게요|비교|감축량)|[\s,·?!.])+')
_PRIORITY = re.compile(r'(.+?)\s*(?:감축(?:량)?\s*)?(?:을|를)?\s*우선[?!.]?')


def supports(result):
    doc = (result or {}).get('document') or {}
    return doc.get('kind') == 'integrated_policy_comparison' and sum(row['id'] != 'baseline' for row in doc['candidates']) > 1


def scope_for(result, state):
    scope = (state or {}).get('policy_tradeoff')
    if (not isinstance(scope, dict) or not supports(result) or scope.get('seal') != result['seal']
            or not isinstance(scope.get('pollutants'), list)
            or any(not isinstance(item, str) or item not in _ALIASES for item in scope['pollutants'])
            or len(set(scope['pollutants'])) != len(scope['pollutants'])
            or scope.get('basis') not in (None, *COSTS) or scope.get('priority') not in (None, 'cost', *scope['pollutants'])):
        return None
    return scope


def _species(text):
    matches = sorted((found.start(), found.end(), item) for item, pattern in _ALIASES.items() for found in pattern.finditer(text))
    return list(dict.fromkeys(item for _, _, item in matches)), matches


def _only_species(text, matches):
    last, parts = 0, []
    for start, end, _ in matches:
        parts.append(text[last:start])
        last = end
    return not _JOIN.sub('', ''.join(parts) + text[last:])


def command(pollutants, basis):
    return ' · '.join(pollutants) + f'와 {COSTS[basis][1]} 절충 비교'


def requested(text, old):
    if _NON_EMISSIONS.search(text) or _EDIT.search(text):
        return None
    if old and text == BACK:
        return {'back': True}
    if text == OPEN:
        return dict(pollutants=[], basis='net', priority=None)
    if old and text == ALL:
        return dict(old, priority=None)
    pollutants, matches = _species(text)
    gross, net = bool(_GROSS.search(text)), bool(_NET.search(text))
    if old and (pick := _PRIORITY.fullmatch(text)):
        if _COST.fullmatch(pick[1]) or _GROSS.fullmatch(pick[1]) or _NET.fullmatch(pick[1]):
            return dict(old, priority='cost', basis='gross' if gross else 'net' if net else old['basis'])
        if len(pollutants) == 1 and pollutants[0] in old['pollutants']:
            return dict(old, priority=pollutants[0])
        return None
    unsupported = _UNSUPPORTED.search(text)
    if (_MARK.search(text) and (_COST.search(text) or pollutants or unsupported)
            or len(pollutants) > 1 and _COST.search(text) and '비교' in text):
        scope = dict(pollutants=pollutants, basis=None if gross and net else 'gross' if gross else 'net', priority=None)
        if unsupported:
            scope['unsupported'] = unsupported[0]
        return scope
    if old and pollutants and _only_species(text, matches):
        return dict(pollutants=pollutants, priority=None, basis=old['basis'])
    if old and (gross or net) and re.fullmatch(r'(?:총\s*(?:지출|사업비)|순\s*현재\s*비용)\s*(?:만|으로|기준(?:으로)?|보기)?[?!.]?', text):
        return dict(old, basis='gross' if gross else 'net')
    return None


def review(doc, scope):
    if item := scope.get('unsupported'):
        return dict(prompt=f'{item}는 이 계산의 배출 원장에 없습니다. 비교할 물질을 다시 골라 주세요.')
    if not scope['pollutants']:
        return dict(prompt='어느 물질의 배출 감축량을 비용과 비교할까요? 여러 물질을 함께 고를 수 있습니다.')
    if scope['basis'] is None:
        return dict(prompt='비교 순위는 총지출과 순현재비용 중 어느 쪽을 기준으로 볼까요? 기존 예산 판정은 총지출 기준을 유지합니다.')
    return build(doc, scope['pollutants'], scope['basis'], scope['priority'])


def summarize(value):
    if 'prompt' in value:
        return value['prompt']
    rows, frontier = value['rows'], value['frontier']
    scope = ' · '.join(value['pollutants']) + ' 감축량과 ' + value['cost_label']
    pending = value['pending']
    if not frontier:
        detail = next((row for row in rows if row['status'] == 'pending'), None)
        if detail:
            return f'{scope}을 함께 비교할 후보가 아직 없습니다. {detail["name"]}의 ' + ' · '.join(detail['issues']) + ' 자료를 확인해 주세요.'
        return f'{scope}을 비교할 때 기존 예산과 감축 목표를 충족한 후보가 없습니다.'
    names = ', '.join(rows[index - 1]['name'] for index in (value['best'] or frontier))
    text = f'{scope}을 함께 보면 비교 가능한 절충 후보는 {len(frontier)}개입니다.'
    if value['best']:
        criterion = value['cost_label'] + ' 최소' if value['priority'] == 'cost' else value['priority'] + ' 감축 우선'
        text += f' {criterion} 기준의 우선 검토 후보는 {names}입니다.'
    else:
        text += f' {names}입니다.'
    if pending:
        text += f' 자료 확인이 필요한 후보 {pending}개가 있어 전체 우선순위는 보류합니다.'
    if len(frontier) > 1 and not value['best'] and len({(*rows[i-1]['amounts'].values(), rows[i-1]['cost']) for i in frontier}) > 1:
        text += ' 비용과 물질별 감축량 중 어떤 기준을 우선할까요?'
    return text


def try_respond(state, text, resources):
    if not state or state.get('clarification'):
        return None
    result = state.get('result')
    if not supports(result) or state.get('route') != 'comparison':
        return None
    old = scope_for(result, state)
    scope = requested(text, old)
    if not scope:
        return None
    from .conversation import _say
    from .conversation_models import validate_result
    from .region_intake import resolve

    doc = result['document']
    region, issue = resolve(text, resources['regions'])
    if issue or region and region != doc['request']['region']:
        return None
    validate_result(result)
    updated = deepcopy(state)
    updated['messages'].append(dict(role='user', content=text))
    if scope.get('back'):
        updated.pop('policy_tradeoff', None)
        return _say(updated, '같은 계산 기록의 원래 정책 결과를 열었습니다.')
    updated['policy_tradeoff'] = dict(scope, seal=result['seal'])
    return _say(updated, summarize(review(doc, scope)))
