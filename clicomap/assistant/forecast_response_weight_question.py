"""Read explicit burden weights without editing a sealed policy scenario."""
from fractions import Fraction
from itertools import combinations
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_response_weight import MAX_WEIGHT, review


OPEN = '기준일 미대응과 기준 밖 시행 부담 비교'
FROM_BASE = '기존 일정에서 부담 비교'
BACK = '기존 대응 일정과 비용 보기'
SWITCHES = '순위가 바뀌는 배수 보기'
PEAK = '놓친 날의 최고 관측 농도 비교'
ASK = '기준 밖 시행 1일에 비해 기준일 미대응 1일의 부담을 몇 배로 볼까요? 예를 들어 “2배”라고 알려주세요.'
_HIGH = (r'(?:고농도(?:일)?|기준\s*해당일|기준일)(?:에|을|를)?\s*(?:미대응(?:한\s*날)?|놓치(?:는\s*(?:게|것|날)|면)|'
         r'대응(?:을)?\s*(?:못한|못하는\s*(?:게|것)|하지\s*못한)\s*(?:날)?)')
_NORMAL = r'(?:평상시|평소|기준\s*밖)(?:에)?\s*(?:시행|대응)(?:하는\s*(?:게|것|날)|일)?(?:\s*1\s*일)?'
_WORDS = {'한': '1', '두': '2', '세': '3', '네': '4', '다섯': '5', '열': '10'}
_RATIO = rf'(?P<ratio>[+-]?\d{{1,4}}(?:\.\d{{1,2}})?|{"|".join(_WORDS)})\s*배'
_TAIL = (r'(?:\s*(?:더\s*)?(?:큰\s*)?(?:부담(?:으로|이면|이라고\s*보면)?|무겁게|중요하게))?'
         r'\s*(?:라면|면|로(?:\s*바꾸면)?|로\s*보면|로\s*(?:비교|계산)(?:해\s*줘(?:요)?)?|이요|요)?'
         r'(?:\s*[,，]?\s*(?:어떤\s*(?:예보|경보)(?:가|를)?\s*(?:나아|쓸까|좋아|골라\s*줘)|'
         r'뭐가\s*(?:나아|좋아)|비교해\s*줘)(?:요)?)?[.!?。？！]?$')
_FULL = re.compile(rf'^(?:(?:그럼|그러면)\s*)?{_HIGH}(?:은|이|을)?\s*(?:1\s*일)?\s*(?:의\s*부담(?:이|을)?\s*)?'
                   rf'{_NORMAL}\s*(?:의\s*부담)?\s*(?:보다|대비)\s*{_RATIO}{_TAIL}')
_SHORT = re.compile(rf'^(?:(?:그럼|그러면)\s*)?{_RATIO}{_TAIL}')
_SAME = re.compile(r'^(?:(?:그럼|그러면)\s*)?같은\s*(?:예산|조건|시행안|공지(?:일)?\s*후보)(?:에서|으로)\s*[,，]?\s*')
_OTHER_CHANGE = re.compile(r'예산|지급|개월|년도|20\d{2}\s*(?=[-./년])|운영일|기간|날짜|감축|편익|건강|원(?:으로|\s*이상|\s*이하)|'
                           r'(?:최소|최대)\s*\d+\s*일|\d+\s*일\s*(?:이상|이하)|'
                           r'비교하지|그만|취소|말고|제외|새\s*질문|처음부터|퍼센트|%')
_SWITCH = re.compile(r'(?:그럼\s*)?(?:몇\s*배부터|어느\s*배수에서)\s*(?:순위가\s*)?'
                     r'(?:바뀌어|달라져)(?:요)?[.!?。？！]?')


_PEAK = re.compile(
    r'(?:(?:그럼|그러면)\s*)?(?:고농도일\s*(?:중|가운데)\s*)?'
    r'(?:놓친|미대응(?:한)?|대응(?:을)?\s*(?:하지\s*)?못한)\s*(?:날|기준일)(?:의|\s*중(?:에)?)?\s*'
    r'(?:최고|최대|가장\s*높은|가장\s*높았던)\s*(?:관측\s*)?(?:농도|PM\s*2[.]5)'
    r'(?:도|는|를)?\s*(?:비교(?:해\s*줘(?:요)?)?|알려\s*줘(?:요)?|보여\s*줘(?:요)?|뭐야|얼마야)?[.!?。？！]?'
)


def _choice(raw):
    raw = _WORDS.get(raw, raw)
    weight = Fraction(raw)
    return dict(response_weight=True, ratio=raw if 0 <= weight <= MAX_WEIGHT else None,
                issue=None if 0 <= weight <= MAX_WEIGHT else f'0~{MAX_WEIGHT:,}배 사이의 값을 알려주세요.')


def requested(text, previous=None):
    text = text.strip()
    if text in (OPEN, FROM_BASE):
        return dict(response_weight=True, ratio=None, issue=None)
    active = (previous or {}).get('response_weight')
    if text == PEAK or _PEAK.fullmatch(text):
        peak = dict(previous or {}, response_weight=True, missed_peak=True, ratio=(previous or {}).get('ratio'),
                    switches=False, compare_notice_dates=False, issue=None)
        peak.pop('notice_day', None)
        peak.pop('missed_day', None)
        return peak
    if active and previous.get('ratio') is not None and (text == SWITCHES or _SWITCH.fullmatch(text)):
        result = dict(previous, switches=True, missed_peak=False)
        result.pop('notice_day', None)
        result.pop('missed_day', None)
        return result
    text = _SAME.sub('', text)
    if _OTHER_CHANGE.search(text):
        return None
    if match := _FULL.fullmatch(text):
        return _choice(match['ratio'])
    if active and (match := _SHORT.fullmatch(text)):
        return _choice(match['ratio'])
    if re.search(_HIGH, text) and re.search(_NORMAL, text) and re.search(r'부담|가중|배', text):
        return dict(response_weight=True, ratio=None, issue=None)
    return None


def caption(value):
    if value.denominator == 1:
        return str(value.numerator)
    scaled = value * 100
    if scaled.denominator == 1:
        return f'{scaled.numerator // 100}.{scaled.numerator % 100:02d}'.rstrip('0')
    return str(value)


def weight_label(value):
    exact = caption(value)
    return f'약 {float(value):.3g}배 ({exact}배)' if '/' in exact else exact + '배'


def label(row):
    return f'{row["label"]} · {RESPONSE_RULES[row["rule"]]}'


def plan_label(group):
    parts = [group['plan']]
    if group['release']:
        parts.append('시작일 전액' if group['release'] == 'upfront' else '지정 지급')
    if group['calendar']:
        parts.append('기간 내 매일' if group['calendar'] == 'open' else '지정 운영일')
    return ' · '.join(parts)


def peak_label(row):
    peak = row.get('peak')
    if peak is None:
        return '미대응 없음' if row['missed'] == 0 else '관측 근거 부족'
    dates = peak['date'] + (f' 외 {peak["days"] - 1}일' if peak['days'] > 1 else '')
    return f'{peak["observed"]:.1f}µg/m³ ({dates})'


def _peak_value(row):
    return row['peak']['observed'] if row['peak'] else -1


def peak_pair(rows):
    matched = [(abs(_peak_value(a) - _peak_value(b)), a, b) for a, b in combinations(rows, 2)
               if (a['missed'], a['ordinary'], a['spent_krw']) == (b['missed'], b['ordinary'], b['spent_krw'])]
    if matched and (witness := max(matched, key=lambda item: item[0]))[0] > 0:
        return witness[1], witness[2]
    ordered = sorted(rows, key=_peak_value)
    return ordered[0], ordered[-1]


def summary(replay, scope):
    peak_view = scope.get('missed_peak')
    if scope['ratio'] is None and not peak_view:
        return scope['issue'] or ASK
    try:
        result = review(replay, Fraction(scope['ratio']) if scope['ratio'] is not None else None, rules=scope.get('rules'))
    except ValueError as exc:
        return str(exc)
    group = result['groups'][0]
    if peak_view:
        first, second = peak_pair(group['rows'])
        matched = all(first[key] == second[key] for key in ('missed', 'ordinary', 'spent_krw'))
        controls = '미대응·기준 밖 대응 일수와 집행액이 같습니다. ' if matched else ''
        return (f'{plan_label(group)}의 같은 관측 날짜와 예산으로 비교했습니다. ' + controls +
                f'{label(first)} ({peak_label(first)}), {label(second)} ({peak_label(second)})입니다.')
    if scope.get('switches'):
        if not group['crossings']:
            return f'{plan_label(group)}에서 0배를 초과하는 검토 범위에는 최저 점수인 예보·경보가 바뀌는 배수가 없습니다.'
        points = ', '.join(weight_label(row['weight']) for row in group['crossings'])
        return f'{plan_label(group)}의 최저 점수가 동률이 되는 전환점은 {points}입니다. 전환점 양쪽에서 유리한 조합이 달라집니다.'
    winner = group['leaders'][0]
    lead = f'{plan_label(group)}에서 {caption(result["weight"])}배로 비교했습니다.'
    if len(group['leaders']) > 1:
        return f'{lead} 부담 점수 {caption(winner["score"])}점으로 {len(group["leaders"])}개가 공동 최저입니다.'
    return (f'{lead} {label(winner)}의 부담 점수가 {caption(winner["score"])}점으로 가장 낮습니다. '
            f'기준일 미대응 {winner["missed"]}일, 기준 밖 대응 {winner["ordinary"]}일입니다.')
