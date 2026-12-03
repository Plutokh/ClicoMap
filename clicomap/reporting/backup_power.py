"""Replay and explain building diesel use and outage energy calculations."""

from math import fsum

from clicomap.scenarios.backup_power import (
    DIESEL_HHV_MJ_L, DIESEL_LHV_MJ_L, EEA_G_GJ, FACTORS, FUELS, NUMBERS,
    dispatch, fuel_factor, ready_for_dispatch, validate,
)
from clicomap.scenarios.backup_power_logs import PURPOSES, assess as assess_log, clock
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'backup_power'
TITLE = '비상발전기 대체와 전력 공급'
METHOD = '같은 연간·시간대의 연료 차이 × 물질별 계수 · 정전 구간의 필수 부하에 태양광, 배터리, 경유 순으로 공급'
AP42 = {
    True: dict(title='미국 EPA AP-42 §3.3 · 표 3.3-1',url='https://www.epa.gov/system/files/documents/2025-04/c03s03_april2025.pdf'),
    False: dict(title='미국 EPA AP-42 §3.4 · 표 3.4-1·2',url='https://www.epa.gov/system/files/documents/2025-04/c03s04_april2025.pdf'),
}
HEAT_VALUES = dict(title='에너지법 시행규칙 별표 · 경유 총·순발열량',
                   url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=156772313')
LEGACY_HHV = dict(HEAT_VALUES,title='에너지법 시행규칙 별표 · 경유 총발열량')
EEA = dict(title='EMEP/EEA 2023 · 1.A.4 표 3-31 (62쪽), 부록 B 순발열량',
           url=('https://www.eea.europa.eu/en/analysis/publications/emep-eea-guidebook-2023/'
                'part-b-sectoral-guidance-chapters/1-energy/1-a-combustion/1-a-4-small-combustion-2023/@@download/file#page=62'))
SULFUR_METHOD = dict(title='미국 EPA AP-42 §3.3.3.5 · 연료 황의 SO₂ 전환',
                     url='https://www.epa.gov/system/files/documents/2025-04/c03s03_april2025.pdf#page=3')
KR_DIESEL = dict(title='산업통상자원부 석유제품 품질기준 · 별표 제3호 경유',
                 url='https://www.law.go.kr/flDownload.do?flSeq=140076635')
OUTAGE = dict(title='NLR SAM · 정전 시 필수 부하와 배터리 입력',
              url='https://samrepo.nlr.gov/help/grid_outage.html')
LOG = dict(title='전기안전관리자의 직무에 관한 고시 · 별지 6 점검기록표',
           url='https://www.law.go.kr/LSW/admRulLsInfoR.do?admRulSeq=2100000267862&chrClsCd=010202&efYd=20251001')
ARCHIVED_LOG = dict(title='발전설비 점검기록표 · 별지 6',
                    url=('https://www.law.go.kr/flDownload.do?bylClsCd=200203&flSeq=158129645&flNm='
                         '%5B%EB%B3%84%EC%A7%80+6%5D+%EB%B0%9C%EC%A0%84%EC%84%A4%EB%B9%84+%EC%A0%90%EA%B2%80%EA%B8%B0%EB%A1%9D%ED%91%9C'))
ARCHIVED_TITLE = '비상발전기 대체 · 시험운전과 정전'
ARCHIVED_METHOD = '시험운전 연간 연료 차이 × 물질별 계수 · 정전 구간별 필수 부하에 태양광, 배터리, 경유 순으로 공급'
JEJU = dict(title='제주도의회 2024-10-08 도정질문 · 도내 공공기관 자가발전설비 보유 현황',
            url='https://record.council.jeju.kr/source/view/video.html?angun=0&fidx=3448&pos=1')
DAEJEON = dict(title='정부대전청사 에너지절약 사례집 · 최대수요전력 제어 실적',
               url=('https://m.korea.kr/expertWeb/resources/files/data/document_file/2010/'
                    '%EC%A0%95%EB%B6%80%EB%8C%80%EC%A0%84%EC%B2%AD%EC%82%AC_'
                    '%EC%97%90%EB%84%88%EC%A7%80%EC%A0%88%EC%95%BD_%EC%82%AC%EB%A1%80%EC%A7%91.pdf'))
PEAK_LEDGER = ((2007,7_072,2_454),(2008,401,102),(2009,3_027,900))
LOG_ROWS = [
    {'기록':'정기 시험운전','확인할 항목':'점검일·운전 목적·부하·가동시간·시작/종료 계량·경유 사용량',
     '계산에서 쓰는 곳':'같은 1년의 시험운전 연료량 → 기준·대안 연간 직접 배출'},
    {'기록':'실제 정전 비상운전','확인할 항목':'정전 시작·복구 시각·필수부하·동시 태양광·SOC·발전기 전력·경유',
     '계산에서 쓰는 곳':'정전 1건의 시각별 입력 → 첫 공급 부족 시간·미공급 전력량'},
]
HYBRID_FIELDS = ('generator','fuel','burn')
CHOICES = {
    'island': ('정전 중 독립운전 가능','정전 중 독립운전 불가'),
    'ap42': ('AP-42 공개 계수 적용','현장 배출계수만 적용'),
    'eea': ('EMEP/EEA 공개 계수 적용','EMEP/EEA 계수 제외'),
    'kr_diesel': ('국내 경유 기준 상한 적용','국내 경유 기준 상한 제외'),
}


def _factor_conditions(fields, pollutant=None, *, legacy=False):
    if not (pollutant := pollutant or fields.get('pollutant')):
        return ('pollutant',), ('매연을 어떤 물질로 계산할까요? PM10·PM2.5·NOx·SOx·CO 중 지정해 주세요.' if legacy
                                else '어떤 물질을 계산할까요? PM10·PM2.5·NOx·SOx·CO·NMVOC 중 지정해 주세요.')
    field = FACTORS[pollutant]
    if fields.get('site_only'):
        return (field,), f'{pollutant} 현장 배출계수를 g/L로 알려주세요.'
    if not legacy and fields.get('uncontrolled') is not False and pollutant=='SOx':
        if 'sulfur_ppm' not in fields and not fields.get('kr_diesel'):
            needed = tuple(key for key in ('sulfur_ppm','density') if key not in fields)
            return (field,*needed,'kr_diesel'), '연료의 황함량과 밀도, 또는 현장 SOx 계수를 알려주세요. 국내 자동차용 등급 경유를 쓴다는 조건으로 품질기준 상한도 적용할 수 있습니다.'
        keys = tuple(key for key in ('diesel','uncontrolled','density') if key not in fields and (key!='density' or not fields.get('kr_diesel')))
        return (*keys,field), 'SOx를 SO₂로 환산하려면 경유 사용과 후처리 유무를 확인해 주세요. 품질기준 상한을 쓰지 않으면 연료 밀도도 필요합니다.'
    if not legacy and fields.get('uncontrolled') is not False and pollutant in EEA_G_GJ and (
            fields.get('eea') or pollutant not in FUELS):
        thermal = fields.get('thermal_kw')
        if thermal is not None and not 50<=thermal<=50_000:
            return (field,), f'입력한 열입력은 EMEP/EEA 적용 범위(50~50,000kW열) 밖입니다. {pollutant} 현장 계수를 g/L로 알려주세요.'
        required = tuple(key for key in ('eea','diesel','uncontrolled','thermal_kw') if not fields.get(key))
        return (*required,field), f'{pollutant} 현장 계수를 g/L로 입력할 수 있습니다. EMEP/EEA 참고값을 쓰려면 고정식 경유 왕복엔진의 열입력(kW열)과 후처리 유무를 확인해 주세요.'
    if fields.get('ap42') and pollutant in FUELS and fields.get('uncontrolled') is not False:
        required = tuple(key for key in ('diesel','uncontrolled','engine_hp') if not fields.get(key))
        return (*required, FACTORS[pollutant]), '공개계수를 적용할 경유 엔진의 정격 축출력(hp)과 배기가스 후처리 유무를 확인해 주세요. 현장 g/L 계수도 입력할 수 있습니다.'
    return (field,), f'{pollutant} 배출계수를 g/L로 알려주세요. '+(
        '이 물질의 현장 계수가 필요합니다.' if pollutant not in FUELS or fields.get('uncontrolled') is False
        else '경유 무후처리 엔진이고 정격 축출력(hp)을 아는 경우 AP-42 공개계수를 선택할 수 있습니다.')


def factor_label(factor):
    if not factor['reference']:
        return '사용자 입력'
    if factor.get('basis')=='eea':
        return 'EMEP/EEA 대용값'
    if factor.get('basis')=='sulfur':
        if factor['ppm_cap'] or factor['density_cap']:
            return '국내 경유 품질 상한 · SO₂ 환산'
        return '사용자 연료 입력 · SO₂ 물질수지'
    return 'AP-42 대용값'


def _factor_equation(factor):
    basis = factor.get('basis')
    rate = n(factor['g_per_l'])
    if basis=='sulfur':
        return f"{n(factor['ppm'])} × {n(factor['density'])} × 2 ÷ 1,000 = {rate} g/L"
    if basis=='eea':
        return f"{n(factor['g_gj'])} × {DIESEL_LHV_MJ_L} ÷ 1,000 = {rate} g/L"
    return f"{n(factor['lb_mmbtu'])} × 0.429923 × {DIESEL_HHV_MJ_L} ≈ {rate} g/L"


def _add_references(references, inputs, sources, *, legacy):
    for row in references:
        basis = row.get('basis')
        species = row['pollutant']
        if basis=='sulfur':
            sources.append(SULFUR_METHOD)
            if row['ppm_cap'] or row['density_cap']:
                sources.append(KR_DIESEL)
            for key,label,unit,assumed in (('ppm','경유 황함량','ppm',row['ppm_cap']),
                                           ('density','경유 밀도','kg/L',row['density_cap'])):
                if assumed:
                    inputs.append(_input_value(label,row[key],unit,'품질기준 상한',KR_DIESEL))
        elif basis=='eea':
            sources.extend((EEA,HEAT_VALUES))
            inputs.append(_input_value(species+' 연료 투입 배출계수',row['g_gj'],'g/GJ','EMEP/EEA 대용값',EEA))
            if not any(item['label']=='경유 순발열량' for item in inputs):
                inputs.append(_input_value('경유 순발열량',DIESEL_LHV_MJ_L,'MJ/L','공표 환산 기준',HEAT_VALUES))
        else:
            source = AP42[row['small']]
            heat_source = LEGACY_HHV if legacy else HEAT_VALUES
            sources.extend((source,heat_source))
            inputs.append(_input_value(species+' 연료 투입 배출계수',row['lb_mmbtu'],'lb/MMBtu',
                                       '공개 무후처리 경유 엔진 대용값 · '+row['grade']+'급',source))
            if not legacy and not any(item['label']=='경유 총발열량' for item in inputs):
                inputs.append(_input_value('경유 총발열량',DIESEL_HHV_MJ_L,'MJ/L','공표 환산 기준',heat_source))
        if not legacy:
            inputs.append(_input_value(species+' 적용 배출계수',row['g_per_l'],'g/L',factor_label(row),
                                       SULFUR_METHOD if basis=='sulfur' else EEA if basis=='eea' else AP42[row['small']]))
    if legacy and references:
        inputs.append(_input_value('경유 총발열량',DIESEL_HHV_MJ_L,'MJ/L','공표 환산 기준',LEGACY_HHV))


def _input_value(label,value,unit,basis,source):
    from clicomap.assistant.conversation_models import _input

    return _input(label,value,unit,basis,source['url'])


def clock_range(row):
    return '~'.join(f'{minutes//60:02d}:{minutes%60:02d}' for minutes in (row['start'],row['end']))


def _hourly_fuel(windows,factor):
    if not windows:
        return None
    rows = []
    for row in windows:
        litres = row['before']-row['after']
        rows.append({**row,'litres':litres,'kg':litres*factor['g_per_l']/1000 if factor else None})
    return dict(rows=rows,minutes=sum(row['end']-row['start'] for row in rows),litres=fsum(row['litres'] for row in rows),
                kg=fsum(row['kg'] for row in rows) if factor else None)


def _calculate(fields, *, legacy=False):
    validate(fields)
    intent = fields['intent']
    log = assess_log(fields) if fields.keys() & {'events','event_year','baseline_log_year'} else None
    if log and 'baseline' in log:
        fields = {**fields,'test_before':log['baseline']['fuel']}
    requested = [fields['pollutant'],*fields.get('co_pollutants',[])] if 'pollutant' in fields else []
    factors = {name:fuel_factor({**fields,'pollutant':name}) for name in requested}
    factor = factors.get(fields.get('pollutant'))
    pending = ()
    prompt = ''
    annual = pure = hybrid = hourly = None
    if intent == 'hourly':
        hourly = _hourly_fuel(fields.get('hourly',[]),factor)
        if not hourly:
            pending = ('hourly',)
            prompt = '같은 날짜의 실제 또는 가정 시간대에 기준·대안 경유량을 각각 알려주세요. 예: 시간대 10:00~11:00: 기준 경유 18L, 대안 경유 4L'
        elif not factor:
            pending,prompt = _factor_conditions(fields,legacy=legacy)
    if intent == 'review':
        prompt = '시험운전의 연간 배출, 하루의 시간대별 배출, 정전 중 필수 부하 공급시간 중 어느 쪽을 계산할까요?'
    if intent in ('outage','both'):
        pending,prompt = ready_for_dispatch(fields)
        if not pending:
            pure = dispatch(fields)
            if fields.get('hybrid'):
                required = tuple(key for key in HYBRID_FIELDS if key not in fields)
                if required:
                    pending = required
                    prompt = ', '.join(NUMBERS[key][0]+'('+NUMBERS[key][1]+')' for key in required)+'을 알려주세요.'
                else:
                    hybrid = dispatch(fields,hybrid=True)
                    hybrid['emission_kg'] = 0 if hybrid['fuel']==0 else hybrid['fuel']*factor['g_per_l']/1000 if factor else None
                    if fields.get('pollutant') and hybrid['emission_kg'] is None:
                        pending,prompt = _factor_conditions(fields,legacy=legacy)
    if intent in ('annual','both'):
        needed = tuple(key for key in ('test_before','test_after') if key not in fields)
        if not needed:
            before,after = (fields[key] for key in ('test_before','test_after'))
            annual = dict(before=before,after=after,litres=before-after,
                          kg=(before-after)*factor['g_per_l']/1000 if factor else None)
        if not pending and (annual is None or annual['kg'] is None):
            if needed:
                pending,prompt = needed, '정전 투입 연료를 빼고 같은 1년의 '+('·'.join(NUMBERS[key][0] for key in needed))+'(L/년)을 알려주세요.'
            else:
                pending,prompt = _factor_conditions(fields,legacy=legacy)
    if (annual is not None or hourly is not None or hybrid and hybrid['fuel']>0) and not pending:
        if first_missing:=next((name for name,coefficient in factors.items() if coefficient is None),None):
            pending,prompt = _factor_conditions(fields,first_missing,legacy=legacy)
    if intent=='logs' and log:
        if log['selected'] is None and log['years']:
            pending = ('event_year',)
            prompt = '일지를 여러 해에 걸쳐 입력했습니다. 첫 화면에서 볼 연도를 알려주세요. 예: 일지 확인 연도 2025년'
        elif log['selected'] not in log['years']:
            pending = ('events',)
            prompt = '선택한 해의 날짜와 시각이 있는 시험·정전 일지를 알려주세요.'
        elif any(group['fuel_missing'] for group in log['years'][log['selected']].values()):
            pending = ('events',)
            prompt = '일지 중 연료가 빠진 운전은 같은 날짜·시각의 기록을 수정해 경유 사용량을 알려주세요.'
    if intent in ('annual','both') and log and log.get('baseline_problem') and (not pending or 'test_before' in pending):
        pending = ('events',*(key for key in pending if key!='test_before'))
        prompt = log['baseline_problem']
    work = dict(annual=annual,pure=pure,hybrid=hybrid,hourly=hourly,factor=factor,factors=factors,pending=list(pending),prompt=prompt)
    if log is not None:
        work['log'] = log
    return work


def _event_table(log):
    return [{'날짜':row['date'],'시간':clock(row['start'])+'–'+clock(row['end']),
             '운전 목적':PURPOSES[row['purpose']],'경유 (L)':row.get('fuel'),
             '발전량 (kWh)':row.get('generation'),'자료 출처':'사용자 제공 일지 · 원본 미대조'}
            for row in log['rows']]


def _log_result(log, metric):
    groups = log['years'].get(log['selected'],{})
    metrics = [metric(f'일지 {PURPOSES[key]} 경유 합계',groups[key]['fuel'],'L',
                      log['selected']+'년 제공 일지의 부분합 · 원본 미대조')
               for key in PURPOSES if key in groups and 'fuel' in groups[key]]
    summary = []
    if metrics:
        summary.append(f"{log['selected']}년 제공 일지만 합산했습니다. "+' · '.join(
            f"{PURPOSES[key]} {n(groups[key]['fuel'])}L" for key in PURPOSES if key in groups and 'fuel' in groups[key])+'.')
    if 'unknown' in groups:
        summary.append(f"목적 미확인 {groups['unknown']['count']}건은 시험·정전에 넣지 않았습니다.")
    if log['selected'] in log['years'] and not all('fuel' in item for item in groups.values()):
        summary.append('연료가 빠진 운전 목적은 합계 산정을 보류했습니다.')
    totals = [{'연도':year,'목적':PURPOSES[key],'제공 건수':group['count'],'운전 시간 (h)':group['minutes']/60,
               '경유 누락 건수':group['fuel_missing'],'경유 합계 (L)':group.get('fuel'),
               '발전량 (kWh)':group.get('generation'),'관측 연료 원단위 (L/kWh)':group.get('burn')}
              for year,records in log['years'].items() for key,group in records.items()]
    return metrics,summary,totals


def build(fields, question, *, legacy=False):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if legacy and (fields.keys() & {'thermal_kw','sulfur_ppm','density','eea','kr_diesel','site_only','nmvoc_factor'}
                   or fields.keys() & {'events','event_year','baseline_log_year'}
                   or 'NMVOC' in [fields.get('pollutant'),*fields.get('co_pollutants',[])]):
        raise ValueError('이 계산 입력은 신규 배출계수 기록 형식이 필요합니다.')
    work = _calculate(fields,legacy=legacy)
    intent = fields['intent']
    annual,pure,hybrid,factor = (work[key] for key in ('annual','pure','hybrid','factor'))
    inputs = [_input(label,fields[key],unit) for key,(label,unit,_,_) in NUMBERS.items() if key in fields]
    log = work.get('log')
    if log and 'baseline' in log:
        baseline = log['baseline']
        inputs.append(_input('기준 연간 시험운전 연료',baseline['fuel'],'L/년',
                             f"{baseline['year']}년 시험운전 {baseline['count']}건 · 사용자가 전체 기록으로 확인",
                             '사용자 제공 일지 · 원본 미대조'))
    for key,label,yes,no in (('island','정전 중 독립운전','가능','불가'),('uncontrolled','경유 엔진 배기가스 후처리','없음','있음')):
        if key in fields:
            inputs.append(_input(label,yes if fields[key] else no,'','사용자 입력 · 시나리오 적용 조건'))
    if 'region' in fields:
        inputs.insert(0,_input('검토 지역',fields['region']))
    sources = [LOG]
    if intent in ('outage','both'):
        sources.append(OUTAGE)
    references = [row for row in work['factors'].values() if row and row['reference']]
    _add_references(references,inputs,sources,legacy=legacy)
    metrics, parts, tables = [], [], {}
    hourly = work['hourly']
    if hourly:
        unit = 'kg' if factor else 'L'
        key = 'kg' if factor else 'litres'
        quantity = hourly[key]
        coverage = '하루 전체' if hourly['minutes']==1440 else f"제공한 {n(hourly['minutes']/60)}시간"
        inputs.append(_input('비교 시간대',coverage,'','사용자 입력으로 선택한 공통 시간 범위'))
        label = '직접 '+factor['pollutant']+' 변화' if factor else '경유 사용량 변화'
        metrics.append(_metric(label,quantity,unit,'기준−대안 · '+coverage))
        summary = f'{coverage}의 {label}는 기준−대안으로 {n(quantity)}{unit}입니다.'
        highest = max(hourly['rows'],key=lambda row:row[key])[key]
        if highest>0:
            top = [clock_range(row) for row in hourly['rows'] if abs(row[key]-highest)<1e-9]
            detail = ', '.join(top[:3]) + (f' 외 {len(top)-3}개 구간' if len(top)>3 else '')
            summary += f' 구간 합계 감축이 가장 큰 시간대는 {detail}로, 구간마다 {n(highest)}{unit}입니다.'
        parts.append(summary)
        if hourly['minutes']!=1440:
            parts.append('하루 전체 순위에는 나머지 시간대의 기록이 필요합니다.')
        tables['같은 시간대 기준·대안 직접 배출'] = [
            {'시간대':clock_range(row),'기준 경유(L)':row['before'],'대안 경유(L)':row['after'],
             '기준−대안 경유(L)':row['litres'],'기준−대안 직접 배출(kg)':row['kg']} for row in hourly['rows']]
    if annual:
        rows = [dict(조건='기준',연간_시험운전_L=annual['before']),
                dict(조건='대안',연간_시험운전_L=annual['after'])]
        if annual['kg'] is not None:
            species = factor['pollutant']
            metrics.append(_metric('연간 시험운전 '+species+' 감축',annual['kg'],'kg/년','직접 배출 · 기준−대안'))
            direction = '감축' if annual['kg']>=0 else '증가'
            parts.append(f"연간 시험운전에서 {species} {n(abs(annual['kg']))}kg {direction}.")
            for row in rows:
                row['직접_배출_kg_년'] = row['연간_시험운전_L']*factor['g_per_l']/1000
        else:
            metrics.append(_metric('연간 시험운전 경유 차이',annual['litres'],'L/년','기준−대안'))
            parts.append(f"연간 시험운전 경유 차이는 {n(annual['litres'])}L입니다.")
        tables['연간 시험운전 경유와 직접 배출'] = rows
    if pure:
        metrics.append(_metric('태양광·배터리 연속 공급',pure['continuous'],'시간','첫 필수 부하 미공급까지'))
        if hybrid:
            metrics.append(_metric('경유 병행 연속 공급',hybrid['continuous'],'시간','첫 필수 부하 미공급까지'))
        elif not annual:
            metrics.append(_metric('태양광·배터리 미공급',pure['unserved'],'kWh','정전 한 건의 총 미공급'))
        supply = f"태양광·배터리 {n(pure['continuous'])}시간"
        if hybrid:
            supply += f" · 경유 병행 {n(hybrid['continuous'])}시간"
        parts.append(f"정전 {n(pure['hours'])}시간 중 연속 공급은 {supply}입니다.")
        if hybrid:
            parts.append(f"이 정전에서 경유는 {n(hybrid['fuel'])}L를 사용합니다.")
        rows = [_outage_row('태양광·배터리',pure)]
        if hybrid:
            rows.append(_outage_row('경유 병행',hybrid))
        tables['정전 1건의 전력과 연료 비교'] = rows
        tables['정전 구간별 전력 수지'] = [
            {'안':name, '정전 구간':row['segment'],'길이(h)':row['hours'],'부하(kWh)':row['demand'],
             '태양광(kWh)':row['solar'],'충전 투입(kWh)':row['charge'],'제한으로 버린 태양광(kWh)':row['curtailed'],
             '시작 저장량(kWh)':row['start_storage'],'종료 저장량(kWh)':row['storage'],
             '배터리(kWh)':row['battery'],'경유(kWh)':row['diesel'],'미공급(kWh)':row['unserved']}
            for name,path in (('태양광·배터리',pure),('경유 병행',hybrid)) if path for row in path['rows']
        ]
    if intent == 'logs':
        parts.append('정기 시험운전은 해당 연도의 연료 기록으로, 실제 비상운전은 정전 한 건의 시각별 부하와 공급 기록으로 검증합니다.')
        tables['시험운전과 비상운전 기록 대조'] = LOG_ROWS
        if log and log['rows']:
            log_metrics,summary,totals = _log_result(log,_metric)
            metrics.extend(log_metrics)
            parts.extend(summary)
            tables['연도별 목적·연료·발전량'] = totals
            tables['날짜·시각별 발전기 일지'] = _event_table(log)
        if '제주' in fields.get('region',''):
            sources.append(JEJU)
            tables['제주도 공공기관 보유 현황'] = [
                {'보고일':'2024-10-08','집계 범위':'제주도 전체 공공기관','설치 시설(개소)':104,'설치 대수':106,
                 '계산에서 쓰는 곳':'설비 보유의 공개 근거 · 대상 시설의 시험·정전 연료는 해당 일지 필요'}]
        sources.append(DAEJEON)
        tables['참고 · 정부대전청사 피크 제어 운전'] = [
            {'연도':year,'공표 발전량(kWh)':kwh,'공표 연료량(L)':litres,'운전 기록에서 계산한 L/kWh':round(litres/kwh,6),
             '비교 범위':'최대수요전력 제어 실적 · 제주 시설 입력은 해당 일지에서 확인'}
            for year,kwh,litres in PEAK_LEDGER]
    if len(work['factors'])>1 and (annual or hourly or hybrid):
        tables['물질별 직접 배출'] = _species_rows(work,legacy=legacy)
    if references and not legacy:
        tables['참고 배출계수의 단위 환산'] = [
            {'물질':row['pollutant'],'출처·적용 기준':factor_label(row),'숫자를 대입한 식':_factor_equation(row)}
            for row in references]
    if not parts:
        parts.append('시험운전 연료와 정전 중 필수 부하·전기 공급 조건을 확인합니다.' if intent=='both' else
                     '같은 1년의 기준·대안 시험운전 연료로 직접 배출을 계산합니다.' if intent=='annual' else
                     '같은 정전에서 필수 부하에 전력을 연속 공급할 수 있는 시간을 비교합니다.' if intent=='outage' else
                     '검토하려는 운전 범위에 맞춰 경유 배출 또는 전력 공급을 계산합니다.')
    if references and (annual or hourly or hybrid):
        if legacy:
            parts.append('AP-42와 국내 경유 총발열량을 사용한 참고 추정입니다.')
        else:
            bases = ' · '.join(dict.fromkeys(factor_label(row) for row in references))
            parts.append(f'배출계수 근거는 {bases}입니다.')
    limitations = [
        '시험운전 대안의 연료량은 사용자가 지정한 운전계획입니다. 적용되는 점검 기준과 실제 이행은 대상 시설에서 확인합니다.',
        '정전 결과는 입력한 시간창, 부하·출력, 초기 충전율과 연료에 대한 시나리오입니다. 경유는 즉시 투입·일정 L/kWh, 구간 안의 부하·일사는 일정으로 둡니다. 기동 지연·돌입전류·설비 고장을 검증하려면 현장 자료가 필요합니다.',
        '연간 시험운전 배출과 정전 1건의 배출은 집계 기간이 다릅니다. 지역 농도에 연결하려면 별도 대기 분석이 필요합니다.',
    ]
    if grades := ', '.join(row['pollutant']+' '+row['grade']+'급' for row in references if 'grade' in row):
        limitations.append(f'AP-42 계수 등급 {grades}. 대상 발전기의 현장 계측·인증값을 확보하면 우선 적용합니다.')
    if any(row.get('basis')=='eea' for row in references):
        limitations.append('EMEP/EEA의 PM2.5는 PM10과 같다고 가정합니다. 응축성 입자 포함 여부는 원문에서 불명확하며 PM10과 PM2.5는 합산하지 않습니다.')
    if any(row.get('basis')=='sulfur' for row in references):
        limitations.append('기준과 대안에서 같은 연료를 쓴다고 두고 연료의 황이 모두 SO₂로 전환되는 조건을 적용합니다. 품질기준 상한은 시설에서 사용한 연료의 시험값과 다를 수 있습니다.')
    if log and log['rows']:
        limitations.append('일지의 연료·발전량은 사용자가 제공한 기록입니다. 연도를 나눠 합산하며 목적 미확인은 시험·정전에 포함하지 않습니다. 일지 원단위는 정전 시나리오에 자동 적용하지 않습니다.')
        if not (log.get('baseline')):
            limitations.append('시험운전 일지 전체를 확인해 기준에 적용하기 전에는 제공 기록의 합을 연간 시험운전량으로 해석하지 않습니다.')
    sources = list({source['url']:dict(source) for source in sources}.values())
    doc = dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources})
    if not legacy:
        doc['version'] = 2
    return _envelope(KIND,TITLE,' '.join(parts),metrics,[],inputs,doc,limitations,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def _outage_row(name, work):
    return {'안':name,'연속 공급(h)':work['continuous'],'목표시간 충족':work['first_shortage'] is None,
            '미공급(kWh)':work['unserved'],'경유 발전(kWh)':work['diesel'],'경유 사용(L)':work['fuel'],
            '현장 경유 직접 배출(kg)':work.get('emission_kg',0)}


def _species_rows(work, *, legacy=False):
    annual,hybrid,hourly = work['annual'],work['hybrid'],work.get('hourly')
    rows = []
    for name,coefficient in work['factors'].items():
        rate = coefficient['g_per_l'] if coefficient else None
        basis = factor_label(coefficient) if coefficient else '확인 필요'
        rows.append({'물질':name,'계수(g/L)':rate,
                     '계수 근거':'AP-42 대용' if legacy and basis=='AP-42 대용값' else basis,
                     '시험운전 감축(kg/년)':annual['litres']*rate/1000 if annual and rate is not None else None,
                     '입력 시간대 감축(kg)':hourly['litres']*rate/1000 if hourly and rate is not None else None,
                     '경유 병행 배출(kg/정전)':hybrid['fuel']*rate/1000 if hybrid and rate is not None else None})
    return rows


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    version = result['document'].get('version',1)
    if version not in (1,2):
        raise ValueError('비상전력 시나리오 입력·계산 기록이 일치하지 않습니다.')
    replay = build(**result['adapter_request'],legacy=version==1)
    if version==1 and replay!=result:
        _restore_archived_presentation(replay,result)
        replay.pop('seal')
        replay['seal'] = fingerprint(replay)
    if replay!=result:
        raise ValueError('비상전력 시나리오 입력·계산 기록이 일치하지 않습니다.')
    return result


def _restore_archived_presentation(replay, frozen):
    """Reproduce known unversioned layouts while keeping the calculation replay exact."""
    if frozen['title']==ARCHIVED_TITLE:
        replay['title'] = ARCHIVED_TITLE
    if frozen['document'].get('method')==ARCHIVED_METHOD:
        replay['document']['method'] = ARCHIVED_METHOD
    sources = replay['document']['source_snapshot']['sources']
    saved_sources = frozen['document'].get('source_snapshot',{}).get('sources',[])
    if saved_sources and saved_sources[0]==ARCHIVED_LOG:
        sources[0] = ARCHIVED_LOG
    intent = replay['adapter_request']['fields']['intent']
    if intent=='logs':
        for table,source in (('제주도 공공기관 보유 현황',JEJU),('참고 · 정부대전청사 피크 제어 운전',DAEJEON)):
            if source in sources and source not in saved_sources and table not in frozen['tables']:
                replay['tables'].pop(table)
                sources.remove(source)
    work = replay['document']['work']
    if intent=='hourly' and work['hourly'] is None:
        introduction = '같은 정전에서 필수 부하에 전력을 연속 공급할 수 있는 시간을 비교합니다.'
        if frozen['summary']==introduction:
            replay['summary'] = introduction
    if work['hourly'] is None and 'hourly' not in frozen['document']['work']:
        work.pop('hourly')
    if (intro := replay['summary'].partition(' 이 정전에서 경유는 ')[0])==frozen['summary']:
        replay['summary'] = intro


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    annual,pure,hybrid,factor = (work[key] for key in ('annual','pure','hybrid','factor'))
    if fields['intent']=='hourly':
        return _hourly_columns(work,result['metrics'])
    if fields['intent']=='logs':
        if work.get('log') and work['log']['rows']:
            return _log_columns(result)
        return ([EquationValue(row['기록'],row['확인할 항목']) for row in LOG_ROWS],
                [EquationValue('일지 대조','목적별로 분류 → 계량 시작·종료 시각과 정전 구간을 대조')],
                [EquationValue('검증 범위','시험 연료는 해당 연도, 비상 연료와 가용시간은 정전 한 건')])
    inputs, steps = [], []
    if annual:
        litres = f"{n(annual['before'])} → {n(annual['after'])} L/년"
        delta = f"({n(annual['before'])} − {n(annual['after'])})"
        if annual['kg'] is not None:
            rate = f"{factor['pollutant']} {n(factor['g_per_l'])} g/L"
            if factor['reference'] and not pure:
                steps.append(EquationValue(factor['pollutant']+' 계수 환산',_factor_equation(factor)))
            inputs.append(EquationValue('시험운전 연료·계수',litres+' · '+rate+' · '+factor_label(factor)))
            steps.append(EquationValue('연간 시험운전 감축',f"{delta} × {n(factor['g_per_l'])} ÷ 1,000 ≈ {n(annual['kg'])} kg/년"))
        else:
            inputs.append(EquationValue('연간 시험운전 연료',litres))
            steps.append(EquationValue('연간 경유 차이',f"{delta} = {n(annual['litres'])} L/년"))
    if pure:
        boundary = f"{n(pure['hours'])} h · {n(pure['demand'])} kWh"
        if fields['island'] and fields.get('capacity'):
            available = fields['capacity']*(fields['initial']-fields['floor'])*fields['eta']/10000
            storage = f"{n(fields['capacity'])}×({n(fields['initial'])}−{n(fields['floor'])})%×{n(fields['eta'])}% = {n(available)} kWh"
            boundary += f" · 시작 SOC 유효 {storage} · 최대 {n(fields['inverter'])} kW"
        else:
            boundary += ' · 독립운전 불가' if not fields['island'] else ' · 저장장치 없음'
        inputs.append(EquationValue('정전 시간·부하·방전',boundary))
        for name,path in (('태양광·배터리',pure),('경유 병행',hybrid)):
            if path is None:
                continue
            parts = [n(path[key]) for key in ('solar','battery','diesel')]
            balance = f"{n(path['demand'])}−({'+'.join(parts)}) ≈ {n(path['unserved'])} kWh"
            detail = _shortage_expression(path)
            if hybrid is path:
                detail += f" · {n(hybrid['diesel'])}×{n(fields['burn'])} = {n(hybrid['fuel'])} L"
            steps.append(EquationValue(name+' 미공급·시간',f"{balance} · {detail}"))
        if hybrid:
            inputs.append(EquationValue('병행 경유 조건',f"{n(fields['generator'])} kW · {n(fields['fuel'])} L · {n(fields['burn'])} L/kWh"))
    if not inputs:
        inputs.extend(EquationValue(label,f"{n(fields[key])} {unit}") for key,(label,unit,_,_) in NUMBERS.items() if key in fields)
    outputs = [EquationValue(row['label'], f"{n(row['value'])} {row['unit']}") for row in result['metrics']]
    if annual and not pure:
        additional = [row for row in _species_rows(work)
                      if row['계수(g/L)'] is not None and row['물질']!=fields.get('pollutant')]
        if additional:
            def terms(value,unit):
                return ' · '.join(f"{row['물질']} {n(row[value])} {unit}" for row in additional)

            rates = ' · '.join(f"{row['물질']} {n(row['계수(g/L)'])} g/L ({row['계수 근거']})" for row in additional)
            inputs.append(EquationValue('함께 계산한 물질',rates))
            steps.append(EquationValue('공동 배출 감축',f"{delta} × [{terms('계수(g/L)','g/L')}] ÷ 1,000"))
            outputs.append(EquationValue('공동 배출 감축',terms('시험운전 감축(kg/년)','kg/년')))
    if not outputs:
        outputs.append(EquationValue('다음 확인',work['prompt'] or '각 운전 목적의 연료·시각 기록을 별도로 확인'))
    return inputs or [EquationValue('검토 범위',TITLE)], steps or [EquationValue('산정식',METHOD)], outputs


def _shortage_expression(path):
    gap = path['first_gap']
    if gap is None:
        return f"정전 {n(path['hours'])} h 동안 충족"
    terms = [n(gap['start'])] if gap['start'] else []
    if gap['offset']:
        terms.append(f"{n(gap['available'])} ÷ {n(gap['battery_kw'])}")
    if gap['until_fuel']:
        terms.append(f"{n(gap['fuel_generation_kwh'])} ÷ {n(gap['required_kw'])}")
    return f"첫 부족 {' + '.join(terms)} ≈ {n(path['continuous'])} h" if terms else '첫 부족 0 h'


def _log_columns(result):
    work = result['document']['work']
    log = work['log']
    year = log['selected']
    rows = []
    groups = log['years'].get(year,{})
    for key in PURPOSES:
        summary = groups.get(key,{})
        if 'fuel' not in summary:
            continue
        group = [row for row in log['rows'] if row['date'].startswith(year+'-') and row['purpose']==key]
        label = f'일지 {PURPOSES[key]} 경유 합계'
        outcome = f"{n(summary['fuel'])} L"
        addends = ' + '.join(n(row['fuel']) for row in group) if len(group)<=5 else f"∑({len(group)}건) 기록 연료량"
        rows.append((EquationValue(label,f"{year}년 제공 일지 {len(group)}건"),EquationValue(label,f'{addends} = {outcome}'),
                     EquationValue(label,outcome)))
    if work['prompt'] or not rows:
        rows.append((EquationValue('검증 범위','날짜·시각이 있는 사용자 제공 일지'),
                     EquationValue('분류 기준','시험·실제 정전·기타·목적 미확인'),
                     EquationValue('입력 확인',work['prompt'] or '목적과 연료 계량값 제공')))
    return tuple(list(col) for col in zip(*rows,strict=True))


def summary_columns(result, full_columns):
    """Align independently scoped outcomes with their own inputs and substitutions."""
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    if fields['intent'] in ('logs','hourly'):
        return tuple(col[:4] for col in full_columns)
    rows = []

    def row(label,given,expression,value):
        rows.append((EquationValue(label,given),EquationValue(label,expression),EquationValue(label,value)))

    if annual:=work.get('annual'):
        before,after = n(annual['before']),n(annual['after'])
        basis = ''
        if baseline:=work.get('log',{}).get('baseline'):
            basis = f"{baseline['year']}년 전체 시험 일지 {baseline['count']}건 · "
        given = basis+f'기준 {before} L/년 · 대안 {after} L/년'
        if factor:=work.get('factor'):
            selected = factor['pollutant']
            rate = n(factor['g_per_l'])
            value = f"{n(annual['kg'])} kg/년"
            row(f'연간 시험운전 {selected} 감축',given+f' · {rate} g/L',
                f'({before} − {after}) × {rate} ÷ 1,000 ≈ {value}',value)
        else:
            value = f"{n(annual['litres'])} L/년"
            row('연간 시험운전 경유 차이',given,f'{before} − {after} = {value}',value)
    pure,hybrid = work.get('pure'),work.get('hybrid')
    if work.get('annual') and not pure:
        for data in _species_rows(work):
            if data['물질']==fields.get('pollutant') or data['계수(g/L)'] is None:
                continue
            name,rate = data['물질'],n(data['계수(g/L)'])
            value = f"{n(data['시험운전 감축(kg/년)'])} kg/년"
            row(f'연간 시험운전 {name} 감축',given+f' · {rate} g/L',
                f'({before} − {after}) × {rate} ÷ 1,000 ≈ {value}',value)
    for label,path in (('태양광·배터리',pure),('경유 병행',hybrid)):
        if not path:
            continue
        supply = (f"정전 {n(path['hours'])}시간 · 수요 {n(path['demand'])} kWh · "
                  f"배터리 공급 {n(path['battery'])} kWh")
        if path is hybrid:
            supply += f" · 발전기 {n(fields['generator'])} kW"
        row(label+' 연속 공급',supply,_shortage_expression(path),f"{n(path['continuous'])} 시간")
    if hybrid:
        diesel = n(hybrid['diesel'])
        burn = n(fields['burn'])
        value = f"{n(hybrid['fuel'])} L"
        row('경유 병행 연료',f'발전 {diesel} kWh · 원단위 {burn} L/kWh',f'{diesel} × {burn} ≈ {value}',value)
    if pure and (not hybrid or len(rows)<4):
        path = hybrid or pure
        generated = [n(path[key]) for key in ('solar','battery','diesel')]
        value = f"{n(path['unserved'])} kWh"
        label = '경유 병행 미공급' if hybrid else '태양광·배터리 미공급'
        demand = n(path['demand'])
        row(label,f'필수 부하 전력량 {demand} kWh',f"{demand} − ({' + '.join(generated)}) ≈ {value}",value)
    if not rows:
        return tuple(col[:4] for col in full_columns)
    return tuple(list(col) for col in zip(*rows[:4],strict=True))


def _hourly_columns(work,metrics):
    hourly,factor = work['hourly'],work['factor']
    if not hourly:
        return ([EquationValue('대상','같은 하루의 서로 겹치지 않는 시간대')],
                [EquationValue('산정식','시간대별 (기준 경유−대안 경유) × g/L ÷ 1,000')],
                [EquationValue('다음 확인',work['prompt'])])
    label = metrics[0]['label']
    chosen = max(hourly['rows'],key=lambda row:row['litres'])
    coverage = f"{len(hourly['rows'])}구간 · 합계 {n(hourly['minutes']/60)}시간"
    change = '('+' + '.join(f"({n(row['before'])} − {n(row['after'])})" for row in hourly['rows'])+')' if len(hourly['rows'])<=4 else n(hourly['litres'])
    rate = n(factor['g_per_l']) if factor else ''
    if factor:
        coverage += f' · {rate} g/L · '+factor_label(factor)
    total = f"{n(metrics[0]['value'])} {metrics[0]['unit']}"
    unit = 'kg' if factor else 'L'
    def make_formula(volume,outcome):
        return f'{volume} × {rate} ÷ 1,000 ≈ {outcome}' if factor else f'{volume} = {outcome}'
    inputs = [EquationValue(label,coverage)]
    steps = [EquationValue(label,make_formula(change,total))]
    outputs = [EquationValue(label,total)]
    if chosen['kg' if factor else 'litres']>0:
        label = clock_range(chosen)+' 최대 구간 감축'
        inputs.append(EquationValue(label,f"{n(chosen['before'])} → {n(chosen['after'])} L"))
        delta = f"({n(chosen['before'])} − {n(chosen['after'])})"
        value = f"{n(chosen['kg' if factor else 'litres'])} {unit}"
        steps.append(EquationValue(label,make_formula(delta,value)))
        outputs.append(EquationValue(label,value))
    return inputs,steps,outputs
