"""Keep calendar milestones separate from the monthly response kernel."""

import re

from clicomap.planning.pathway_service import months


_MONTH = r'(?<![\d~∼–-])(?:(?P<year>20\d{2})\s*년\s*)?(?P<month>\d{1,2})\s*월'
_START = re.compile(rf'{_MONTH}\s*부터\s*(?:첫\s*)?설치(?!\s*(?:가?\s*완료|가?\s*끝))')
_START_AFTER = re.compile(rf'설치\s*(?:개시|시작)\s*(?:은|는|이|가|:)?\s*{_MONTH}(?!\s*부터\s*설치)')
_COMPLETION = r'(?:첫\s*)?(?:설치\s*(?:완료|완공)|준공)'
_FINISH = re.compile(rf'{_COMPLETION}\s*(?:가|는|를|일은|월은)?\s*(?:예정(?:일은|월은)?)?\s*{_MONTH}')
_FINISH_AFTER = re.compile(rf'{_MONTH}\s*(?:에|로)\s*{_COMPLETION}')
_TARGET = re.compile(r'(?:설치(?:\s*완료)?|준공)\s*(?:를\s*마친\s*|후\s*|한\s*뒤\s*)?(?P<value>\d+)\s*개월\s*'
                     r'(?:뒤|후|이\s*지나면|\s*지나면)\s*(?:에|면|부터)?\s*'
                     r'(?:충분한\s*효과|목표\s*(?:효과|성능)|정상\s*(?:효과|성능))')
_ORDER = re.compile(r'(?:첫|처음)\s*(?P<value>\d+)\s*개월\s*(?:간|동안)?\s*발주')
_STABILIZATION = re.compile(r'안정화(?:\s*(?:까지|기간))?\s*(?:은|는|이|가)?\s*(?P<value>\d+)\s*개월')
_RELATION = re.compile(r'안정화(?:\s*\d+\s*개월)?(?:이|은|는|가)?\s*(?:목표\s*기간(?:에)?|(?:기존\s*)?\d+\s*개월(?:에|\s*안에)?)?'
                       r'\s*(?:이미\s*)?(?P<relation>포함|별도|따로\s*추가)')
_WHEN = re.compile(r'언제|어느\s*(?:해|연도|달|월)|몇\s*(?:년|월)|도달\s*시점')
_NEGATION = re.compile(r'\s*(?:하지\s*않|아니라|말고|제외|취소)')


def recognizes(text):
    return bool(_TARGET.search(text) and _WHEN.search(text))


def proposals(text, previous):
    """Return inputs and source spans for a stated installation-to-target timeline."""
    if not previous and not recognizes(text):
        return []
    rows = []
    for key, pattern, label in (
        ('installation_start', (_START, _START_AFTER), '설치 개시 월'),
        ('installation_finish', (_FINISH, _FINISH_AFTER), '첫 설치 완료 월'),
        ('target_delay_months', (_TARGET,), '설치 완료부터 목표 효과까지 개월 수'),
        ('ordering_months', (_ORDER,), '초기 발주 기간'),
        ('stabilization_months', (_STABILIZATION,), '안정화 기간'),
        ('stabilization_relation', (_RELATION,), '안정화가 목표 효과 기간에 포함되는지'),
    ):
        matches = [match for matcher in pattern for match in matcher.finditer(text) if not _NEGATION.match(text, match.end())]
        if len(matches) > 1:
            raise ValueError(f'{label}을 한 문장에 하나씩 알려주세요.')
        if not matches:
            continue
        match = matches[0]
        if 'month' in match.groupdict():
            value = dict(year=int(match['year']) if match['year'] else None, month=int(match['month']))
            if not 1 <= value['month'] <= 12:
                raise ValueError(f'{label}은 1월부터 12월 사이로 알려주세요.')
        elif 'relation' in match.groupdict():
            value = 'included' if match['relation'] == '포함' else 'additional'
        else:
            value = int(match['value'])
            if not 0 <= value <= 120:
                raise ValueError(f'{label}은 0~120개월로 알려주세요.')
        rows.append(dict(key=key, value=value, quote=match[0], label=label, span=match.span()))
    return rows


def _display_month(anchor, delay=0):
    year = anchor['year']
    baseline = 2000 if year is None else year
    value = months(f"{baseline:04d}-{anchor['month']:02d}", delay+1)[-1]
    result_year, month = map(int, value.split('-'))
    if year is not None:
        return f'{result_year}년 {month}월'
    prefix = {0: '같은 해 ', 1: '다음 해 '}.get(result_year-baseline, f'{result_year-baseline}년 뒤 ')
    return (prefix if delay else '')+f'{month}월'


def reply(timing):
    """Describe a user's dates without turning a time-to-target into onset or a rate."""
    finish = timing.get('installation_finish')
    start = timing.get('installation_start')
    anchor = finish or start
    delay = timing.get('target_delay_months')
    if delay is None:
        return '', '첫 설치를 마친 뒤 목표 효과에 도달하기까지 몇 개월을 가정할까요?'
    intro = f'설치 완료 후 {delay}개월에 목표 효과에 도달하는 조건을 기록했습니다.'
    if ordering := timing.get('ordering_months'):
        intro += f' 초기 발주 기간 {ordering}개월도 따로 기록했습니다.'
    if anchor is None:
        return intro, '첫 설치가 완료되는 월을 알려주세요.'
    if not finish:
        intro += f' {_display_month(start)}에 설치를 시작해 같은 달 첫 설치를 마친다고 두면'
    else:
        intro += f' 첫 설치 완료 월 {_display_month(finish)}을 기준으로'
    stabilization = timing.get('stabilization_months', 0)
    relation = timing.get('stabilization_relation')
    if stabilization and relation is None:
        answer = (f'{intro}, 안정화 {stabilization}개월이 기존 기간에 포함되면 {_display_month(anchor, delay)}, '
                  f'별도로 더하면 {_display_month(anchor, delay+stabilization)}에 도달합니다.')
        return answer, f'안정화 {stabilization}개월은 앞서 말씀한 {delay}개월에 포함되나요?'
    elapsed = delay+stabilization if relation == 'additional' else delay
    answer = f'{intro}, 목표 효과에 도달하는 달은 {_display_month(anchor, elapsed)}입니다.'
    return answer, None if finish else '첫 설치가 완료되는 월은 언제인가요?'
