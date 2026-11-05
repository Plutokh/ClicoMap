"""Conversation adapter to the existing same-electricity, part-load model."""
from copy import deepcopy
import json

from .shore_intake import CONFIRM,ENERGY,TIME,ENERGY_ONLY,NUMBERS,LABELS,segments,validate


def evaluate(fields,resources,question,today):
    from .conversation_models import NeedInput,_envelope,_input,_metric
    from clicomap.planning.shore_power import assess,FIELDS
    from clicomap.reporting.shore_power import comparison_rows
    f=deepcopy(fields);validate(f)
    if 'shore' not in resources:raise NeedInput('항만 기술 근거를 읽지 못했습니다. 자료를 준비한 뒤 다시 검토하세요.')
    if f.get('evidence_preference')=='observed_only':
        raise NeedInput('이 계산은 다른 현장에 기술계수·제조사 곡선을 전용하는 가정입니다. 실측만 요구하셨으므로 계산하지 않습니다. 현장 발전기 실측 곡선과 같은 기간의 전력·연료 기록을 보강해 주세요.')
    if f.get('budget_million') is not None and f.get('shore_scope')!='operating_only':
        raise NeedInput('설치·접속·정비·수명 자료가 없어 입력 예산으로 사업을 실행할 수 있는지나 최적 투자 규모는 판단하지 못합니다. 원래 예산을 보존하고, 우선 같은 전력을 공급할 때의 운전 에너지비만 별도로 비교할까요?',[ENERGY_ONLY])
    required=[('shore_kwh','자체 전력 공급량을 kWh로 알려주세요. 예: 전력량1000kWh'),
        ('shore_rated_kw','비교할 발전기의 정격 축출력을 kW로 알려주세요.'),
        ('shore_eta_pct','축에서 전기로의 발전효율을 %로 알려주세요. 예: 효율90%'),
        ('shore_density','온도 기준을 맞춘 연료밀도를 kg/L로 알려주세요. 예: 밀도0.8504kg/L'),
        ('shore_plan','각 부하율과 비중을 알려주세요. 예: 부하25%에서 전력량40%, 부하62.5%에서 전력량60%.')]
    for key,prompt in required:
        if f.get(key) is None:raise NeedInput(prompt,field=key if key in NUMBERS else None)
    hours=f.get('shore_hours',f.get('hours'))
    if hours is None and f.get('days') is not None:hours=24*f['days']
    if hours is None:raise NeedInput('자체 분석기간을 시간 또는 일수로 알려주세요. 예: 분석기간48시간 또는 이틀간.',field='shore_hours')
    native_segments,basis=segments(f)
    if native_segments is None:
        raise NeedInput('부하 구간의 비중은 시간 비중인가요, 공급 전력량 비중인가요? 출력이 다른 구간은 두 비중이 같지 않습니다.',[ENERGY,TIME],field='shore_share_basis')
    if f.get('shore_grid_nox') is not None and f.get('shore_grid_basis')!='consumption':
        raise NeedInput('입력한 전력 NOx 계수가 송배전 손실을 포함한 소비단 kg/kWh인지 확인해 주세요. 생산단 계수를 그대로 차감하지 않습니다. 예: 소비단 전력 NOx 계수0.001kg/kWh')
    species_keys={'NOx':'nox','SOx':'sox','PM2.5':'pm25','VOC':'voc','NH3':'nh3','CO':'co','PM10':'pm10','TSP':'tsp','BC':'bc'}
    targets={species:f[key+'_minimum_tonnes'] for species,key in species_keys.items() if f.get(key+'_minimum_tonnes') is not None}
    if f.get('minimum_tonnes') is not None:
        primary=f.get('primary_pollutant')
        if primary is None and not targets:raise NeedInput('최소 감축 목표가 어느 물질의 조건인지 알려주세요. 현장 NOx와 순NOx·PM2.5는 같은 값이 아닙니다.')
        if primary:targets[primary]=f['minimum_tonnes']
    if set(targets)-{'NOx'}:
        raise NeedInput(', '.join(sorted(set(targets)-{'NOx'}))+' 목표를 보존했습니다. 이 운전 모델에는 해당 물질의 현장·전력 배출계수가 없어 목표 충족을 판정하지 않습니다. NOx·연료 계산으로 그 조건을 대체하지 않습니다.')
    if targets and f.get('shore_grid_nox') is None:
        raise NeedInput('NOx 목표는 현장 대체량이 아니라 전력 공급 배출을 뺀 순감축량으로 판정합니다. 소비단 전력 NOx 계수를 kg/kWh로 알려주세요. 미확보 계수를0으로 두지 않습니다.')
    prices=any(f.get(key) is not None for key in ('shore_tariff','shore_fuel_price'))
    if prices and f.get('shore_price_year') is None:
        raise NeedInput('연료와 전기 변동단가의 같은 가격 기준연도를 알려주세요. 다른 연도의 단가를 보정 없이 비교하지 않습니다. 예: 모든 가격2027년',field='shore_price_year')
    if f.get('shore_proxy_basis')!='references_confirmed':
        raise NeedInput('자체 수요와 부하 구간을 확인했습니다. 2023년 공개 기술파일의 NOx 계수와 제조사 H17/28 연비곡선을 다른 현장의 대용값으로 사용합니다. 실제 현장과 일치한 곡선·실측 감축량은 아니며, 25~100% 부하만 보간합니다. 이 범위의 예비 계산을 진행할까요?',[CONFIRM])
    price_year=int(f['shore_price_year']) if prices else None
    req=dict.fromkeys(FIELDS)
    req.update(question=question,profile_use='other_site_proxy',site_note='질문에 명시한 자체 전력수요·운전조건의 예비 비교. 나라호의 연간 전력·요금과 항만 전체 실적을 전용하지 않음.',
        year=2023,electricity_kwh=f['shore_kwh'],period_hours=hours,fuel_method='part_load_curve',
        generator_efficiency=f['shore_eta_pct']/100,fuel_density_kg_l=f['shore_density'],rated_shaft_kw=f['shore_rated_kw'],load_segments=native_segments,
        price_basis='user' if f.get('shore_fuel_price') is not None else 'none',fuel_price_krw_l=f.get('shore_fuel_price'),
        price_year=price_year if f.get('shore_fuel_price') is not None else None,
        price_note='사용자가 명시한 '+str(price_year)+'년 동일기간 연료 변동단가의 설계 가정; 세금·현장 고지서 검증 전.' if f.get('shore_fuel_price') is not None else '',
        shore_cost_krw=None if f.get('shore_tariff') is None else f['shore_kwh']*f['shore_tariff'],
        shore_price_year=price_year if f.get('shore_tariff') is not None else None,
        shore_cost_note='전력량×사용자가 명시한 '+str(price_year)+'년 원/kWh 변동단가. 기본·수요·접속 요금, 세금은 미포함.' if f.get('shore_tariff') is not None else '',
        grid_nox_kg_kwh=f.get('shore_grid_nox'),grid_note='사용자가 명시한 소비단 kg/kWh의 설계 가정. 해당 현장·연도 일치 및 송배전 손실 처리의 독립 검증 전.' if f.get('shore_grid_nox') is not None else '',
        confirmed=True,proxy_confirmed=True)
    doc=assess(resources['shore'],req);x=doc['results']
    summary=f"자체 전력 {doc['electricity_kwh']:,.3g}kWh를 같은 양만큼 공급하는 부하별 비교에서 대체 발전기 운전은 {x['hours']:,.3g}시간, 연료는 {x['fuel_l']:,.3g}L입니다. "
    if x['energy_cost_difference_krw'] is not None:summary+=f"연료비−전기 변동비는 {x['energy_cost_difference_krw']:,.0f}원이며, 양수는 감소·음수는 증가입니다. "
    summary+='공개 기술계수·제조사 곡선을 전용한 조건부 계산이며 실제 지출·현장 감축량이나 설치사업의 전체 경제성이 아닙니다.'
    if f.get('budget_million') is not None:summary='입력 예산의 사업 실행 가능성과 별도로 운전비만 검토했습니다. '+summary
    constraints=[]
    if targets:
        target=targets['NOx']*1000;passed=x['net_nox_kg']>=target-1e-9
        constraints=[{'물질':'NOx','최소 순감축 목표(kg)':target,'계산 순감축(kg)':x['net_nox_kg'],'판정':'조건부 충족' if passed else '미충족'}]
        summary=('NOx 목표를 조건부로 충족했습니다. ' if passed else 'NOx 최소 순감축 목표에 미달합니다. 목표를 충족한 실행안으로 추천하지 않습니다. ')+summary
    inputs=[_input(key,value,dict(shore_kwh='kWh',shore_hours='h',shore_rated_kw='kW축',shore_eta_pct='%',shore_density='kg/L',
        shore_fuel_price='원/L',shore_tariff='원/kWh',shore_price_year='년',shore_grid_nox='kg/kWh소비단').get(key,'')) for key,value in sorted(f.items()) if key in NUMBERS]
    inputs.extend([_input('분석기간',hours,'h','일수×24 산술 유도' if 'shore_hours' not in f and 'hours' not in f else '사용자 입력(미검증)'),
        _input('기술자료 참조연도',2023,'년','공개 기술자료의 명시적 대용','원래 선박의 전력·요금·연간 기간을 사용하지 않음'),
        _input('구간의 원래 비중 기준','시간' if basis=='time' else '전력량','','사용자 확인'),
        _input('전력량 비중 환산','시간비중×부하율을 정규화' if basis=='time' else '명시 전력량 비중을 정규화','','같은 정격출력·일정 발전효율의 산술 유도'),
        _input('부하 구간',' / '.join(f"부하{r['load_pct']:g}%·비중{r['share_pct']:g}%" for r in json.loads(f['shore_plan'])),'','사용자 입력(미검증)')])
    if f.get('budget_million') is not None:inputs.append(_input('원래 예산',f['budget_million'],'백만원','원문 보존 · 실행 가능성 판정에서 제외'))
    metrics=[_metric('동일 공급 전력',doc['electricity_kwh'],'kWh','자체 현장의 명시 수요'),
        _metric('대체 발전기 연료',x['fuel_l'],'L','부하별 제조사 SFOC와 효율·밀도의 전용 가정'),
        _metric('운전 에너지비 차이',x['energy_cost_difference_krw'],'원','동일 가격연도의 연료비−전기 변동비; 전체 순편익 아님') if x['energy_cost_difference_krw'] is not None else _metric('대체 발전기 시간',x['hours'],'h','같은 전력 공급량으로 역산')]
    if targets:metrics[1]=_metric('NOx 순대체량',x['net_nox_kg'],'kg','현장 NOx−소비단 전력 NOx · 음수는 증가 · 명시 목표와 비교')
    tables={'부하별 공급과 연료':[dict(부하율_pct=r['load_fraction']*100,전력량비중_pct=r['energy_share']*100,
        공급전력_kWh=r['electric_kwh'],운전시간_h=r['hours'],SFOC_g_kWh축=r['sfoc_g_shaft_kwh'],연료_kg=r['fuel_kg']) for r in doc['segments']]}
    if constraints:tables['명시 목표의 판정']=constraints
    return _envelope('shore','육상전력 · 자체 수요의 부하별 비교',summary,metrics,comparison_rows(doc),inputs,doc,
        [*doc['limitations'],'구간 시간 비중은 일정 정격출력·효율에서 부하율로 가중해 전력량 비중으로 환산합니다. 시간 비중을 전력량 비중으로 그대로 복사하지 않습니다.'],
        adapter_request=dict(fields=f,question=question,today=today),tables=tables)
