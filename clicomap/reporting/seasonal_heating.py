"""Render boiler heat, fuel, outlet NOx and billing calculations from one ledger."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.seasonal_heating import FIELDS, KIND, PERIODS, assess
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


THERMAL=dict(title='에너지법 시행규칙 별표 · 도시가스 LNG',url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=156772313')
NOX=dict(title='대기환경보전법 시행규칙 별표 10 · LNG 난방 배출시설 분류계수',url='https://www.law.go.kr/LSW/flDownload.do?flSeq=171402911')
RATE=dict(title='인천광역시교육청 예산편성 기본지침 · 2025-09-01 업무난방용',url='https://www.ice.go.kr/upload/people/na/bbs_1656/2025/11/eb415349116a398231afa18b853d3308.pdf')
INVOICE=dict(title='인천광역시 · 도시가스요금과 검침량 환산',url='https://www.incheon.go.kr/eco/ECO020806')
INCHEON=dict(title='인천시설공단 · 청소년수련관 스포츠센터 보일러 구매설치 검수',url='https://www.insiseol.or.kr/contract/selectContractInfo.do?apprno=10790&condiv=c4&year=2026')
GIMPO=dict(title='김포시의회 · 풍무국민체육센터 2022년 예산요구 자료',url='https://www.gimpocouncil.go.kr/upload/mnts/apndx/a07/A0000007107.pdf')
METHOD='계절별로 난방 시간과 열수요를 구한 뒤, 기존 설비와 교체 설비가 실제로 맡는 공급열로 나누어 연료 사용을 계산합니다.'


def _row(label,value,unit,expr,basis):
    return dict(label=label,value=value,unit=unit,expression=f'{expr} = {n(value)} {unit}',basis=basis)


def _heat_rows(f,profiles):
    rows=[]
    for period,r in profiles.items():
        h=' × '.join(n(f[key]) for key in r['hour_keys'])
        load=n(r['load'])
        if r['load_method'].startswith('열손실률'):
            load=f"{n(f['ua'])} × max({n(f[f'{period}_indoor'])} − {n(f[f'{period}_outdoor'])}, 0)"
        rows.append(_row(f'{PERIODS[period]} 유효 난방열',r['demand'],'kWh',f'({h}) × ({load})',r['load_method']))
    return rows


def _driver_rows(profiles):
    if not {'term','break'}<=profiles.keys():
        return []
    t,b=(profiles[key] for key in ('term','break'))
    dt=b['hours']-t['hours']
    dload=b['load']-t['load']
    return [
        _row('학기→방학 시간 차이의 영향',dt*t['load'],'kWh',
             f"({n(b['hours'])} − {n(t['hours'])}) × {n(t['load'])}",'먼저 학기 부하를 유지한 채 시간만 변경'),
        _row('학기→방학 평균 부하 차이의 영향',b['hours']*dload,'kWh',
             f"{n(b['hours'])} × ({n(b['load'])} − {n(t['load'])})",'이어서 방학 시간에 설정·외기·열손실 또는 현장 부하 적용'),
        _row('학기→방학 유효 난방열 변화',b['demand']-t['demand'],'kWh',
             f"{n(b['demand'])} − {n(t['demand'])}",'방학−학기, 두 영향의 합'),
    ]


def _changes(t,f,mode):
    if not t:
        return []
    base=t['base']
    regular=t['old']+t['new']
    night=t['night_old']+t['night_new']
    policy=regular+night
    extras=mode=='extend'
    rows=[_row('계획 적용 순연료 절감' if extras else '보일러 교체 연료 절감',base-policy,'MJ/년',
               f'{n(base)} − ({n(regular)} + {n(night)})' if extras else f'{n(base)} − {n(regular)}',
               '양수는 기존 설비·기존 일정 대비 감소')]
    if extras:
        rows.append(_row('야간 개방 추가 연료',night,'MJ/년',f"{n(t['night_old'])} + {n(t['night_new'])}",'추가 야간 조건만'))
    if 'nox_base' in t:
        nox=t['nox_base']-t['nox_old']-t['nox_new']-t['nox_night']
        basis=('시설 분류용 기존 계수와 입력 신형 계수의 예비 추정' if f.get('regulatory_ref')
               else '같은 기준의 설비별 출구 계수를 적용한 직접 NOx')
        rows.append(_row('계획 적용 직접 NOx 순감축' if extras else '보일러 교체 직접 NOx 감축',nox,'kg/년',
                         f"{n(t['nox_base'])} − ({n(t['nox_old'])} + {n(t['nox_new'])} + {n(t['nox_night'])})",basis))
    if 'bill_multiplier' in t:
        rows.append(_row('가스 사용량 요금 절감', (base-policy)*t['bill_multiplier'],'원/년',
                         f"({n(base)} − {n(policy)}) × {n(t['bill_multiplier'])}",
                         '같은 가스 요율과 총발열량 청구 기준, 고정비·부가세 별도'))
        if extras:
            rows.insert(1,rows.pop())
            rows.append(_row('야간 개방 추가 가스 사용료',night*t['bill_multiplier'],'원/년',
                             f"{n(night)} × {n(t['bill_multiplier'])}",'사용량 요금의 추가분'))
    return rows


def build(fields,question,pending):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work=assess(fields)
    f=work['fields']
    mode=f.get('mode','compare')
    inputs=[]
    sources=[]
    references={}
    if f.get('hv_ref'):
        for key in ('heat_value','gross_heat'):
            if key not in fields:
                references[key]=(THERMAL,'공개 참고 · 선택한 도시가스 발열량 기준')
    if f.get('regulatory_ref'):
        references['old_ef']=(NOX,'시설 분류용 기존 LNG 계수의 대용 · 출구 계량 별도')
    if f.get('price_ref'):
        references['price']=(RATE,'공개 참고 · 2025-09-01 계약 조건을 재현한 가정')
    for key,(label,unit) in FIELDS.items():
        if key not in f:
            continue
        if key in references:
            source,basis=references[key]
            inputs.append(_input(label,f[key],unit,basis,source['url']))
            sources.append(source)
        else:
            inputs.append(_input(label,f[key],unit))
    if 'basis' in f:
        inputs.append(_input('효율 기준','총발열량' if f['basis']=='gross' else '순발열량'))
    tables={}
    profiles=work['profiles']
    totals=work['totals']
    heat_rows=_heat_rows(f,profiles)
    if mode=='billing':
        sources.append(INVOICE)
        tables['고지서 기반 확인 순서']=[
            {'항목':'기간 및 계량기','자료':'검침 시작·종료일과 해당 계량기에 연결된 난방·급탕·취사 설비'},
            {'항목':'열량','자료':'고지서의 MJ와 총발열량 내역 또는 사용 부피·온압보정·기간 가중평균 열량'},
            {'항목':'난방분 분리','자료':'별도 계량 또는 비난방 비교구간에서 급탕·취사·수영장 등 사용량 추정 근거'},
            {'항목':'공급된 유효열','자료':'설비별 가동시간과 실제 효율, 외기·실내온도, 동일 운영시간 비교에 쓸 보조 기록'}]
        heat=work['billing_heat']
        rows=[] if heat is None else [_row('같은 기간 난방 연료 추정',heat,'MJ',
                                          f"{n(f['billed'])} − {n(f['other'])}",'총 계량에서 사용자가 확인한 비난방분 제외')]
    elif mode=='drivers':
        rows=_driver_rows(profiles)+heat_rows
    else:
        rows=_changes(totals,f,mode)+heat_rows
    if profiles and mode!='billing':
        tables['운전 시간·유효열·가스 투입']=[
            {'구간':PERIODS[key],'난방시간(h)':r['hours'],'평균 부하(kW)':r['load'],'유효열(kWh)':r['demand'],
             '신형 공급열 비중(%)':r['share'],'기준 연료(MJ)':r.get('base'),
             '계획 기존 연료(MJ)':r.get('old'),'계획 신형 연료(MJ)':r.get('new'),'부하 근거':r['load_method']}
            for key,r in profiles.items() if key!='night' or mode=='extend']
    if totals and mode in ('compare','extend') and 'nox_base' in totals:
        tables['NOx 계수와 적용 연료']=[
            {'운전 범위':label,'연료(MJ)':v,'출구 NOx(g/Nm³)':ef,'NOx(kg)':q}
            for label,v,ef,q in (('교체 전',totals['base'],f['old_ef'],totals['nox_base']),
                                ('교체 뒤 기존',totals['old'],f['old_ef'],totals['nox_old']),
                                ('교체 뒤 신형',totals['new'],f.get('new_ef',0),totals['nox_new'])) if v]
    if rows:
        tables['숫자를 대입한 식']=[{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]
    if f.get('show_cost'):
        sources.extend((INCHEON,GIMPO))
        tables['공공 체육시설 비용 사례']=[
            {'시설':'인천 청소년수련관 스포츠센터','금액(원)':16781820,'범위':'2026년 4월 보일러 구매설치 계약액 · 4월 17일 검수'},
            {'시설':'김포 풍무국민체육센터','금액(원)':59884000,'범위':'2022년 스팀보일러 2대 저녹스 버너 공사 예산요구액'}]
    metrics=[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows[:3]]
    overview=('가스 고지서에서 같은 계량기와 기간의 난방 사용분을 먼저 분리합니다.' if mode=='billing' else
              '계절별 난방 시간과 실내외 온도가 바꾼 유효열을 단계별로 비교합니다.' if mode=='drivers' else METHOD)
    summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or overview
    notes=[
        '교체 설비의 대수와 실제 담당 공급열 비중을 구분합니다. 입력한 가용출력은 구간 평균 부하와 대조하며 최고 부하 보증에는 시간별 기록이 필요합니다.',
        '온도차 식은 평균 구간의 유효 열손실 모형입니다. 일사, 침기, 예열 및 내부 발열은 현장 평균 부하나 별도의 계측 모델로 보강합니다.',
        'NOx는 공급열→가스 사용량→출구 배출계수로 계산합니다. 지역 PM2.5 농도·노출·건강편익으로 이어지려면 별도 대기모의가 필요합니다.',
        '가스 사용량 비용은 확인된 요율 범위입니다. 전기·노무·기본료·부가세 등은 별도입니다. 공표 설치 비용은 각 시설의 사업 범위와 시점으로 해석합니다.']
    document=dict(work=work,pending=pending,scope_pending=not rows,method=overview,
                  source_snapshot=dict(sources=list({s['url']:s for s in sources}.values())))
    return _envelope(KIND,'학기·방학의 난방과 저녹스 설비',summary,metrics,rows,inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    seal=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('계절 난방 계산의 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    mode=result['adapter_request']['fields'].get('mode','compare')
    groups={}
    for item in result['inputs']:
        label,value,unit=(item[key] for key in ('label','value','unit'))
        if mode=='billing' and not any(term in label for term in ('지역','고지서','비난방')):
            continue
        if mode!='extend' and '야간' in label:
            continue
        if mode=='drivers' and not any(t in label for t in ('지역','학기','방학','열손실')):
            continue
        group=('운영 시간·부하' if any(t in label for t in ('학기','방학','시간','온도','야간','열손실'))
               else '계량·연료·설비')
        marker=' (공개)' if item['source'].startswith('https://') else ''
        groups.setdefault(group,[]).append(f'{label} {n(value) if type(value) in (int,float) else value}{unit}{marker}')
    applied=[EquationValue(k,' · '.join(v)) for k,v in groups.items()] or [EquationValue('검토 범위',result['title'])]
    if not result['metrics']:
        return applied,[EquationValue('입력 확인 중',result['document']['method'])],[
            EquationValue('다음 확인',result['document']['pending'] or '사용시간·실내 온도와 외기, 가스 및 설비 기록')]
    return applied,[EquationValue(r['label'],r['expression']) for r in result['rows'][:3]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']]
