"""Collect dated Jeju observation filters and ground optional AI confirmations."""

from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.jeju_dust_review import COMPARISON, DAILY, EVIDENCE, FORECAST, KIND, MONTHS, YEARS, build

from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


AREA = re.compile(r'(?:제주(?:특별자치도)?\s*)?제주시|제주\s*184')
DUST = re.compile(r'황사|목측')
NEW = re.compile(r'새\s*질문|처음부터')
YEAR = re.compile(r'(?<!\d)(20\d{2})(?:\s*년|(?=[./-]\d))')
FULL_DAY = re.compile(r'(?<!\d)(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)')
DAY = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일')
MONTH = re.compile(r'(?<!\d)(\d{1,2})\s*월')
MONTH_SPAN = re.compile(r'(?<!\d)(\d{1,2})(?:\s*월)?\s*(?:[~–∼-]|부터|에서)\s*(\d{1,2})\s*월')
SPRING = re.compile(r'봄(?:철)?|3\s*[~∼-]\s*5\s*월')
FORECAST_USE = re.compile(r'황사\s*예보.{0,50}예측.{0,8}(?:따로|각각|분리|적용)')
FILTERS = (('urban', r'도시\s*대기|이도동과\s*연동|이도동[·,]\s*연동'),
           ('roadside', r'도로변(?:\s*대기)?|노형로'), ('background', r'국가\s*배경|고산리'))
VIEWS = ((FORECAST, r'예보(?:일|와|를|와의|\s*원문)?|예보\s*정확도'),
         (EVIDENCE, r'외부\s*유입|자료에서|자료\s*(?:출처|어디)|오염원\s*관측|작용하는\s*범위|근거'),
         (DAILY, r'일별|날짜별|날짜\s*목록|시계열|그래프'),
         (COMPARISON, r'제외|포함|평균|(?:있는|없는)\s*날|농도\s*차이'))


def _conditions(text, fields, area):
    candidates = []

    def add(key, value, label, match):
        candidates.append(dict(key=key, value=value, label=label, quote=match[0]))

    if area:
        add('region', '50110', '제주시', area)
    years = list(YEAR.finditer(text))
    if len({match[1] for match in years}) > 1:
        raise ValueError('비교할 연도를 하나 먼저 알려주세요. 2024년과 2025년 봄을 조회할 수 있습니다.')
    year = int(years[0][1]) if years else fields.get('year', 2024)
    if year not in YEARS:
        raise ValueError('현재 제주시 관측은 2024년과 2025년 봄을 연결했습니다. 어느 연도를 볼까요?')
    if years:
        add('year', year, '관측 연도', years[0])

    days = [*DAY.finditer(text), *FULL_DAY.finditer(text)]
    if len(days) > 1:
        raise ValueError('특정 날짜는 한 날씩, 여러 달은 월 범위로 알려주세요.')
    if days:
        match = days[0]
        month, day = map(int, match.groups()[-2:])
        try:
            date(year, month, day)
        except ValueError:
            raise ValueError('달력에서 확인할 수 있는 날짜를 알려주세요.') from None
        if month not in MONTHS:
            raise ValueError('제주시 관측은 3~5월 날짜를 조회할 수 있습니다.')
        add('day', [month, day], '선택 날짜', match)
    else:
        span = MONTH_SPAN.search(text)
        months = list(MONTH.finditer(text))
        spring = SPRING.search(text)
        if span:
            selected = list(range(int(span[1]), int(span[2])+1))
            quote = span
        elif months:
            selected = sorted({int(match[1]) for match in months})
            quote = [text[months[0].start():months[-1].end()]]
        elif spring:
            selected, quote = list(MONTHS), spring
        else:
            selected, quote = None, None
        if quote:
            if not selected or any(month not in MONTHS for month in selected):
                raise ValueError('기간은 3~5월 범위에서 오름차순으로 알려주세요.')
            add('months', selected, '조회 월', quote)

    monitoring = [(key, match) for key, pattern in FILTERS if (match := re.search(pattern, text))]
    if len(monitoring) > 1:
        raise ValueError('측정망마다 대표하는 위치가 다릅니다. 도시대기, 노형로, 고산리 중 먼저 볼 곳 하나를 알려주세요.')
    if monitoring:
        add('group', monitoring[0][0], '측정망·지점', monitoring[0][1])
    if re.search(r'이도동|연동', text) and not monitoring:
        raise ValueError('도시대기는 이도동·연동 공통 관측으로 계산합니다. 두 지점의 지점별 값과 유효 시간은 모형 구현에서 볼 수 있습니다.')
    for view, pattern in VIEWS:
        if match := re.search(pattern, text):
            add('view', view, '우선 확인할 내용', match)
            break
    return candidates


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not NEW.search(text)
    area = AREA.search(text)
    opening = area and DUST.search(text)
    forecast_use = opening and FORECAST_USE.search(text) and not re.search(r'과거|목측|20\d{2}\s*년', text)
    follows = (YEAR.search(text) or MONTH.search(text) or any(re.search(pattern, text) for _, pattern in VIEWS+FILTERS)
               or DUST.search(text))
    if not (opening or active and follows) or re.search(r'산불|장비\s*교체|예산\s*(?:최적|비교)|내일|모레|오늘|실시간|다른\s*정책', text):
        return None
    region, issue = resolve(text, regions)
    if region and region != '50110' or (active and issue and not area):
        return None

    from .conversation import new_state

    old = deepcopy(previous or new_state())
    archive_result(old)
    fields = deepcopy(old['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, revision=old['revision']+1, fields=deepcopy(fields), history=old['history'],
                 messages=[*old['messages'][-38:], dict(role='user', content=text)],
                 question=((old['question']+'\n' if active else '')+text)[-4000:])

    def answer(content, confirm=False, choices=None):
        if confirm:
            state['clarification'] = dict(prompt=content, choices=choices or [], reason='같은 날짜와 측정망의 실제 관측을 연결합니다.')
        state['messages'].append(dict(role='assistant', content=content))
        return state

    try:
        candidates = _conditions(text, fields, area)
        approved = select(text, candidates, '제주시 황사 목측 비교의 지역·날짜·측정망과 화면 선택을 원문에서 확인하세요.',
                          config) if config is not None and candidates else []
        for item in candidates:
            key, value = item['key'], item['value']
            if key == 'day':
                fields.update(day=value, months=[value[0]], view=DAILY)
            elif key == 'months':
                fields.pop('day', None)
                fields.update(months=value, view=COMPARISON)
            elif key in ('year', 'group'):
                fields[key] = value
                fields['view'] = DAILY if 'day' in fields else COMPARISON
            else:
                fields[key] = value
        result = None if forecast_use else build(fields, state['question'])
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return answer('이번에 바꿀 조건을 확인하지 못했습니다. 연도·달이나 보고 싶은 자료를 다시 알려주세요.', True)
    except (OSError, KeyError):
        return answer('저장한 제주 황사·대기 관측 자료를 불러오지 못했습니다.')
    except ValueError as error:
        return answer(str(error), True)
    state.update(fields=fields, result=result)
    if approved:
        values = {row['key']: row['value'] for row in approved}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
            proposals=[dict(key=row['key'], value=row['value'], quote=row['quote'], status='accepted',
                            reason='원문과 단위를 대조') for row in approved])
    if forecast_use:
        return answer('황사 예보일에 PM10·PM2.5 예측을 따로 적용하는 기능은 아직 계산할 근거가 없습니다. '
                      '발표 시각과 대상일이 확인되는 제주 황사 예보 원문, 같은 시점의 두 물질 예측이 필요합니다. '
                      '과거 목측 날짜에 따른 실제 관측 평균을 볼까요?', True, ['2024년 봄 관측 비교', '2025년 봄 관측 비교'])
    return answer(result['summary'])
