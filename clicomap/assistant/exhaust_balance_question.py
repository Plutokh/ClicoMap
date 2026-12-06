"""Turn ratio-based ventilation questions into a reproducible mass balance."""
from copy import deepcopy
import re

from clicomap.data_access.poultry_ventilation import REGION, SEASONS, SPECIES
from clicomap.reporting.exhaust_balance import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import NEG, NUM, number_value, positive_species
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select
from .stack_measurements import CONCENTRATION as STACK_CONCENTRATION, FLOW as STACK_FLOW


FLOW = r'환기\s*(?:량|유량)|(?:배기|배출\s*가스)\s*(?:량|유량)|유량'
CONCENTRATION = r'(?:배기\s*|순\s*)?농도'
TIME = r'가동\s*시간|운전\s*시간|가동\s*기간'
TOPIC = re.compile(r'계사|산란계|육계|양계|닭\s*사육')
RELATIVE = re.compile(r'총\s*배출|총량|질량|배출\s*량|배출률|배출\s*속도')
CASE = re.compile(r'공개|실측|관측|연구|사례|계절별')
ABSOLUTE = re.compile(rf'\d\s*(?:{STACK_CONCENTRATION}|{STACK_FLOW}|(?:[μµu]?g|mg)\s*/\s*N?m(?:[³3]|\^3)|N?m\^3\s*/\s*(?:h|시간|분))',re.I)
EDIT = re.compile(r'새\s*질문|처음부터')
NUMERAL = {'한':1., '두':2., '세':3., '네':4., '절반':.5}
RATIO_LABELS = {'flow_ratio':'환기량', 'concentration_ratio':'순농도', 'duration_ratio':'가동시간'}
PATTERNS = dict(zip(RATIO_LABELS,(FLOW,CONCENTRATION,TIME),strict=True))
_BASIS = r'(?P<basis>(?:기준|기존|종전|전)(?:의|보다|\s*대비))?\s*'
_NUMBER = rf'(?P<amount>{NUM}|한|두|세|네|절반)\s*(?P<unit>배|%|퍼센트|(?<=절반))'
_DIRECTION = r'(?:\s*(?P<change>로|가\s*되|수준|증가|상승|늘|높|감소|하락|줄|낮))?'
_RATIO = _BASIS + _NUMBER + _DIRECTION
_SHORT = re.compile(rf'\s*{_RATIO}\s*(?:입니다|이에요|예요|이요|요|었어요|었습니다|했어요|했습니다|해\s*주세요|봐\s*주세요)?[.!]?\s*')
_NAMED = {key:re.compile(rf'(?:(?P<leading_basis>(?:기준|기존|종전)\s*대비)\s+)?'
                         rf'(?:{label})\s*(?:은|는|이|가|을|를|:)?\s*{_RATIO}')
          for key,label in PATTERNS.items()}
_SAME = re.compile(rf'(?:{TIME})\s*(?:은|는|이|가)?\s*(?:기존(?:과|이랑)|기준(?:과|이랑))?\s*'
                   r'(?:동일(?!하지|한지|할지)|같(?!지|진|은지|을지))|같은\s*가동\s*시간')
_RANGE = re.compile(r'\s*(?:(?:~|∼|–|-|에서|부터|내지|또는)\s*[+-]?\d|이하|이상|미만|초과)')
_OTHER_CONCENTRATION = re.compile(r'(?:입기|급기|외기|실외|주변|대기|실내|배경|유입|입구)\s*$')
_NUMERIC_REQUEST = re.compile(r'얼마|몇\s*%|계산|정량|수치|구해')
_TOTAL_REQUEST = re.compile(r'기간.{0,12}(?:총량|배출)|총\s*배출|누적\s*배출|배출\s*총량')


class RatioIssue(ValueError):
    def __init__(self,key,message):
        super().__init__(message)
        self.key=key


def explicit_ratio(text):
    return bool(_SHORT.fullmatch(text) or any(pattern.search(text) for pattern in _NAMED.values()))


def _value(raw):
    return NUMERAL[raw] if raw in NUMERAL else number_value(raw)


def _number(key, match):
    basis, raw, unit, change = match.group('basis','amount','unit','change')
    basis = basis or match.groupdict().get('leading_basis')
    number = _value(raw)
    up = change in ('증가','상승','늘','높')
    down = change in ('감소','하락','줄','낮')
    if number < 0:
        raise RatioIssue(key,'변화의 크기는 양수로 쓰고 증가 또는 감소를 함께 알려주세요.')
    if unit in ('배',''):
        if up or down:
            raise RatioIssue(key,f'“배 증가·감소”는 {RATIO_LABELS[key]}이 기준의 몇 배가 되는지로 다시 알려주세요.')
        value = number
    elif up or down:
        # Parse the retained percentage directly to avoid roundoff from 1 ± ratio.
        value = (100 + number if up else 100 - number)/100
    elif (basis and not basis.endswith('보다')) or change in ('로','가 되','수준'):
        value = number/100
    else:
        raise RatioIssue(key,'비율을 “30% 감소” 또는 “기준의 70%”처럼 방향과 함께 적어주세요.')
    if not (value==0 or 1e-8<=value<=100):
        raise RatioIssue(key,'전후 비율을 기준의 0~100배 범위에서 알려주세요.')
    return value


def _ratios(text, short, pending):
    candidates, issues = [], []
    for key, named in _NAMED.items():
        matches = list(named.finditer(text))
        if short and pending == [key]:
            matches.append(short)
        values = {}
        try:
            for match in matches:
                tail = text[match.end():]
                if re.match(NEG,tail):
                    continue
                if key=='concentration_ratio' and _OTHER_CONCENTRATION.search(text[:match.start()]):
                    raise RatioIssue(key,'배기와 입기의 차이인 순농도 비율을 알려주세요. 입기·주변 농도 자체는 배출량 계산의 순농도로 쓸 수 없습니다.')
                if _RANGE.match(tail):
                    raise RatioIssue(key,'범위에서 이번 계산에 적용할 비율 하나를 알려주세요.')
                values[_number(key,match)] = match[0].strip()
            if key=='duration_ratio' and (same:=_SAME.search(text)) and not re.match(NEG,text[same.end():]):
                values.setdefault(1.,same[0])
            if len(values)>1:
                raise RatioIssue(key,'한 조건에 서로 다른 비율이 있습니다. 적용할 값 하나를 알려주세요.')
        except RatioIssue as error:
            issues.append(error)
            continue
        for value, quote in values.items():
            candidates.append(dict(key=key,value=value,quote=quote,label=RATIO_LABELS[key]+' 기준 대비 배수'))
    return candidates, issues


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not EDIT.search(text)
    current = old.get('fields',{}) if active else {}
    has_flow, has_concentration = re.search(FLOW,text), re.search(CONCENTRATION,text)
    comparison = bool(has_flow and has_concentration and RELATIVE.search(text))
    if not comparison and RELATIVE.search(text) and re.search(r'배기|순\s*농도|환기량|계사',text):
        comparison = any(pattern.search(text) for pattern in _NAMED.values())
    explicit_case = '평창' in text and TOPIC.search(text) and CASE.search(text)
    pending = []
    if active:
        pending = current.get('pending_ratios') or [key for key in (old.get('pending_recheck') or {}).get('keys', []) if key in RATIO_LABELS]
    short = _SHORT.fullmatch(text) if current.get('mode')=='relative' else None
    followup = active and (short or re.search('|'.join(PATTERNS.values()),text) or CASE.search(text)
                           or current.get('mode')=='published' and (positive_species(text) or any(season in text for season in SEASONS)))
    if ABSOLUTE.search(text.replace('㎥','m3')) or re.search(r'예보|대기\s*농도\s*예측|건강\s*편익|창문을\s*열|CADR|예산|경제성',text,re.I):
        return None
    if not (comparison or explicit_case or followup):
        return None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    fields = current.copy()
    state.update(route=KIND,fields=fields,question=text,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def answer(content,choices=(),*,needs=()):
        if choices or needs or not state.get('result'):
            reason = '확인된 조건을 유지한 채 기준과 대안의 비율을 맞춥니다.' if needs else '공개 사례와 새 조건의 계산을 구분합니다.'
            state['clarification']=dict(prompt=content,choices=list(choices),reason=reason)
        if needs:
            state['pending_recheck']=dict(keys=list(needs),prompt=content,origin='exhaust_ratio')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    pollutants = list(dict.fromkeys(name for name in positive_species(text) if name in SPECIES))
    if len(pollutants)>1 and (explicit_case or current.get('mode')=='published'):
        return answer('공표 자료에서 비교할 물질을 먼저 하나 골라 주세요.',('평창 산란계사 PM10 공개자료','평창 산란계사 PM2.5 공개자료','평창 산란계사 NH3 공개자료'))
    if pollutants:fields['pollutant']=pollutants[0]
    if TOPIC.search(text):fields['poultry']=True
    try:
        candidates, issues = _ratios(text,short,pending)
        updates = {item['key']:item['value'] for item in candidates}
        if explicit_case or active and current.get('poultry') and CASE.search(text) and not comparison and not (updates or issues):
            region,issue = resolve(text,regions)
            years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)',text))
            if (region not in (None,REGION,'42760') or issue or years-{'2021','2022'}
                    or re.search(r'나주|(?:같은|다른|해당)\s*(?:농장|시설|지역)',text)):
                return answer('연결된 산란계사 기록은 평창의 2021~2022년 조사입니다. 평창 사례를 참고로 볼까요?',('평창 산란계사 PM10 공개자료',))
            fields['mode']='published'
        elif comparison or updates or issues or not fields.get('mode'):
            fields['mode']='relative'
        if fields['mode']=='published':
            seasons=list(dict.fromkeys(re.findall('|'.join(SEASONS),text)))
            if len(seasons)==2:
                fields['from_season'],fields['to_season']=seasons
            elif len(seasons)>2:
                return answer('계절별 표는 모두 볼 수 있습니다. 변화율을 비교할 두 계절을 알려주세요.')
        else:
            if _NUMERIC_REQUEST.search(text):
                if _TOTAL_REQUEST.search(text):
                    fields['requested_total'] = True
                elif re.search(r'시간당|배출률|배출\s*속도',text):
                    fields.pop('requested_total',None)
            if candidates and config is not None:
                try:
                    selected = select(text,candidates,'순농도, 환기량, 가동시간의 기준 대비 배수입니다. '
                                      '짧은 답에 붙은 항목은 바로 앞 확인 질문에 해당합니다. 증가·감소와 기준의 몇 배를 구분하세요.',config)
                except ProviderError as error:
                    state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
                    keys = list(dict.fromkeys([*pending,*updates,*(item.key for item in issues)]))
                    fields['pending_ratios'] = keys
                    return answer('새 배기 조건의 AI 확인에 실패했습니다. 기존에 확정한 값은 유지했습니다. '
                                  + ', '.join(RATIO_LABELS[key] for key in keys)+'의 기준 대비 비율을 다시 알려주세요.',needs=keys)
                state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
                                           proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                           reason='지정 변수와 기준 대비 배수 또는 변화율을 원문에서 확인함') for row in selected])
            fields.update(updates)
            unresolved = [key for key in RATIO_LABELS if key in set(fields.get('pending_ratios',()))-updates.keys()
                          or any(error.key==key for error in issues)]
            if unresolved:
                fields['pending_ratios']=unresolved
                prompt = str(issues[0]) if issues else '앞서 확인이 필요했던 '+', '.join(RATIO_LABELS[key] for key in unresolved)+' 비율을 알려주세요. 다른 입력은 유지했습니다.'
                return answer(prompt,needs=unresolved)
            fields.pop('pending_ratios',None)
            if active and not updates and not comparison:
                if short:
                    labels = [RATIO_LABELS[key] for key in pending] or list(RATIO_LABELS.values())
                    return answer('·'.join(labels)+' 중 어느 항목의 비율인지 알려주세요.',needs=pending)
                return answer('바꿀 조건을 기준 대비 비율로 알려주세요. 예를 들어 순농도 30% 감소, 가동시간 20% 감소입니다.')
        if fields['mode']=='relative':
            if any(fields.get(key)==0 for key in RATIO_LABELS):
                fields['zero_cases_v2'] = True
            else:
                fields.pop('zero_cases_v2',None)
        state['result']=build(fields,text)
    except ValueError as error:
        return answer(str(error))
    if fields['mode']=='relative':
        summary = state['result']['summary']
        if 'flow_ratio' not in fields and not fields.get('zero_cases_v2'):
            context = f"순농도는 기준의 {fields['concentration_ratio']:.8g}배로 확인했습니다. " if 'concentration_ratio' in fields else ''
            return answer(context+'환기량은 기준의 몇 배인가요?',needs=('flow_ratio',))
        if 'concentration_ratio' not in fields and not fields.get('zero_cases_v2') and (_NUMERIC_REQUEST.search(text) or fields.get('requested_total')):
            return answer(summary+' 실제 비율을 계산하려면 기준 대비 순농도도 알려주세요.',needs=('concentration_ratio',))
        if 'duration_ratio' not in fields and 'concentration_ratio' in fields and fields.get('requested_total'):
            return answer(summary+' 기간 총량에 적용할 기준 대비 가동시간을 알려주세요.',needs=('duration_ratio',))
    return answer(state['result']['summary'])
