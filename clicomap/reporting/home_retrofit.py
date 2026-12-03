"""Attach source boundaries and numeric traces to home retrofit results."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from clicomap.planning.boiler_program_notices import notice_for
from clicomap.planning.home_retrofit import ARMS, FIELDS, KIND, compare, normalize, validate
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


ROOT = Path(__file__).resolve().parents[2]/'data/home_retrofit/2026-11-22'
WEATHER_HASH = 'c0097f0ace9a97dc3cb52d0cc8adee9f0bd87433e2f816098facac4f426c266d'
WEATHER_URL = 'https://www.weather.go.kr/w/weather/land/past-obs/obs-by-element.do?stn=108&yy={year}&obs=07'
AUDIT_URL = 'https://www.gwanak.go.kr/site/gwanak/ex/bbs/View.do?cbIdx=443&bcIdx=210280&parentSeq=210280'
DIAGNOSTIC = dict(title='한국에너지재단 · 주택에너지 진단 범위와 예측 과정',url='https://e-edu.koref.or.kr/introduce/introduce_2.jsp')
DOE = dict(title='미국 에너지부 · 건물 절감량 측정·검증 가이드 5.0',url='https://www.energy.gov/sites/default/files/2024-10/mv_guide_5_0.pdf')
BRP = dict(title='관악구 · 건물에너지효율화 무이자 융자',url='https://www.gwanak.go.kr/site/gwanak/07/10702020300002016051206.jsp')
CERT = dict(title='한국환경산업기술원 · 가정용 1종 보일러 인증 기준',url='https://keiti.re.kr/site/keiti/02/10203010000002018092810.jsp')
CERTIFIED_EFFICIENCY = 92
BASIS = {'comfort':'같은 실내온도', 'equal_heat':'같은 유효열량'}
NORMALIZE = '거주일 난방도일로 공사 전 연료 사용을 공사 후 날씨에 맞춘 뒤, 공사 후 사용량과 비교합니다.'
COMPARE = '같은 유효열량에서는 보일러 효율로 연료를 비교합니다. 같은 실내온도에서는 단열로 줄어든 난방부하에 보일러 효율을 적용합니다.'
LIMITS = [
    '같은 실내온도 비교에서는 난방부하 감소율과 보일러 효율을 순서대로 적용합니다. 같은 유효열량 비교에서는 난방부하를 고정합니다.',
    '보일러 효율과 사용자 입력 유효열은 같은 발열량 기준이어야 합니다. 난방용 연료 입력 에너지와 도시가스 체적, 열요금, 배출량은 별도 단위입니다.',
    '설정온도 영향은 일평균 외기에 대한 난방도일 비례 민감도입니다. 설정온도가 비교 기간 내내 일정하게 바뀌고, 나머지 열취득·환기·시간대와 계수가 유지된다고 가정합니다.',
    '거주일 난방 가스는 빈집 소비와 취사·온수 등을 먼저 분리한 계량값입니다. 이력에서 빠진 외기 관측값은 보간하지 않습니다.',
    '난방도일 보정은 같은 가구의 거주일 사용 강도를 비교합니다. 이용 행태 변화, 미관측 거주 및 공사 자체의 인과효과는 추가 근거가 필요합니다.',
    '서울시비 실제 지급은 공고 단가, 국비·구비, 총 시공비, 무이자 융자와 구분합니다. 세대별 중복 지원이나 실제 시비 자료가 필요합니다.',
]


@lru_cache(maxsize=1)
def observations():
    raw=(ROOT/'seoul-108-temperatures.json').read_bytes()
    if sha256(raw).hexdigest()!=WEATHER_HASH:
        raise ValueError('서울 108 일평균기온 참조 파일 지문을 확인해 주세요.')
    return json.loads(raw)['years']


def _weather(fields):
    if not fields.get('weather'):
        return {},[]
    if not fields.get('place','').startswith('서울특별시 '):
        raise ValueError('서울 108 자료는 서울 대상에 한해 외기 조건 대용으로 선택할 수 있습니다.')
    relevant={str(day)[:4] for key in ('before','after','season') for day in fields.get(key,())}
    years=observations()
    sources=[dict(title=f'기상청 · 서울 108 일평균기온 {yr}',url=WEATHER_URL.format(year=yr),sha256=values['source_sha256'])
             for yr,values in years.items() if not relevant or min(relevant)<=yr<=max(relevant)]
    daily={key:value for yr,row in years.items() for key,value in row['values'].items()
           if not relevant or min(relevant)<=yr<=max(relevant)}
    return daily,sources


def _metric_value(label,value,unit,formula,basis='확정 조건의 계산'):
    return dict(label=label,value=value,unit=unit,basis=basis,expression=f'{formula} = {n(value)} {unit}')


def _normalize_outputs(fields, work):
    values=work['adjustment']
    if not values:
        return []
    unit=fields['gas_unit']
    gas0,gas1=(fields[f'{side}_gas'] for side in ('before','after'))
    h0,h1=(work['weather'][side]['hdd'] for side in ('before','after'))
    expected=values['expected']
    return [_metric_value('거주일 난방 가스 단순 차이',values['raw'],unit,f'{n(gas0)} − {n(gas1)}'),
            _metric_value('후기간 날씨의 공사 전 기준 사용량',expected,unit,f'{n(gas0)} ÷ {n(h0)} × {n(h1)}'),
            _metric_value('기온·빈집 보정 절감',values['saved'],unit,f'{n(expected)} − {n(gas1)}')]


def _comparison_outputs(fields,work):
    costs,rows=[],[]
    for key,arm in work['arms'].items():
        label=ARMS[key]
        useful=arm['useful']
        if arm['less_saving'] is not None:
            h0,h1=(work['rebound'][side]['hdd'] for side in ('before','after'))
            fuel=arm['fuel']
            rows.append(_metric_value(label+' 온도 상승으로 줄어든 절감',arm['less_saving'],'kWh',
                                      f'{n(fuel)} × ({n(h1)} ÷ {n(h0)} − 1)'))
        else:
            heat=f"{n(fields['heat'])} × (1 − {n(fields['loss'])}%)" if (
                fields['basis']=='comfort' and key in ('insulation','joint')) else n(useful)
            rows.append(_metric_value(label+' 난방 연료 투입량',arm['fuel'],'kWh',f"({heat}) ÷ {n(100*arm['eta'])}%"))
        if 'fuel_cost_saving' in arm:
            fuel_used=arm['warmer'] if arm['warmer'] is not None else arm['fuel']
            costs.append(_metric_value(label+' 난방 연료비 절감',arm['fuel_cost_saving'],'원',
                                       f"({n(work['base_fuel'])} − {n(fuel_used)}) × {n(fields['fuel_tariff'])}",
                                       '같은 난방 범위의 변동요금 · 기본요금 제외'))
    return costs+rows


def _format_input(key,value):
    if key in ('before','after','season'):
        return ' ~ '.join(value)
    if key in ('before_empty','after_empty'):
        return '없음' if not value else f'{len(value)}일 · {value[0]}' + (f' 포함 {value[-1]}까지' if len(value)>1 else '')
    if key=='basis':
        return BASIS[value]
    return value


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode=fields.get('mode','compare')
    is_normal=mode=='normalize'
    for key in fields.keys() & FIELDS.keys()-{'place','basis','season','before','after','before_empty','after_empty'}:
        validate(key,fields[key])
    if 'before_gas' in fields or 'after_gas' in fields:
        if fields.get('gas_unit') not in ('kWh','m³'):
            raise ValueError('공사 전후 거주일 난방 가스를 같은 kWh 또는 m³ 단위로 알려주세요.')
    observed = bool(fields.get('weather') and (is_normal and 'before_hdd' not in fields or not is_normal and fields.get('delta')))
    windows=('before','after') if is_normal else ('season',)
    relevant={key:fields[key] for key in ('place','weather',*windows) if key in fields}
    daily,weather_sources=_weather(relevant) if observed else ({},[])
    work=normalize(fields,daily) if is_normal else compare(fields,daily)
    method=NORMALIZE if is_normal else COMPARE
    used = {'place','before','after','before_gas','after_gas','before_empty','after_empty','before_hdd','after_hdd'} if is_normal else {
        'place','basis','heat','loss','old_eta','new_eta','cap','delta','season','insulation_city','boiler_city','joint_city','fuel_tariff'}
    if observed:
        used.add('balance')
    if fields.get('basis')=='equal_heat' and not is_normal:
        used.discard('loss')
    inputs=[_input(label,_format_input(key,fields[key]),fields.get('gas_unit',unit) if key.endswith('_gas') else unit)
            for key,(label,unit) in FIELDS.items() if key in fields and key in used and not (key=='new_eta' and fields.get('eta1_reference'))]
    tables={}
    sources=[DIAGNOSTIC,DOE,*weather_sources]
    if not is_normal and fields.get('eta1_reference'):
        inputs.append(_input(FIELDS['new_eta'][0],CERTIFIED_EFFICIENCY,'%','사용자가 선택한 1종 난방 열효율 인증 하한 · 고위발열량 기준 시나리오',CERT['url']))
        sources.append(CERT)
    if weather_sources:
        inputs.append(_input('공개 외기 대용','기상청 서울 108 일평균기온','','사용자가 선택한 공통 외기 관측',weather_sources[0]['url']))
    if is_normal:
        outputs=_normalize_outputs(fields,work)
        if work['weather']:
            tables['검침기간의 기온·거주 범위']=[{'기간':'공사 전' if key=='before' else '공사 후','시작':fields[key][0],'끝':fields[key][1],
               '포함 거주일':v['days'],'제외 빈집일':v['excluded'],'거주일 기온 결측':v['missing'],'거주일 난방도일(℃·일)':v['hdd']}
                for key,v in work['weather'].items()]
        if outputs:
            for side,row in work['weather'].items():
                if side+'_hdd' not in fields:
                    inputs.append(_input(FIELDS[side+'_hdd'][0],row['hdd'],'℃·일',
                                         f"서울 108 일평균과 거주일 {row['days']}일의 산출값",weather_sources[0]['url']))
    else:
        outputs=_comparison_outputs(fields,work)
        if work['arms']:
            baseline={'대안':'공사 전 기준','유효 난방열(kWh)':fields['heat'],'보일러 효율(%)':fields['old_eta'],
                      '연료 투입량(kWh)':work['base_fuel'],'기준 대비 절감(kWh)':0}
            tables['같은 기준의 정책 비교']=[baseline,*[{'대안':ARMS[key],'유효 난방열(kWh)':arm['useful'],'보일러 효율(%)':arm['eta']*100,
                    '연료 투입량(kWh)':arm['fuel'],'기준 대비 절감(kWh)':arm['saving'],'온도 상승 시 연료(kWh)':arm['warmer'],
                    '실제 세대당 시비(원)':arm['city_paid'],'시비 한도 내':arm['eligible']} for key,arm in work['arms'].items()]]
        if (r:=work['rebound']) and r['ratio'] is not None:
            inputs.append(_input('선택 날씨의 난방도일',f"{n(r['before']['hdd'])} → {n(r['after']['hdd'])}",'℃·일',
                                 '일평균과 설정온도 민감도 산출',weather_sources[0]['url']))
    if fields.get('place')=='서울특별시 관악구':
        notice=notice_for('11620',2025)
        tables['관악구 공고와 비용 범위']=[{'공개자료':notice['title'],'구분':'자가 설치 지원 공고','확인된 값':'대당 600,000원 · 당초 220대',
             '적용 범위':'공고 보조금과 계획 물량 · 실제 세대별 서울시비에는 미적용'},
             {'공개자료':'2025회계연도 결산서 p.213','구분':'취약계층 에너지복지사업','확인된 값':'예산현액 43,240,000원 · 지출 42,124,410원',
              '적용 범위':'녹색환경과 공표 사업 합계 · 항목별 및 세대별 시비에는 미적용'},
             {'공개자료':BRP['title'],'구분':'융자','확인된 값':'공사비 100% 이내 무이자 융자','적용 범위':'보조금·세대당 실지출과 구분'}]
        sources.extend((dict(title=notice['title'],url=notice['url']),BRP,dict(title='관악구 · 2025회계연도 결산서',url=AUDIT_URL)))
    if outputs:
        tables['숫자를 대입한 식']=[{'지표':r['label'],'대입식':r['expression']} for r in outputs]
    summary=' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in outputs)
    if not is_normal and work['arms'] and all(arm['eligible'] is not None for arm in work['arms'].values()):
        eligible=[(key,arm) for key,arm in work['arms'].items() if arm['eligible']]
        use='warmer' if all(arm['warmer'] is not None for _,arm in eligible) else 'fuel'
        if eligible:
            lowest=min(arm[use] for _,arm in eligible)
            chosen='·'.join(ARMS[key] for key,arm in eligible if arm[use]==lowest)
            summary+=f'. 시비 한도 안에서 연료 투입량이 가장 낮은 안은 {chosen}입니다.'
        else:
            summary+='. 입력한 대안 모두 세대당 시비 한도를 초과합니다.'
    if is_normal and any(row['missing'] for row in work['weather'].values()):
        work['issue']='참고 기온에 포함되지 않은 거주일이 있습니다. 2023~2025년의 날짜 또는 양쪽 거주일 난방도일을 알려주세요.'
    if not is_normal and work['rebound'] and work['rebound']['ratio'] is None:
        work['issue']='같은 기간의 기온이 모두 있고 기준 난방도일이 양수일 때 온도 상승 영향을 비교할 수 있습니다.'
    doc=dict(mode=mode,method=method,work=work,source_snapshot=dict(sources=sources))
    limits=LIMITS+(['92%는 1종 인증 하한을 선택한 시나리오입니다. 설치된 제품의 시험성적서나 계절 운전 효율이 있으면 그 값으로 교체하세요.']
                   if fields.get('eta1_reference') and not is_normal else [])
    if 'fuel_tariff' in used and 'fuel_tariff' in fields:
        limits=limits+['변동단가를 난방 연료 투입량 차이에 곱했습니다. 기본요금, 취사·온수 및 설치비는 이 연료비 절감액에 포함하지 않습니다.']
    return _envelope(KIND,'주택 난방 · 기온·빈집 보정' if is_normal else '주택 단열·보일러 · 비용과 연료',
                     f'{summary.rstrip(".")}. {method}' if summary else method,
                     [_metric(r['label'],r['value'],r['unit'],r['basis']) for r in outputs],outputs,inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    request=result['adapter_request']
    actual=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if actual!=result['seal'] or actual!=build(request['fields'],request['question'])['seal']:
        raise ValueError('주택 난방의 적용 입력과 저장 계산이 일치하지 않습니다.')


def columns(result):
    groups={}
    for row in result['inputs']:
        label,value,unit=(row[k] for k in ('label','value','unit'))
        group=('공사 전' if label.startswith('공사 전') else '공사 후' if label.startswith('공사 후') else
               '시비' if '시비' in label else '열과 효율' if any(word in label for word in ('난방열','효율','감소율')) else
               '기온과 온도' if any(word in label for word in ('온도','난방도일','외기','반동')) else '범위')
        shown=n(value) if type(value) in (int,float) else str(value)
        groups.setdefault(group,[]).append(f'{label} {shown}{unit}')
    inputs=[EquationValue(group,' · '.join(value)) for group,value in groups.items()] or [EquationValue('정책 범위',result['title'])]
    if not result['metrics']:
        work=result['document']['work']
        missing=' · '.join(FIELDS.get(key,('외기 관측 대용',''))[0] for key in work['missing'][:2])
        return inputs,[EquationValue('수치 계산 보류',result['document']['method'])],[EquationValue('확인할 조건',work.get('issue',missing or '효과 범위'))]
    return (inputs,[EquationValue(r['label'],r['expression']) for r in result['rows']],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']])
