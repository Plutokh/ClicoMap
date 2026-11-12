"""Turn ratio-based ventilation questions into a reproducible mass balance."""
import re

from clicomap.data_access.poultry_ventilation import REGION, SEASONS, SPECIES
from clicomap.reporting.exhaust_balance import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import NUM,number_value,positive_species
from .region_intake import resolve


FLOW = r'환기\s*(?:량|유량)|(?:배기|배출\s*가스)\s*(?:량|유량)|유량'
CONCENTRATION = r'(?:배기\s*|순\s*)?농도'
TIME = r'가동\s*시간|운전\s*시간|가동\s*기간'
TOPIC = re.compile(r'계사|산란계|육계|양계|닭\s*사육')
RELATIVE = re.compile(r'총\s*배출|총량|질량|배출\s*량|배출률|배출\s*속도')
CASE = re.compile(r'공개|실측|관측|연구|사례|계절별')
ABSOLUTE = re.compile(r'\d\s*(?:[μµu]?g|mg)\s*/\s*N?m(?:[³3]|\^3)|\d\s*N?m(?:[³3]|\^3)\s*/\s*(?:h|시간|분)',re.I)
EDIT = re.compile(r'새\s*질문|처음부터')
NUMERAL = {'한':1., '두':2., '세':3., '네':4., '절반':.5}


class RatioIssue(ValueError):
    def __init__(self,key,message):
        super().__init__(message)
        self.key=key


def _value(raw):
    return NUMERAL[raw] if raw in NUMERAL else number_value(raw)


def _ratios(text):
    updates = {}
    amount = r'('+NUM+r'|한|두|세|네|절반)'
    for key,label in (('flow_ratio',FLOW),('concentration_ratio',CONCENTRATION),('duration_ratio',TIME)):
        prefix = rf'(?:{label})\s*(?:은|는|이|가|을|를|:)?\s*(기준(?:의|보다|\s*대비)?)?\s*'
        matches = list(re.finditer(prefix+amount+r'\s*(배|%|(?<=절반))\s*(로|로만|가\s*되|로\s*바|같|증가|늘|감소|줄|낮|높)?',text,re.I))
        values = set()
        for match in matches:
            basis,raw,unit,change = match.groups()
            if raw=='절반':
                values.add(.5)
                continue
            value = _value(raw)
            if unit=='배':
                if change in ('증가','늘','감소','줄','낮','높'):
                    raise RatioIssue(key,'“배 증가”는 기준의 몇 배가 되는지로 다시 알려주세요. 예를 들어 환기량이 기준의 2배라고 적어주세요.')
                values.add(value)
            elif unit=='%':
                if change in ('증가','늘','높'):values.add(1+value/100)
                elif change in ('감소','줄','낮'):values.add(1-value/100)
                elif basis and not basis.endswith('보다') or change in ('로','로만','가 되','로 바'):values.add(value/100)
                else:raise RatioIssue(key,'비율을 “30% 감소” 또는 “기준의 70%”처럼 방향과 함께 적어주세요.')
        if len(values)>1:
            raise RatioIssue(key,'한 조건에 서로 다른 비율이 있습니다. 적용할 값 하나를 알려주세요.')
        if values:
            value = values.pop()
            if not (value==0 or 1e-8<=value<=100):
                raise RatioIssue(key,'전후 비율을 기준의 0~100배 범위에서 알려주세요.')
            updates[key] = value
    if re.search(r'(?:가동|운전)\s*시간(?:은|는|이|가)?\s*(?:동일|같)|같은\s*가동\s*시간',text):
        if updates.get('duration_ratio',1.)!=1.:
            raise RatioIssue('duration_ratio','가동시간을 동일하게 둘지 바꿀지 확인해 주세요.')
        updates['duration_ratio']=1.
    return updates


def try_respond(previous,text,regions):
    old = previous or {}
    active = old.get('route')==KIND and not EDIT.search(text)
    current = old.get('fields',{}) if active else {}
    comparison = bool(re.search(FLOW,text) and re.search(CONCENTRATION,text) and RELATIVE.search(text))
    explicit_case = '평창' in text and TOPIC.search(text) and CASE.search(text)
    followup = active and (re.search('|'.join((FLOW,CONCENTRATION,TIME)),text) or CASE.search(text)
                           or current.get('mode')=='published' and (positive_species(text) or any(season in text for season in SEASONS)))
    if ABSOLUTE.search(text.replace('㎥','m3')) or re.search(r'예보|대기\s*농도\s*예측|건강\s*편익|창문을\s*열|CADR|예산|경제성',text,re.I):
        return None
    if not (comparison or explicit_case or followup):
        return None

    from .conversation import new_state

    saved = dict(old or new_state())
    archive_result(saved)
    state = new_state()
    fields = current.copy()
    state.update(route=KIND,fields=fields,question=text,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def answer(content,choices=()):
        if choices or not state.get('result'):
            state['clarification']=dict(prompt=content,choices=list(choices),reason='공개 사례와 새 조건의 계산을 구분합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    pollutants = list(dict.fromkeys(name for name in positive_species(text) if name in SPECIES))
    if len(pollutants)>1 and (explicit_case or current.get('mode')=='published'):
        return answer('공표 자료에서 비교할 물질을 먼저 하나 골라 주세요.',('평창 산란계사 PM10 공개자료','평창 산란계사 PM2.5 공개자료','평창 산란계사 NH3 공개자료'))
    if pollutants:fields['pollutant']=pollutants[0]
    if TOPIC.search(text):fields['poultry']=True
    try:
        updates = _ratios(text)
        if explicit_case or active and current.get('poultry') and CASE.search(text) and not comparison and not updates:
            region,issue = resolve(text,regions)
            years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)',text))
            if (region not in (None,REGION,'42760') or issue or years-{'2021','2022'}
                    or re.search(r'나주|(?:같은|다른|해당)\s*(?:농장|시설|지역)',text)):
                return answer('연결된 산란계사 기록은 평창의 2021~2022년 조사입니다. 평창 사례를 참고로 볼까요?',('평창 산란계사 PM10 공개자료',))
            fields['mode']='published'
        elif comparison or updates or not fields.get('mode'):
            fields['mode']='relative'
        if fields['mode']=='published':
            seasons=list(dict.fromkeys(re.findall('|'.join(SEASONS),text)))
            if len(seasons)==2:
                fields['from_season'],fields['to_season']=seasons
            elif len(seasons)>2:
                return answer('계절별 표는 모두 볼 수 있습니다. 변화율을 비교할 두 계절을 알려주세요.')
        else:
            if active and not updates and not comparison:
                return answer('바꿀 조건을 기준 대비 비율로 알려주세요. 예를 들어 순농도 30% 감소, 가동시간 20% 감소입니다.')
            fields.update(updates)
            pending=set(fields.get('pending_ratios',()))-updates.keys()
            if pending:
                fields['pending_ratios']=sorted(pending)
                return answer('앞서 확인이 필요했던 비율을 알려주세요. 다른 입력은 유지했습니다.')
            fields.pop('pending_ratios',None)
        state['result']=build(fields,text)
    except RatioIssue as error:
        fields['pending_ratios']=sorted({*fields.get('pending_ratios',()),error.key})
        return answer(str(error))
    except ValueError as error:
        return answer(str(error))
    return answer(state['result']['summary'])
