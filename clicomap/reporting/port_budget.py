"""Present a port budget comparison with replayable emission and funding calculations."""

from clicomap.planning.port_budget import (
    BUDGET_SCOPES, PM10_FRACTION, PROJECTS, PROFILES, SEASONS, SPECS, assess, missing,
)
from clicomap.planning.shore_vessel_reference import SOURCE as SHIP_REFERENCE
from .shore_cost_boundary import format_value as n
from .shore_berth import VESSEL_SOURCE
from .worked_model import EquationValue


KIND = 'port_budget'
TITLE = '육상전력·방풍망 공공예산 비교'
METHOD = '동일 예산 범위에서 공공 부담을 계산하고 선박 NOx와 야적장 직접 PM10을 각각 비교합니다.'
EPA = dict(title='미국 EPA AP-42 §13.2.5 · 풍식 함수, 입경계수, 표 13.2.5-2',
           url='https://gaftp.epa.gov/ap42/ch13/s025/final/c13s02-5.pdf')
DANYANG = dict(title='한국기상학회 · 단양 시멘트 야적장 방풍벽 연구',
               url='https://www.kci.go.kr/kciportal/landing/article.kci?arti_id=ART001222671')
DANGJIN = dict(title='평택지방해양수산청 · 송악부두 11번 육상전원공급설비 가동',
               url='https://www.airkorea.or.kr/portal/web/board/7/1387/?page=59')
NABO = dict(title='국회예산정책처 · 평택·당진항 2선석의 육상전원 이용현황',
            url='https://www.nabo.go.kr/board/file/down.do?fid=33317111',locator='본문 277쪽, 2022년 2월 기준 표')
DESIGN = dict(title='해양수산부 공고 제2026-795호 · 6개 항만 AMP 설계용역',
              url='https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R26BK01445739&bidPbancOrd=000&fileSeq=2&fileType=&prcmBsneSeCd=05')
GUNSAN = dict(title='군산지방해양수산청 · 군산항 방진벽 설치 완공사업',
              url='https://gunsan.mof.go.kr/ko/page.do?menuIdx=1035')


def _name(actions):
    return ' + '.join(PROJECTS[key] for key in actions) or '미시행'


def _bounds(fields):
    facts = [
        (GUNSAN,'군산항 방진벽','2,492m · 총사업비 8,757백만원','별도 항만의 공사 범위와 공표 총사업비 · 당진 견적에는 적용하지 않음'),
        (DANYANG,'단양 시멘트 야적장','높이 30m · 개구율 50% 비교안','해당 모사의 마찰속도 결과 · 당진 제거율에는 적용하지 않음'),
    ]
    if '당진' in fields.get('region','') or '평택' in fields.get('region',''):
        facts[:0] = [
            (DANGJIN,'평택·당진항 시범설비','송악부두 11번·동부두 13번','2021년 가동 발표'),
            (NABO,'평택·당진항 2선석 합계','2022년 2월 기준 누적 124항차',
             '공표 이용실적 · 선석별 전력량·운영비 또는 연간 이용횟수로 환산하지 않음'),
            (DESIGN,'2026년 6개 항만 8선석 AMP','설계비 693,000,000원 · 평택·당진항 3선석 포함',
             '설계용역 공고액 · 당진 단독 설치비나 계약·지급액에는 적용하지 않음'),
        ]
    return facts


def _plan_rows(work,basis):
    return [{'대안':_name(row['actions']),'공공 지출(원)':row['cost'],'공공예산 잔액(원)':row['remaining'],
             '예산 판정':'충족' if row['eligible'] else '초과' if row['eligible'] is False else '비용 확인 필요',
             '육상전력 '+basis+'(kg/년)':row['totals']['NOx'],'야적장 직접 PM10(kg/년)':row['totals']['PM10']}
            for row in work['plans']]


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    mode = fields['mode']
    basis = '순NOx' if fields.get('nox_basis')=='net' else '직접 NOx'
    facts = _bounds(fields)
    inputs = [_input(name,fields[key],unit,'사용자 입력 · 대상 사업 시나리오') for key,(name,unit,_) in SPECS.items() if key in fields]
    if 'region' in fields:
        inputs.insert(0,_input('검토 지역',fields['region']))
    if 'scope' in fields:
        inputs.append(_input('예산 범위',BUDGET_SCOPES[fields['scope']]))
    if profile := PROFILES.get(fields.get('profile')):
        inputs.append(_input('임계 마찰속도',profile[1],'m/s',profile[0]+' · 사용자 선택 대용값',EPA['url']))
    if work.get('ship_factor_shaft') is not None:
        inputs.extend([
            _input('선내 축출력 NOx 계수',work['ship_factor_shaft'],'g/kWh축',
                   f"EPA C3 중속 보조디젤 MGO/MDO Tier {fields['ship_tier']} · 표 3.5 대용값",SHIP_REFERENCE['url']),
            _input('선내 전기생산 NOx 계수',work['ship_factor'],'g/kWh',
                   'EPA 공개계수와 사용자 발전효율로 환산한 대용값',SHIP_REFERENCE['url']),
        ])
    if 'area' in fields or mode=='wind':
        inputs.append(_input('풍식 PM10 입경계수',PM10_FRACTION,'','AP-42 건조 표면 풍식 공표 계수',EPA['url']))
    metrics = []
    tables = {
        '설비·사업비·연구 공개 범위': [
            {'자료':source['title'],'대상':site,'확인값':value,'적용 범위':scope} for source,site,value,scope in facts],
    }
    parts = []
    if mode!='evidence':
        tables['계절별 방풍망 풍식'] = [
            {'기간':SEASONS[key],'독립 교란 구간(회)':row['count'],'설치 전 u*(m/s)':row['before_u'],
             '설치 후 u*(m/s)':row['after_u'],'전 풍식량(g/m²)':row['before'],'후 풍식량(g/m²)':row['after'],
             '직접 PM10 감축(kg)':row['kg']} for key,row in work['seasons'].items()]
        if mode=='compare':
            tables['공공예산과 물질별 감축'] = _plan_rows(work,basis)
            tables['사업별 설치·운영 부담'] = [
                {'사업':PROJECTS[key],'공공 설치비(원)':row['initial'],'민간 설치부담(원)':row['private'],
                 '연간 공공 운영비(원/년)':row['annual'],'예산에 반영한 비용(원)':row['applied']} for key,row in work['costs'].items()]
            if work['impacts']['NOx'] is not None:
                metrics.append(_metric('육상전력 '+basis+' 감축',work['impacts']['NOx'],'kg/년','같은 연간 전력량'))
        if work['impacts']['PM10'] is not None:
            metrics.append(_metric('방풍망 직접 PM10 감축',work['impacts']['PM10'],'kg/년','건조 노출면의 독립 교란 구간 합'))
        elif mode=='wind' and work['seasons']['winter']['kg'] is not None:
            metrics.append(_metric('겨울 방풍망 직접 PM10 감축',work['seasons']['winter']['kg'],'kg/겨울','제공한 겨울 교란 구간'))
    if mode=='wind':
        winter = work['seasons']['winter']['kg']
        if winter is not None:
            parts.append(f'입력한 겨울의 직접 PM10은 {n(winter)}kg 줄어듭니다.')
        else:
            parts.append('겨울 강풍이 방풍망의 편익을 바꿀 수 있습니다. 설치 전후의 표면 마찰속도를 같은 교란 구간에서 비교하고 임계속도를 넘은 양에 풍식 함수를 적용합니다.')
        if winter is not None and (annual:=work['impacts']['PM10']) is not None:
            parts.append(f'겨울과 그 외의 기간을 합치면 직접 PM10은 연 {n(annual)}kg 줄어듭니다.')
        parts.append('연간 예산 우선순위는 같은 1년 전체의 효과와 공공 지출이 있어야 판단할 수 있습니다.')
    elif mode=='evidence':
        parts.append('육상전력은 같은 선석·기간의 계량 kWh와 선내 전기생산 NOx 계수가 필요합니다. 방풍망은 같은 방향·노출면·교란 조건의 설치 전후 마찰속도를 비교합니다. 공개 설비·공사비와 연구 자료의 범위를 표에서 확인할 수 있습니다.')
        if '당진' in fields.get('region',''):
            parts.append('평택·당진항 두 시범선석의 합계는 2022년 2월 기준 누적 124항차입니다. 같은 현장의 두 효과와 지출을 검증하려면 선석별 전력량과 방풍망의 설치 전후 자료가 더 필요합니다.')
    else:
        both = work['plans'][-1]
        if both['cost'] is not None:
            metrics.append(_metric('동시 시행 공공 지출',both['cost'],'원',BUDGET_SCOPES[fields['scope']]))
            if both['eligible'] is not None:
                disposition = '예산에 들어옵니다' if both['eligible'] else f"예산을 {n(abs(both['remaining']))}원 초과합니다"
                parts.append(f"동시 시행에 공공 {n(both['cost'])}원이 필요해 {disposition}.")
        decision = work['decision']
        if metrics and both['cost'] is None:
            parts.append(' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in metrics)+'.')
        status = decision['status']
        if status=='ranked':
            parts.append('입력한 기준에서 우선할 대안은 '+', '.join(_name(actions) for actions in decision['best'])+'입니다.')
            if fields.get('decision_policy')=='requested_impacts':
                choices = [row for row in work['plans'] if row['actions'] in decision['best']]
                parts.append('해당 대안의 공공 지출은 '+n(choices[0]['cost'])+'원입니다.')
                missing_impacts = [material for material,value in work['impacts'].items() if value is None]
                if missing_impacts:
                    parts.append('자료가 없는 '+'·'.join(missing_impacts)+'는 추가 자료가 확보되면 별도로 비교할 수 있습니다.')
        elif status=='target_unmet':
            parts.append('공공예산 안에서 입력한 물질별 목표를 모두 충족하는 대안이 없습니다.')
        elif status=='over_budget':
            parts.append('입력한 공공예산으로는 두 사업 모두 단독 시행 비용이 한도를 넘습니다.')
        elif status=='tradeoff':
            choices = decision['frontier']
            parts.append('비용과 물질별 효과를 함께 비교한 대안은 '+', '.join(_name(actions) for actions in choices)+'입니다.')
        if not parts:
            parts.append('같은 공공예산으로 육상전력과 방풍망을 단독 또는 동시 시행할 수 있는지 검토합니다. 선박 NOx와 야적장 직접 PM10은 각각 계산합니다.')
    notes = [
        '후보는 전체 설치안 1건씩으로 비교합니다. 같은 기준연도의 단가와 연간 공공 운영비를 기간 동안 유지하는 조건입니다. 선사의 설치부담과 공공 운영비는 별도로 입력합니다.',
        '육상전력의 선박 NOx와 방풍망의 야적장 직접 PM10만 대조합니다. 육상전력의 기타 물질과 야적·하역·트럭의 다른 배출, 지역 농도와 건강 효과는 별도 평가 범위입니다.',
        'AP-42 풍식은 건조한 노출면을 대상으로 교란 사이의 최대풍에 대응하는 표면 마찰속도를 씁니다. 같은 마찰속도 조건의 독립 구간만 반복 적용합니다. 현장 실측 PM10 농도로 환산하지 않습니다.',
    ]
    if fields.get('ship_tier'):
        notes.append('EPA 대용값은 정박 중 해당 Tier의 배출 특성이 적용되는 C3 중속 보조디젤·MGO/MDO 조건입니다. 전기생산 kWh를 사용자 발전효율로 환산합니다.')
    doc = dict(work=work,method=METHOD,scope_pending=not metrics,
               source_snapshot={'sources':[EPA,VESSEL_SOURCE,*([SHIP_REFERENCE] if fields.get('ship_tier') else []),
                                           *(source for source,*_ in facts)]})
    return _envelope(KIND,TITLE,' '.join(parts),metrics,[],inputs,doc,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('항만 예산 비교의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def _wind_equation(row, fields, title):
    if row['count']==0:
        return EquationValue(title+' 직접 PM10','입력한 교란 구간 0회 → 0 kg')
    return EquationValue(title+' 직접 PM10',
                         f"{n(row['count'])} × {n(fields['area'])} × 0.5 × [{n(row['before'])} − {n(row['after'])}] ÷ 1,000 ≈ {n(row['kg'])} kg")


def columns(result):
    work, fields = result['document']['work'],result['adapter_request']['fields']
    mode = fields['mode']
    if mode=='evidence':
        facts = _bounds(fields)
        return ([EquationValue(site,value) for _,site,value,_ in facts[:2]],
                [EquationValue('원장 대조','같은 기간·선석의 kWh 및 선내 계수 · 같은 노출면의 설치 전후 마찰속도')],
                [EquationValue('확인 범위','공개 설비·공사비·연구 · 대상 현장의 두 효과는 추가 자료 필요')])
    inputs, steps = [], []
    if mode=='compare':
        if 'budget' in fields:
            inputs.append(EquationValue(BUDGET_SCOPES.get(fields.get('scope'),'공공 예산 범위 확인'),n(fields['budget'])+' 원'))
        a,b = work['costs'].values()
        both = work['plans'][-1]
        if both['cost'] is not None:
            expanded = []
            basis = []
            for key,data in work['costs'].items():
                if key+'_public' in fields:
                    expanded.append(n(data['initial']))
                    basis.append(f"{PROJECTS[key]} {n(data['initial'])}원(공공분 직접 입력)")
                else:
                    capex = n(fields[key+'_capex'])
                    expanded.append(f"{capex} − {n(data['private'])}")
                    basis.append(f"{PROJECTS[key]} {capex} → {n(data['initial'])}원")
            inputs.append(EquationValue('사업별 공공 설치비',' · '.join(basis)))
            if fields.get('scope')=='program':
                expanded.append(f"{n(fields['years'])} × ({n(a['annual'])} + {n(b['annual'])})")
            steps.append(EquationValue('동시 시행 공공 지출',' + '.join(f'({item})' for item in expanded)+f" = {n(both['cost'])} 원"))
            if both['remaining'] is not None:
                fits = both['remaining'] >= 0
                first,second = (fields['budget'],both['cost']) if fits else (both['cost'],fields['budget'])
                steps.append(EquationValue('동시 시행 '+('예산 잔액' if fits else '예산 초과액'),
                    f"{n(first)} − {n(second)} = {n(abs(both['remaining']))} 원"))
        if work['impacts']['NOx'] is not None:
            value = work['impacts']['NOx']
            shaft = work.get('ship_factor_shaft')
            rate = f"{n(shaft)} ÷ {n(fields['efficiency'])}%" if shaft is not None else n(fields['ship_factor'])
            engine = f" (EPA Tier {fields['ship_tier']} 대용)" if shaft is not None else ''
            if fields.get('nox_basis')=='net':
                rate += f" − {n(fields['grid_factor'])}"
            inputs.append(EquationValue('육상전력 대체량·배출계수',f"{n(fields['energy'])} kWh/년 · {n(work.get('ship_factor',fields.get('ship_factor')))} g/kWh{engine}"))
            steps.append(EquationValue('육상전력 NOx',f"{n(fields['energy'])} × ({rate}) ÷ 1,000 ≈ {n(value)} kg/년"))
    if (mode=='wind' or work['impacts']['PM10'] is not None) and any(row['kg'] is not None for row in work['seasons'].values()):
        threshold = work['threshold']
        basis = PROFILES[fields['profile']][0]+' · 대용' if 'profile' in fields else '사용자 입력'
        if any(row['before'] is not None for row in work['seasons'].values()):
            inputs.append(EquationValue('야적장 면적·임계 마찰속도',f"{n(fields['area'])} m² · {n(threshold)} m/s ({basis})"))
            if mode=='wind':
                steps.append(EquationValue('표면 마찰속도 u의 풍식 함수','d = max(u − 임계값, 0) · 풍식량 = 58d² + 25d'))
        for key,row in work['seasons'].items():
            if row['kg'] is not None:
                steps.append(_wind_equation(row,fields,SEASONS[key]))
    outputs = [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in result['metrics']]
    if mode=='compare' and both['remaining'] is not None:
        outputs.append(EquationValue('동시 시행 '+('예산 잔액' if both['remaining']>=0 else '예산 초과액'),
                                     n(abs(both['remaining']))+' 원'))
    if mode=='compare' and work['decision']['status']=='ranked':
        chosen = work['decision']
        criteria = [f'{key} 최소 {n(value)} kg/년' for key,value in chosen['targets'].items()]
        if objective := fields.get('objective'):
            criteria.append(objective+' 우선')
        inputs.append(EquationValue('우선 선정 기준',' · '.join(criteria)))
        choices = [row for row in work['plans'] if row['actions'] in chosen['best']]
        outputs.append(EquationValue('우선 대안',', '.join(_name(row['actions']) for row in choices)
                                     +f" · 공공 {n(choices[0]['cost'])} 원"))
    if not outputs:
        outputs.append(EquationValue('다음 확인',missing(fields,work)[1] or '항만 비용과 물질별 효과를 비교'))
    return (inputs or [EquationValue('대상 범위',fields.get('region',TITLE))],
            steps or [EquationValue('비교 식','공공 설치비 = 전체 설치비 − 민간 부담 · 물질별 kg는 각각 계산')],
            outputs)
