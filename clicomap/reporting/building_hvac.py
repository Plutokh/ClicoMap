"""Report HVAC inputs, substituted equations and matching displayed results."""

from clicomap.data_access.lifecycle_references import DISCOUNT
from clicomap.planning.building_hvac import ARMS, COOLING_REFERENCE, FIELDS, KIND, assess
from clicomap.planning.documents import fingerprint
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


HOURS = dict(title='공주시 도서관 · 자료실 이용시간',url='https://www.gongjulib.go.kr/_prog/_board/?code=faq&menu_dvs_cd=0502&site_dvs_cd=kr')
RULE = dict(title='공주시 도서관 운영 조례 시행규칙 제3조',url='https://www.law.go.kr/ordinInfoP.do?ordinSeq=1860657')
BEMS = dict(title='박성철 외(2018) · 공공도서관 BEMS 지열 냉방, 표 6·7',url='https://doi.org/10.22696/jkiaebs.20180055')
FEMP = dict(title='미국 DOE FEMP M&V 5.0 · 4.3 및 4.4.3',url='https://www.energy.gov/sites/default/files/2024-10/mv_guide_5_0.pdf')
IPA = dict(title='인천항만공사 · 갑문운영사무소 설치비 및 연간요금 비교',url='https://www.icpa.or.kr/content/view.do?contentKey=610&menuKey=2277')
G2B = dict(title='충청남도공주교육지원청 견적공고 · 제2026-87호',url='https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R26BK01423937&bidPbancOrd=000&fileSeq=2&fileType=&prcmBsneSeCd=01')
METHOD = '같은 냉난방을 제공하는 조건에서 전력량과 비용을 비교합니다. 연간 냉·난방열과 설비별 시스템 효율을 먼저 확인합니다.'


def _row(label,value,unit,expression,basis):
    return dict(label=label,value=value,unit=unit,expression=f'{expression} = {n(value)} {unit}',basis=basis)


def _energy_expr(fields, arm, demand):
    return ' + '.join(f"{n(value)} ÷ {n(fields[f'{arm}_{service}'])}" for service,value in demand.items() if value) or '0'


def _project_rows(f,w):
    arms=w['scenario']
    if len(arms)!=2:
        return []
    g,a=(arms[key] for key in ARMS)
    e=w['effective']
    energy=[_row(f'{ARMS[arm]} 연간 전력',use['energy'],'kWh/년',
                 _energy_expr(e,arm,{'heat':f['heat'],'cool':f['cool']}),'같은 유효 난방·냉방열 제공')
            for arm,use in arms.items()]
    annual_gap=a['energy']-g['energy']
    gap_expr=f"{n(a['energy'])} − {n(g['energy'])}"
    energy.insert(0,_row('연간 전력 차이 · 공기열−지열',annual_gap,'kWh/년',gap_expr,
                        '양수이면 지열의 전력 사용이 더 적음'))
    if years:=f.get('years'):
        energy.insert(1,_row(f'{years}년 누적 전력 차이 · 공기열−지열',years*annual_gap,'kWh',
                            f'{years} × ({gap_expr})','매년 같은 서비스·효율을 적용한 물리적 전력 합계'))
    if g['pv'] is None or a['pv'] is None:
        return energy
    scope=f"{f['years']}년 현재가치"
    cost=[_row(f'{scope} 차이 · 공기열−지열',a['pv']-g['pv'],'원',f"{n(a['pv'])} − {n(g['pv'])}",
               '양수이면 지열의 제시한 비용 범위가 더 낮음')]
    if w['comparison'] and all(x['pv'] is not None for x in w['comparison'].values()):
        base=w['comparison']
        old=base['air']['pv']-base['ground']['pv']
        cost.insert(0,_row('기준안 비용 차이 · 공기열−지열',old,'원',
                           f"{n(base['air']['pv'])} − {n(base['ground']['pv'])}",'기준 설치비·단일 요율'))
        cost.append(_row('조건 변경이 비용 차이에 준 영향',a['pv']-g['pv']-old,'원',
                         f"({n(a['pv'])} − {n(g['pv'])}) − ({n(base['air']['pv'])} − {n(base['ground']['pv'])})",
                         '초기비와 시간대별 전력요율을 함께 변경한 차이'))
    for arm,use in arms.items():
        annual = n(use['bill'])+' + '+n(use['om'])
        cost.append(_row(f'{ARMS[arm]} {scope}',use['pv'],'원',
                         f"{n(use['capex'])} + ({annual}) × Σₜ₌₁…{f['years']} (1+{n(w['rate']/100)})⁻ᵗ",
                         '연말 일정 운영비, 입력한 공통 가격 기준 연도'))
        if f.get('tariff')=='tou':
            share=f[f'{arm}_share']/100
            cost.append(_row(f'{ARMS[arm]} 시간대 전력량 요금',use['bill'],'원/년',
                             f"{n(use['energy'])} × [{n(share)} × {n(f['offpeak'])} + (1 − {n(share)}) × {n(f['peak'])}]",
                             '운영시간이 아닌 전력량의 시간대별 배분'))
    return cost+energy if f.get('mode')=='sensitivity' else [cost[0],*energy,*cost[1:]]


def _extension_rows(w):
    rows=[]
    for arm, ext in w['extension'].items():
        name=ARMS[arm]
        if ext['equipment'] is not None:
            rows.extend((
                _row(name+' 교체 영향',ext['equipment'],'kWh/년',f"{n(ext['unchanged'])} − {n(ext['old'])}",'기존 이용시간 유지'),
                _row(name+' 이용시간 연장 영향',ext['added'],'kWh/년',
                     _energy_expr(w['effective'],arm,ext['loads']),'추가 시간×해당 시간 유효열부하를 먼저 계산'),
                _row(name+' 교체·연장 합계 변화',ext['extended']-ext['old'],'kWh/년',
                     f"{n(ext['equipment'])} + {n(ext['added'])}",'양수는 기존 설비·기존 일정 대비 전력 증가')))
        else:
            rows.append(_row(name+' 이용시간 연장 영향',ext['added'],'kWh/년',
                             _energy_expr(w['effective'],arm,ext['loads']),'교체만의 영향은 기존 효율 입력 시 계산'))
    # Keep both alternatives visible on the first screen.
    return rows if len(rows)<6 else [rows[0],rows[1],rows[4],rows[2],rows[3],rows[5]]


def _verification_rows(w):
    rows=[_row(ARMS[arm]+' 모형−현장 계량',m['residual'],'kWh/년',
               f"{n(m['predicted'])} − {n(m['actual'])}",'사용자가 동일 연도·설비 경계·서비스로 확인한 현장값')
          for arm,m in w['meter'].items()]
    if case:=w['published']:
        for key,label in (('design','준공 설계 효율'),('adjusted','앞선 이틀로 보정한 효율')):
            held=[f"|{n(x[key])} − {n(x['actual'])}|" for x in case['rows'] if x['heldout']]
            rows.append(_row(f'{label} · 검증 2일 MAE',case['errors'][key],'kWh/일',
                             f"({' + '.join(held)}) ÷ {len(held)}",'공개 도서관의 운전 구간 비교 · 공주 대상 시설과 별개'))
    return rows


def build(fields,question,pending):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    w=assess(fields)
    mode=fields.get('mode','compare')
    sources=[]
    inputs=[_input(label,fields[key],unit) for key,(label,unit) in FIELDS.items() if key in fields]
    if fields.get('discount_ref'):
        sources.append(DISCOUNT)
        inputs.append(_input(FIELDS['discount'][0],w['rate'],'%','공개 참고 · 사용자가 선택한 예비타당성 지침',DISCOUNT['url']))
    if fields.get('cooling_ref'):
        sources.append(BEMS)
        inputs.append(_input(FIELDS['ground_cool'][0],COOLING_REFERENCE,'배','다른 도서관 냉방 4일 실측 평균을 적용한 가정',BEMS['url']))
    if 'sunday_closed' in fields:
        inputs.append(_input('일요일 이용 조건','휴관' if fields['sunday_closed'] else '개관'))
    tables={}
    schedule_rows=[]
    if schedule:=w['schedule']:
        sources+= [HOURS,RULE]
        inputs.append(_input('공표 자료실 시간표',schedule['branch'],'','화~금 13시간/일, 주말 9시간/일',HOURS['url']))
        schedule_rows=[_row('자료실 주간 이용시간',schedule['hours'],'시간/주',
                            f"4 × 13 + 9 + {schedule['sunday_hours']}",'정기 월요일 휴관 및 대화의 일요일 조건 · 공휴일 제외 전')]
    if mode=='verify':
        sources+= [BEMS,FEMP]
        case=w['published']
        inputs.extend((_input('실측 사례 설계 시스템 COP',3.4,'배','공개 도서관 냉방 · 히트펌프와 순환·축랭 펌프',BEMS['url']),
                       _input('첫 두 날의 열량 합 ÷ 전력 합',case['fitted'],'배','2018-09-19·20에서만 보정',BEMS['url'])))
        tables['준공 사례 · 계량과 모형 대조']=[
            {'날짜':x['day'],'역할':'후속 검증' if x['heldout'] else '보정 구간','냉방열(kWh)':x['cooling'],
             '계량 전력(kWh)':x['actual'],'설계 효율(kWh)':x['design'],'보정 효율(kWh)':x['adjusted']} for x in case['rows']]
        tables['대상 건물 검증 순서']=[
            {'단계':'경계 맞추기','확인':'운전시간마다 유효열(유량·공급/환수 온도)과 설비·보조 펌프 전력을 같은 계량 경계로 기록'},
            {'단계':'검증 기간 보관','확인':'설치 전 기준을 먼저 고정하고 준공 후 뒤쪽 날짜를 검증용으로 보관. 냉난방 계절·휴관일을 함께 기록'},
            {'단계':'조건 보정','확인':'기온·이용시간·설정온도·재실·외피 공사 등을 맞춘 대조. 건물 전체 계량만 있으면 조명 등 부하를 함께 확인'},
            {'단계':'오차 해석','확인':'같은 날짜의 계량−예측 잔차, 평균절대오차, 계절별 편향을 계산. 정책 절감 추정에는 보정한 기준 운전이 추가로 필요'}]
    if fields.get('show_cost_reference'):
        sources+= [IPA,G2B]
        tables['공개 설치비 · 공사 범위 대조']=[
            {'공개 사례':'공주교육지원청 소속 공주도서관','방식':'공고의 냉난방기 구입·현장설치','비용(원)':103388000,'경계':'2026년 기초금액, 부가세 포함. 시립도서관이나 정산액과 구분'},
            {'공개 사례':'인천항만공사 갑문 사무소','방식':'지열+수축열','비용(원)':320000000,'경계':'600평형 비교의 설치비, 연간 전기요금 8,922,150원'},
            {'공개 사례':'인천항만공사 갑문 사무소','방식':'EHP 시스템에어컨','비용(원)':259000000,'경계':'600평형 비교의 설치비, 연간 전기요금 40,052,616원'}]
    rows=(_verification_rows(w) if mode=='verify' else _extension_rows(w) if mode=='extend' else _project_rows(fields,w))
    rows+=schedule_rows
    if rows:
        tables['숫자를 대입한 식']=[{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]
    winner=None
    if w['scenario']:
        tables['대안별 냉난방·비용']=[
            {'조건':name,'설비':ARMS[arm],'연간 전력(kWh)':x['energy'],'연간 전력량요금(원)':x['bill'],
             '초기비(원)':x['capex'],'연간 비전력 비용(원)':x['om'],'비용 현재가치(원)':x['pv']}
            for name,arms in (('기준',w['comparison']),('현재',w['scenario'])) for arm,x in arms.items()]
        if mode in ('compare','sensitivity') and all(x['pv'] is not None for x in w['scenario'].values()):
            costs=[w['scenario'][arm]['pv'] for arm in ARMS]
            winner='두 안이 같습니다.' if abs(costs[0]-costs[1])<.5 else ('지열이 낮습니다.' if costs[0]<costs[1] else '공기열이 낮습니다.')
    if w['extension']:
        tables['교체와 연장 영향']=[
            {'설비':ARMS[arm],'기존 설비·기존 시간(kWh/년)':x['old'],'교체 후·기존 시간(kWh/년)':x['unchanged'],
             '교체 후·연장 시간(kWh/년)':x['extended'],'교체 영향(kWh/년)':x['equipment'],'연장 영향(kWh/년)':x['added']}
            for arm,x in w['extension'].items()]
    metrics=[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows[:3]]
    summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or METHOD
    if winner:
        summary='입력한 비용 범위에서는 '+winner+' '+summary
    if mode=='verify':
        summary='같은 시간의 냉난방열과 설비 계량전력으로 검증합니다. '+summary
    notes=[
        '연간 전력은 두 대안이 같은 유효 냉난방열과 설정 조건을 제공한다는 입력 기준으로 계산합니다. 용량·한파·피크 대응은 현장 설계 자료가 필요합니다.',
        '운영시간은 서비스 조건입니다. 냉난방열이나 경부하 전력 비중은 시간표에서 자동 환산하지 않습니다.',
        '현재가치는 입력 기준연도의 일정 연말 운영비와 초기비를 합한 비교입니다. 교체·잔존·요금 상승·피크 기본료는 별도이며 입력 비전력 비용의 범위를 확인합니다.',
        '공표 사업비와 냉방 실측 사례는 각 원래 시설·계량 범위에 한정됩니다. 새 대상의 실제 값이나 지역 PM2.5 농도·건강편익은 별도 근거가 필요합니다.']
    document=dict(work=w,pending=pending,scope_pending=not rows,method=METHOD,
                  source_snapshot=dict(sources=list({s['url']:s for s in sources}.values())))
    return _envelope(KIND,'건물 냉난방 · 지열과 공기열',summary,metrics,rows,inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    seal=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('건물 냉난방 계산의 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    groups={}
    f=result['adapter_request']['fields']
    needed={
        'verify':('설계 시스템 COP','두 날','계량','지역'),
        'extend':('효율','유효','추가','지역','일요일'),
    }.get(f.get('mode'),())
    for item in result['inputs']:
        label,value,unit=(item[k] for k in ('label','value','unit'))
        if needed and not any(term in label for term in needed):
            continue
        if any(k in label for k in ('요율','비중','초기비','비전력','할인','비용 기준')):
            group='사업비·전기 요율'
        elif any(k in label for k in ('열','효율','계량','부하','추가','COP','두 날')):
            group='설비·부하·계량'
        else:
            group='기간·운영 조건'
        marker=' (공개)' if item['source'].startswith('https://') else ''
        groups.setdefault(group,[]).append(f'{label} {n(value) if type(value) in (int,float) else value}{unit}{marker}')
    applied=[EquationValue(key,' · '.join(vals)) for key,vals in groups.items()] or [EquationValue('검토 범위',result['title'])]
    if not result['metrics']:
        return applied,[EquationValue('입력 확인 중',METHOD)],[EquationValue('다음 확인',result['document']['pending'] or '건물 열수요와 지열·공기열 효율')]
    return applied,[EquationValue(r['label'],r['expression']) for r in result['rows'][:3]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']]
