"""Ground a burden comparison in the active notice candidates and a single amount."""
from copy import deepcopy
from fractions import Fraction
import re

from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_advance_commitment import ADVANCE
from clicomap.reporting.forecast_notice_response_weight import review
from clicomap.reporting.forecast_notice_weight_dates import compare, default_pair

from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import read_cost
from .forecast_response_weight_question import ASK, caption, peak_label, weight_label


CURRENT = '기존 예산으로 부담 비교'
MINIMUM = '최소 충족 예산으로 부담 비교'
EXACT = '부담 비교에는 범위 안의 총예산 한 금액을 알려주세요.'
DATES = '동률인 공지일 조합의 대응 날짜 비교'
_DATES = re.compile(r'(?:(?:그럼|그러면)\s*)?(?:동률(?:인|이\s*된)?\s*)?(?:두\s*)?'
                    r'(?:공지(?:일)?\s*)?(?:후보|조합)(?:은|는|의|끼리)?\s*(?:실제\s*)?'
                    r'(?:시행|대응)\s*(?:일|날짜)(?:도|가|를)?\s*'
                    r'(?:같아(?:요)?|같나요|다른가요|비교(?:해\s*줘(?:요)?)?|차이(?:를\s*보여줘)?)[.!?。？！]?')
_HEAD = r'(?:(?:그럼|그러면)\s*)?(?:(?:부담\s*비교(?:에서|에는)?|이\s*비교에서)\s*)?'
_AMOUNT = re.compile(_HEAD + rf'(?:총\s*)?(?:예산(?:은|을|이|는)?\s*)?(?P<money>{MONEY_NUM}\s*(?:원|억))'
                     r'\s*(?:으로|로|이요|요)?\s*(?:비교해\s*줘(?:요)?|바꾸면)?[.!?。？！]?$')
_EXPLICIT = re.compile(_HEAD + r'(?:총\s*)?예산\s*(?:은|을|이|는)?')


def supports(choice):
    settings = (choice or {}).get('action_rule_review', {})
    advance = settings.get('advance') or {}
    return bool(settings.get('view') == 'advance' and advance.get('notice_query') and advance.get('notice_search_query'))


def _advance(choice):
    return choice['action_rule_review']['advance']


def date_reply(text, previous):
    if previous and previous.get('notice_weight') and (text == DATES or _DATES.fullmatch(text)):
        result = dict(previous, compare_notice_dates=True, switches=False, missed_peak=False)
        result.pop('notice_day', None)
        return result
    return None


def budget_reply(text, previous):
    if not previous or not previous.get('notice_weight'):
        return None
    parent = _advance(previous['previous_choice'])
    if parent.get('notice_budget') is None:
        return None
    text = text.strip()
    previous = dict(previous)
    previous.pop('combined_issue', None)
    previous.pop('edit_evidence', None)
    if text in (CURRENT, '기존 예산으로', '현재 예산으로'):
        return dict(previous, notice_amount='current', budget_issue=None, switches=False)
    if text in (MINIMUM, '최소 충족 예산으로', '최소 예산으로'):
        return dict(previous, notice_amount='minimum', budget_issue=None, switches=False)
    if match := _AMOUNT.fullmatch(text):
        amount, issue = read_cost('예산 ' + match['money'], '예산')
        return dict(previous, notice_amount=amount, budget_issue=issue, switches=False)
    if _EXPLICIT.match(text) and ('부담' in text or previous.get('notice_amount') is None) and '까지' not in text:
        return dict(previous, notice_amount=None, budget_issue=EXACT, switches=False)
    return None


def prepare(doc, scope, parent, previous, resolver):
    result = dict(scope, notice_weight=True, previous_choice=parent)
    old = previous or {}
    for key in ('notice_amount', 'budget_issue'):
        result.setdefault(key, old.get(key))
    limit = _advance(parent).get('notice_budget')
    amount = result['notice_amount']
    if limit is None:
        result['notice_amount'] = 'current'
    elif type(amount) is int and amount > limit:
        result.update(notice_amount=None, budget_issue=f'{limit:,}원 이하에서 비교할 총예산을 알려주세요.')
    elif amount == 'minimum':
        status, value, _ = resolver(doc, parent)
        bounds = value.get('notice_search', {}).get('budget_review') if status == 'advance' else None
        if bounds is None:
            result.update(notice_amount=None, budget_issue=value if status == 'prompt' else EXACT)
        elif (minimum := bounds['minimum']) is None:
            result.update(notice_amount=None, budget_issue='검토 범위에 목표를 충족한 예산이 없습니다. 비교할 총예산을 직접 골라 주세요.')
        else:
            result['notice_amount'] = minimum
    return result


def _fixed_choice(scope):
    choice = deepcopy(scope['previous_choice'])
    advance = _advance(choice)
    amount = scope['notice_amount']
    for key in ('notice_budget', 'notice_budget_edge', 'notice_forecast_evidence', 'notice_search_diagnosis', 'focus_date'):
        advance.pop(key, None)
    advance['notice_case_amount'] = None if amount == 'current' else amount
    return choice


def resolve(doc, scope, resolver):
    if scope.get('combined_issue'):
        return 'prompt', scope['combined_issue'], ()
    operation = scope.get('notice_operation')
    frontier = scope.get('frontier')
    clock = scope.get('notice_clock')
    if scope['ratio'] is None and not (scope.get('missed_peak') or scope.get('notice_day') or operation or clock or frontier is not None):
        return 'prompt', scope['issue'] or ASK, ()
    if scope.get('notice_amount') is None:
        limit = _advance(scope['previous_choice'])['notice_budget']
        peak_view = scope.get('missed_peak') or scope.get('notice_day')
        choices = ('기존 예산으로', '최소 충족 예산으로') if peak_view or operation or clock or frontier is not None else (CURRENT, MINIMUM)
        target = ('공지일 후보의 대응일과 비용을' if frontier is not None else '같은 공지 후보의 예보와 대응을'
                  if operation else '공지 후보의 판단 시점을'
                  if clock else '공지일 후보의 날짜별 예산을'
                  if (scope.get('notice_day') or {}).get('cash') else '공지일 후보의 미대응일 농도를'
                  if peak_view else '공지일 후보의 부담을')
        return 'prompt', (scope.get('budget_issue') or f'총예산을 {limit:,}원까지 검토했습니다. '
                          f'어느 한 금액에서 {target} 비교할까요?'), choices
    fixed = _fixed_choice(scope)
    status, value, options = resolver(doc, fixed)
    if status != 'advance' or 'notice_search' not in value:
        return 'prompt', value if status == 'prompt' else EXACT, options if status == 'prompt' else ()
    budget = value['amount'] if scope['notice_amount'] == 'current' else scope['notice_amount']
    try:
        weight = Fraction(scope['ratio']) if scope['ratio'] is not None else None
        report = review(value['notice_search'], value['methods'][ADVANCE]['observed_high_days'], budget, weight)
        if focus := scope.get('notice_day'):
            from .forecast_notice_day_question import resolve as resolve_day

            report['day_review'] = resolve_day(doc, value, report, focus)
        if operation:
            from .forecast_notice_operation_question import resolve as resolve_operation

            report['operation_review'] = resolve_operation(doc, value, report, operation)
        if clock:
            from .forecast_notice_clock_question import resolve as resolve_clock

            report['clock_review'] = resolve_clock(doc, value, report, clock)
        if frontier is not None:
            from .forecast_notice_frontier_question import resolve as resolve_frontier

            report['frontier_review'] = resolve_frontier(report, frontier)
    except ValueError as exc:
        return 'prompt', str(exc), ()
    return 'result', dict(report, calculation_source=dict(advance=value, choice=fixed)), ()


def summarize(doc, scope, resolver):
    status, value, _ = resolve(doc, scope, resolver)
    if status == 'prompt':
        return value
    if 'frontier_review' in value:
        from .forecast_notice_frontier_question import summarize as summarize_frontier

        return summarize_frontier(value['frontier_review'])
    if 'clock_review' in value:
        from clicomap.reporting.forecast_notice_clock import summarize as summarize_clock
        return summarize_clock(value['clock_review'])
    if 'operation_review' in value:
        from .forecast_notice_operation_question import summarize as summarize_operation

        return summarize_operation(value['operation_review'], scope['notice_operation'])
    if 'day_review' in value:
        from .forecast_notice_day_question import summarize as summarize_day

        return summarize_day(value['day_review'], value['budget'])
    base = f'총예산 {value["budget"]:,}원에서 공지일 후보 {len(value["cases"])}개를 비교했습니다.'
    if not value['eligible']:
        return f'{base} 기존 대응 목표를 모두 충족한 후보가 없습니다.'
    if scope.get('missed_peak'):
        case = value['eligible'][0]
        dates = ' / '.join(case['dates'])
        peaks = [row for row in case['forecasts'] if row.get('peak')]
        if not peaks:
            if any(row['missed'] for row in case['forecasts']):
                return f'{base} 공지일 {dates} 조합의 미대응일 농도를 확인할 관측 근거가 부족합니다.'
            return f'{base} 공지일 {dates} 조합은 비교한 예보에서 기준일 미대응이 없습니다.'
        most = max(peaks, key=lambda row: row['peak']['observed'])
        name = short_model(most['model']) if most['model'] else '기준 예보 조합'
        return f'{base} 공지일 {dates} 조합에서 놓친 최고 관측 농도는 {name}의 {peak_label(most)}입니다.'
    if scope.get('compare_notice_dates'):
        pair = default_pair(value)
        if len(pair) < 2:
            return f'{base} 목표를 충족한 조합이 두 개 이상일 때 날짜를 비교할 수 있습니다.'
        first, second = (case['dates'] for case in pair)
        labels = [' / '.join(days) for days in (first, second)]
        try:
            dates = compare(value, first, second)
        except ValueError as exc:
            return str(exc)
        changed = sum(any(row['action_changed'] for row in model['rows']) for model in dates)
        differences = sum(bool(model['rows']) for model in dates)
        lead = f'{value["budget"]:,}원에서 {labels[0]} 조합과 {labels[1]} 조합을 비교했습니다.'
        if len(value['leaders']) > 1:
            lead = f'공동 최저 {len(value["leaders"])}개 중 ' + lead
        if changed:
            return f'{lead} {changed}개 예보에서 시행일 또는 조치가 달랐습니다. 결과에서 날짜와 비용을 확인할 수 있습니다.'
        if differences:
            return f'{lead} 시행일과 조치는 같고, {differences}개 예보에서 예약·집행·환급 기록이 달랐습니다.'
        if len(value['leaders']) > 1:
            return f'{value["budget"]:,}원의 공동 최저 {len(value["leaders"])}개는 비교한 모든 예보에서 시행·예약·집행·환급 기록이 같습니다.'
        return f'{lead} 비교한 예보 모두에서 시행·예약·집행·환급 기록이 같습니다.'
    if scope.get('switches'):
        if not value['crossings']:
            return f'{base} 검토한 배수 범위에서 최저 점수 공지일 조합은 바뀌지 않습니다.'
        points = ', '.join(weight_label(item['weight']) for item in value['crossings'][:3])
        extra = f' 외 {len(value["crossings"]) - 3}곳' if len(value['crossings']) > 3 else ''
        return f'{base} 최저 점수인 공지일 조합이 바뀌는 배수는 {points}{extra}입니다.'
    return (f'{base} 기존 목표를 충족한 {len(value["eligible"])}개 중 {len(value["leaders"])}개가 '
            f'부담 점수 {caption(value["leaders"][0]["score"])}점으로 가장 낮았습니다.')
