"""Evaluate direct stack-emission changes from dated outage and restart blocks."""

from collections import defaultdict
from datetime import date, timedelta
from math import fsum, isfinite

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


INTENT = 'power_maintenance'
TITLE = '발전소 정지·재가동 일정 평가'
POLLUTANTS = ('NOx','SOx','총먼지','PM10','PM2.5')
REQUIRED = {'start':'정지 시작일(YYYY-MM-DD)','stop':'정지 일수','normal':'정상 배출(kg/일)',
            'restart':'재가동 일수','excess':'재가동 추가 배출(kg/일)'}
EXAMPLE = ('“대안 A 1호기 2027-03-30부터 4일 정지, 정상 배출 100kg/일, '
           '재가동 2일, 재가동 추가 배출 15kg/일”')
SOURCES = (
    {'title':'전력거래소 발전기별 예방정비 계획 · 영흥 1호기',
     'url':'https://kpx.or.kr/boardDownload.es?bid=0018&list_no=73552&seq=1'},
    {'title':'한국남동발전 영흥 1호기 · 2024년 12월 발전정비 현황',
     'url':'https://www.data.go.kr/data/15155898/fileData.do',
     'raw_sha256':'31f5dbb1f9630ba3433cc47e161bca08ab670a50234e9f7355ec33b1d413d48d'},
    {'title':'한국남동발전 · 대기오염물질 월별 평균 농도',
     'url':'https://www.koenergy.kr/kosep/gv/nf/dt/nfdt02/main.do?menuCd=FN0912020204'},
)
LIMITS = ['정지일에는 해당 호기의 기준 배출을 전부 피한다고 두고, 재가동 추가량은 정상 가동을 넘는 양만 입력합니다.',
          '현장 배출의 변화입니다. 다른 발전소의 대체 발전이나 지역 대기농도에는 별도 자료가 필요합니다.',
          '공표 정비계획은 계획 시각입니다. 기동·정지 실적과 같은 호기·시간의 유효 굴뚝 질량을 확보해 실제를 확인합니다.']


def evidence():
    start,end = date(2024,1,1),date(2025,7,1)
    december = (date(2024,12,1),date(2025,1,1))
    calendar_days = (min(end,december[1])-max(start,december[0])).days
    slots = 744
    return dict(start=start.isoformat(),end=end.isoformat(),days=(end-start).days,
                overlap_days=calendar_days,expected_slots=31*24,recorded_slots=slots,undocumented_value=757)


def _calendar(events,year):
    daily = []
    end_by_unit = {}
    for event in sorted(events,key=lambda row:(row['case'],row['unit'],row['start'])):
        start = date.fromisoformat(event['start'])
        stop_days,restart_days = event['stop'],event['restart']
        rates = event['normal'],event['excess']
        case_unit = event['case'],event['unit']
        if (case_unit[0] not in ('A','B') or type(case_unit[1]) is not int or not 1<=case_unit[1]<=6
                or type(stop_days) is not int or not 1<=stop_days<=366 or type(restart_days) is not int or not 0<=restart_days<=90
                or any(type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1e7 for v in rates)):
            raise ValueError('대안, 호기 번호, 정지·재가동 일수, kg/일 값을 확인해 주세요.')
        if restart_days==0 and rates[1]!=0:
            raise ValueError('재가동 일수가 0일이면 적용할 재가동 추가 배출도 0으로 지정해 주세요.')
        end = start+timedelta(days=stop_days+restart_days)
        if year and (start.year!=year or (end-timedelta(days=1)).year!=year):
            raise ValueError(f'평가 연도 {year} 안에 정지와 재가동이 모두 포함되도록 날짜를 알려주세요.')
        if start<end_by_unit.get(case_unit,start):
            raise ValueError('한 대안에서 같은 호기의 정지·재가동 날짜가 겹칩니다. 일정을 하나씩 확인해 주세요.')
        end_by_unit[case_unit] = end
        for i in range(stop_days+restart_days):
            stop = i<stop_days
            daily.append(dict(case=case_unit[0],unit=case_unit[1],day=(start+timedelta(days=i)).isoformat(),
                              avoided=rates[0] if stop else 0,excess=0 if stop else rates[1]))
    return daily


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    observed = evidence()
    is_reference = fields.get('maintenance_review',False)
    events = fields.get('maintenance_events',[])
    pollutant = fields.get('maintenance_pollutant')
    year = fields.get('maintenance_year')
    inputs = [_input('검토 사업장','옹진군 영흥발전본부')]
    if year:
        inputs.append(_input('평가 연도',year,'년'))
    if pollutant and not fields.get('maintenance_ambient'):
        inputs.append(_input('굴뚝 배출 물질',pollutant))
    if 'restart_hint' in fields:
        inputs.append(_input('검토할 재가동 기간',fields['restart_hint'],'일'))
    tables = {'공개자료 대조':[
        dict(근거='전력거래소 계획',범위='영흥 1호기 · 2024-01-01 00:00 ~ 2025-07-01 00:00',활용='계획상 정비 기간'),
        dict(근거='한국남동발전 정비 표',범위='영흥 1호기 · 2024년 12월 전체',활용='31일 × 24시간의 자료 범위'),
        dict(근거='굴뚝 농도 공개표',범위='영흥 1~2호기 묶음 · 2024년 12월',활용='월평균 농도 범위 확인. 1호기 기동 시점 질량에는 개별 운영·배출 원장이 필요'),
    ]}
    metrics,proof = [],[]

    def add(label,expression,value,unit,basis):
        metrics.append(_metric(label,value,unit,basis))
        proof.append(dict(label=label,expression=expression,value=value,unit=unit,basis=basis))

    pending,prompt = (),''
    if fields.get('maintenance_ambient'):
        summary = ('주변 대기농도는 같은 측정소의 유효 관측을 실제 정비일과 대조일로 나눠 비교합니다. '
                   '비슷한 요일·계절과 풍향·풍속을 맞추고 같은 시간대의 배경 측정소도 확인합니다.')
        prompt = ('비교에는 관측소 이름, 실제 정비 날짜, 비교할 날짜, 그리고 PM2.5나 PM10 같은 관측 물질이 필요합니다. '
                  '현재 연결한 정비계획과 굴뚝 자료로 주변 농도 차이를 계산할 수 없습니다.')
    elif is_reference:
        inputs.append(_input('공개 자료 시간 범위','영흥 1호기 · 2024년 12월','','공개 실적',SOURCES[1]['url']))
        add('공표 정비 시각의 자료 범위','31 × 24',observed['expected_slots'],'시간 슬롯','정비 표에 행이 있는 시각 범위')
        add('정비표 시간 슬롯 포함률','744 ÷ 744 × 100',100,'%', '공개 파일 고유 시각 수 ÷ 해당 달 시간 슬롯 수')
        add('계획 기간의 12월 범위','2025-01-01 − 2024-12-01',observed['overlap_days'],'일','공표 정비계획과 해당 달의 달력 교집합')
        summary = ('영흥 1호기 2024년 12월은 정비계획 범위에 31일 포함되고, 같은 달 정비표의 시간 슬롯은 744/744개입니다. '
                   '실제 정지·재가동과 추가 배출을 확인하려면 같은 호기의 운전 사건별 시각·유효 굴뚝 질량이 필요합니다.')
        if year and year!=2024:
            summary += f' 이 자료의 대상 연도는 2024년이며, {year}년 일정은 해당 연도의 자료가 필요합니다.'
    else:
        incomplete = next((e for e in events if not REQUIRED.keys()<=e.keys()),None)
        if not events:
            pending,prompt = ('maintenance_event',),'대안별 호기, 정지 시작일·일수, 정상 배출과 재가동 추가 배출을 알려주세요. '+EXAMPLE+'처럼 입력할 수 있습니다.'
            if fields.get('maintenance_generation_only'):
                prompt = ('발전량만으로 재가동 추가 배출을 정할 수 없습니다. 우선 호기와 정지 시작일·일수를 알려주세요. '
                          '같은 호기의 정상 배출량과 재가동 추가량을 확보하면 kg을 계산합니다.')
        elif incomplete:
            needed = [label for key,label in REQUIRED.items() if key not in incomplete]
            pending,prompt = ('maintenance_event',),f"대안 {incomplete['case']} {incomplete['unit']}호기의 "+', '.join(needed)+'을 알려주세요.'
        elif pollutant not in POLLUTANTS:
            pending,prompt = ('maintenance_pollutant',),'입력한 kg/일은 어떤 물질의 배출량인가요? NOx, SOx, 총먼지, PM10, PM2.5 중 하나를 알려주세요.'
        elif fields.get('maintenance_compare') and len({r['case'] for r in events})<2:
            pending,prompt = ('maintenance_event',),'비교하려면 다른 대안의 호기·정지 시작일과 재가동 조건도 알려주세요.'
        incomplete_cases = {row['case'] for row in events if not REQUIRED.keys()<=row.keys()}
        ledger = _calendar([event for event in events if event['case'] not in incomplete_cases],year)
        if pollutant in POLLUTANTS:
            monthly = defaultdict(lambda:([],[]))
            for row in ledger:
                avoided,extra = monthly[row['case'],row['day'][:7]]
                avoided.append(row['avoided'])
                extra.append(row['excess'])
            rollup = defaultdict(lambda:([],[]))
            monthly_rows = []
            for (case,month),(saved,extra) in sorted(monthly.items()):
                a,b = fsum(saved),fsum(extra)
                monthly_rows.append(dict(대안=case,월=month,정지_회피_kg=a,재가동_추가_kg=b,순감축_kg=a-b))
                rollup[case][0].append(a)
                rollup[case][1].append(b)
            for case,(saved,extra) in sorted(rollup.items()):
                a,b=fsum(saved),fsum(extra)
                add(f'대안 {case} {pollutant} 순감축',f'{n(a)} − {n(b)}',a-b,'kg','양수는 감소, 대상 호기의 사용자 시나리오')
            if not incomplete and len(rollup)==2:
                a,b = (p['value'] for p in proof)
                add(f'대안 B − A {pollutant} 순감축 차이',f'{n(b)} − {n(a)}',b-a,'kg','양수는 대안 B가 더 감축')
            for event in events:
                if event['case'] in incomplete_cases:
                    continue
                row = f"{event['start']} · 정지 {event['stop']}일 × {n(event['normal'])}kg/일 · 재가동 {event['restart']}일 × {n(event['excess'])}kg/일"
                inputs.append(_input(f"대안 {event['case']} {event['unit']}호기",row,'','사용자 가정'))
            if monthly_rows:
                tables = {'월별 굴뚝 배출 변화':monthly_rows,**tables}
        summary = (' · '.join(f"{p['label']} {n(p['value'])}kg" for p in proof)+'입니다. 정지일 회피량에서 재가동 추가량을 빼고 달력 월별로 배분했습니다.' if proof else
                   '호기별 정지일 회피량과 재가동 추가량을 월별로 합산합니다. 발전량만 있는 경우 출력 감소와 정상 배출량을 구분해 확인해야 합니다.')
    doc = dict(method=TITLE,maintenance_proof=proof,maintenance_evidence=observed,maintenance_pending=[list(pending),prompt],
               source_snapshot={'sources':list(SOURCES)})
    if not proof:
        doc['scope_pending'] = prompt
    return _envelope('coal_emissions',TITLE,summary,metrics,[],inputs,doc,LIMITS,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    fields,doc = result['adapter_request']['fields'],result['document']
    proof = doc['maintenance_proof']
    inputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}".strip()) for row in result['inputs'][:4]]
    if not proof:
        formula = ('같은 측정소의 정비일 유효평균 − 대조일 유효평균' if fields.get('maintenance_ambient') else
                   '정지일 × 정상 배출 − 재가동일 × 추가 배출')
        return inputs,[EquationValue('계산식',formula)],[EquationValue('확인할 조건',doc['scope_pending'])]
    formulas = [EquationValue(p['label'],f"{p['expression']} = {n(p['value'])} {p['unit']}") for p in proof]
    if not fields.get('maintenance_review'):
        ready = {p['label'].split()[1] for p in proof if '순감축 차이' not in p['label']}
        events = [e for e in fields['maintenance_events'] if e['case'] in ready]
        inputs = [EquationValue(f"대안 {e['case']} {e['unit']}호기",f"{e['start']} · 정지 {e['stop']}일 × {n(e['normal'])}kg/일 · 재가동 {e['restart']}일 × {n(e['excess'])}kg/일") for e in events[:3]]
        formulas += [EquationValue('호기별 대입',f"{e['stop']} × {n(e['normal'])} − {e['restart']} × {n(e['excess'])} = {n(e['stop']*e['normal']-e['restart']*e['excess'])} kg") for e in events[:1]]
    return inputs,formulas,[EquationValue(p['label'],f"{n(p['value'])} {p['unit']}") for p in proof]
