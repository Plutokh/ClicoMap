"""Create a reproducible grant, activity and measurement record."""

from copy import deepcopy
import re

from clicomap.data_access.cooking import load_cooking
from clicomap.planning.cooking import POLLUTANTS
from clicomap.planning.cooking_duct_reference import SOURCE as DUCT_SOURCE, SPECIES as DUCT_PARTICLES
from clicomap.planning.cooking_program import GROUPS, INPUTS, SCOPES, SEOUL_SOURCE, compare
from clicomap.planning.documents import fingerprint


KIND = 'cooking_program'
DUCT_TAB = '덕트 질량과 감축'
DUCT_TABLE = '조리량과 집진 전후 덕트 질량'
TITLE = '음식점 조리매연 지원 검토'
METHOD = '재원별 점포당 금액으로 설치 대수를 계산합니다. 집진안의 미처리 입자량과 덕트·보행자 농도는 서로 다른 지표로 검토합니다.'
LIMITS = [
    '공고를 선택하면 2026년 서울시 설치 지원의 부가세 제외 인정 순설치비 기준으로 비교합니다. 예산과 점포 수는 사용자 조건이며, 선정·접수·지급 결과는 관할 공고에서 확인합니다.',
    '연구 자료의 기술군 설치비는 예비 비교 가격입니다. 점포 실제 견적, 지자체 지급액, 필터 교체비는 따로 확인합니다.',
    '조리매연은 입력한 연간 활동·질량분율과 같은 조리기구·후드·덕트 조건에 따른 미처리 경로 차입니다. 공개 덕트 농도 제거율은 이 질량 계산에 대입하지 않습니다.',
    '보행자 높이 농도는 동시간대 배경·기상·교통 및 비교 지점을 확인해야 정책 효과로 해석할 수 있습니다. 주민 노출에는 체류시간과 인구 경계가 별도로 필요합니다.',
]


def shown(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.') if value is not None else '조건 확인'


def focus(question, *, duct_study=False):
    for turn in reversed(question.splitlines()):
        if re.search(r'보행자|덕트.*(?:농도|재는)|공개\s*관측|골목.*도시\s*전체',turn) and not (
                duct_study and re.search(r'현장\s*(?:실측|측정)(?:값|자료)?\s*만',turn)):
            return '농도 근거'
        if duct_study and re.search(r'연구|원육|조리량|구이량|감축|질량|포집률|전달률|철판|직화|점포|PM\s*(?:2\.5|10)',turn,re.I) and not re.search(
                r'예산|보조금|지원금|구비|필터비|설치비|자부담',turn):
            return DUCT_TAB
        if re.search(r'주말|평일|총배출|감축.*(?:량|비교)|포집률|질량\s*제거율',turn):
            return '조리시간과 감축'
        if re.search(r'예산|보조금|지원금|구비|단가|필터|설치비|점주|자부담',turn):
            return '지원 예산'
    return DUCT_TAB if duct_study else '지원 예산'


def build(fields, question, pending=None, *, data=None):
    data = load_cooking() if data is None else data
    work = compare(fields, data)
    cost, observed, effects = (work[key] for key in ('cost','observed','effects'))
    notice = cost.get('notice')
    metrics, inputs, tables = [], [], {}

    def metric(label, value, unit, basis):
        if value is not None:
            metrics.append(dict(label=label,value=value,unit=unit,basis=basis))

    if 'region_name' in fields:
        inputs.append(dict(label='대상 지역',value=fields['region_name'],unit='',basis='사용자 지정',source='대화'))
    for key,(title,unit) in INPUTS.items():
        if key in fields:
            inputs.append(dict(label=title,value=fields[key],unit=unit,basis='사용자 조건',source='대화'))
    if fields.get('rule') == 'seoul2026':
        inputs.extend(dict(label=INPUTS[key][0],value=cost[src],unit=INPUTS[key][1],
                           basis='공개 공고 적용 조건',source=SEOUL_SOURCE)
                      for key,src in (('rate_pct','rate'),('max_krw','cap')))
    if notice:
        items = (('공고 보조율', 'rate_pct', '%'), ('공고 총사업비 상한', 'eligible_cost_cap_krw', '원/곳'),
                 ('공고 공공지원금 상한', 'grant_cap_krw', '원/곳'), ('공고 모집 물량', 'announced_units', '곳'),
                 ('회차별 배정 공공지원금', 'public_budget_krw', '원'),
                 ('공고 모집 범위', 'window', ''), ('공고 지원대상', 'eligibility', ''))
        detail_sources = {'grant_cap_krw':'grant_source', 'announced_units':'units_source'}
        inputs.extend(dict(label=label,value=notice[key],unit=unit,basis='해당 시·연도·회차 공개 공고',
                           source=notice.get(detail_sources.get(key),notice)['url'])
                      for label,key,unit in items if key in notice)
    if ref := cost['reference']:
        inputs.append(dict(label=ref['label']+' 설치 참고비',value=cost['installation'],unit='원/곳',
                           basis='기술군 참고비',source=ref['locator']))

    money = {
        'grant':('점포당 공공지원금','원/곳'), 'district':('점포당 구비 부담','원/곳'),
        'count':('설치 가능 점포','곳'), 'spent':('검토 재원 설치 지출','원'), 'balance':('검토 재원 잔액','원'),
        'owner':('점포당 순설치 자부담','원/곳'), 'owner_total':('지원점포 순설치 자부담 합계','원'),
        'filter_y':('점포당 연간 필터비','원/곳·년'), 'filter_total':('지원점포 연간 필터비','원/년'),
    }
    if notice:
        money['announced'] = ('공고 모집 물량','곳')
        if cost['grant_basis']=='notice_cap':
            money['grant'] = ('점포당 공고 최대 지원액','원/곳')
        elif cost['grant_basis']=='notice_allocation_proxy':
            money['grant'] = ('점포당 계획 지원액 · 균등 배분 가정','원/곳')
        if cost['count'] is not None:
            money['count'] = ('예산상 편성 가능 점포','곳')
    fiscal = []
    for key,(label,unit) in money.items():
        if cost[key] is not None:
            basis = SCOPES.get(cost.get('scope',fields.get('scope')),'설치 지원 범위 확인')
            if key in ('owner','owner_total'):
                basis = '인정 순설치비와 전체 공공지원금의 차'
            elif key.startswith('filter'):
                basis = '점주 운영비 · 설치 재원과 별개'
            elif key == 'announced':
                basis = '해당 공고 회차의 모집 물량'
            elif cost.get('grant_basis')=='notice_allocation_proxy' and (
                    key=='grant' or cost.get('scope')=='public' and key in ('count','spent','balance')):
                basis = '회차별 배정 공공지원금을 모집 물량에 균등 배분한 예비 편성'
            elif notice and cost['grant_basis']=='notice_cap':
                if key=='grant':
                    basis = '해당 공고의 지원 상한'
                elif fields.get('scope')=='public' and key in ('count','spent','balance'):
                    basis = '공고 최대 지원액 기준 예비 편성'
            metric(label,cost[key],unit,basis)
            fiscal.append(dict(항목=label,값=cost[key],단위=unit,적용범위=basis))
    if fiscal:
        order = (money['count'][0],money['grant'][0],'공고 모집 물량','점포당 구비 부담','점포당 연간 필터비',
                 '점포당 순설치 자부담','지원점포 연간 필터비','검토 재원 설치 지출','검토 재원 잔액','지원점포 순설치 자부담 합계')
        tables['설치 지원과 점주 부담'] = sorted(fiscal,key=lambda row:order.index(row['항목']))

    by_group = []
    for group, item in effects.items():
        metric(item['label']+' PM 감축 추정',item['kg'],'kg/년','포집·덕트·장치 질량 비교')
        for row in item['rows']:
            base, policy = row['base'], row['policy']
            by_group.append({'선정안':item['label'],'요일':row['input_snapshot']['label'],
                             '조리 발생(kg/년)':base['generated_kg'],'기존 미처리(kg/년)':base['untreated_pathway_kg'],
                             '장치 설치 후 미처리(kg/년)':policy['untreated_pathway_kg'],
                             '미처리 감소(kg/년)':row['untreated_pathway_change_kg']})
    if by_group:
        tables['조리시간별 질량 흐름'] = by_group
    change = effects['weekend']['kg']-effects['base']['kg'] if set(GROUPS) <= effects.keys() else None
    metric('주말 영업 대상 선정 시 감축량 차이',change,'kg/년','주말 영업 대상−일반 대상')

    if observed:
        study = observed['result']
        metric('국내 연구 덕트 농도 제거율 단순평균',study['mean_published_device_concentration_reduction_pct'],'%',
               f"공개 {study['selected_sites']}개 음식점 · {study['selected_pairs']}쌍")
        tables['공개 덕트 입·출구 관측'] = [
            {'현장':row['site_id'],'회차':row['campaign'],'입구(mg/m³)':row['inlet_mg_m3'],'출구(mg/m³)':row['outlet_mg_m3'],
             '연구 발표 제거율(%)':row['reported_device_concentration_reduction_pct']} for row in observed['rows']]
    measurement = []
    for key,label,unit,before,after in (
            ('duct','입력 덕트 농도 제거율','%', 'duct_in','duct_out'),
            ('street','입력 보행자 높이 농도 전후 차','µg/m³','street_base','street_after')):
        metric(label,work[key],unit,'사용자 입력 · 측정 경계 따로 표시')
        if work[key] is not None:
            measurement.append(dict(항목=label,기준=fields[before],비교=fields[after],변화=work[key],변화단위=unit))
    if measurement:
        tables['입력한 농도 비교'] = measurement

    duct_mass = work.get('duct_reference')
    duct_summary = ''
    if duct_mass:
        inputs.append(dict(label='적용한 원육·조리 방식',value=duct_mass['meat']+' · 숯불 직화 석쇠',unit='',
                           basis='사용자 조건과 국내 연구 조리 유형 대조',source=DUCT_SOURCE['url']))
        for row in duct_mass['rows']:
            species = DUCT_PARTICLES[row['id']]
            inputs.append(dict(label=species+' 덕트 계수',value=row['factor'],unit='g/kg 원육',
                               basis='국내 연구 · 타 점포 간접 참고',source=DUCT_SOURCE['url']))
            metric(species+' 집진 전 덕트 질량 추정',row['inlet'],'kg/년','국내 연구 계수 × 사용자 연간 조리량')
            metric(species+' 집진 후 덕트 감축 추정',row['change'],'kg/년','사용자 질량 제거율을 적용한 같은 덕트의 변화')
        tables[DUCT_TABLE] = [{'입자': DUCT_PARTICLES[row['id']],
                               '계수(g/kg 원육)': row['factor'],'집진 전(kg/년)': row['inlet'],
                               '기존 장치 후(kg/년)': row['before'],'새 장치 후(kg/년)': row['after'],
                               '덕트 감축(kg/년)': row['change']} for row in duct_mass['rows']]
        duct_summary = '집진 전 덕트 질량 추정 · ' + ' · '.join(
            f"{DUCT_PARTICLES[row['id']]} **{shown(row['inlet'])}kg/년**" for row in duct_mass['rows'])
        if effect := next((row for row in duct_mass['rows'] if row['change'] is not None),None):
            value = effect['change']
            outcome = (f'{shown(abs(value))}kg/년 '+('감축' if value > 0 else '증가')) if value else '변화 0kg/년'
            duct_summary += f"\n\n새 장치 적용 시 {DUCT_PARTICLES[effect['id']]} **{outcome}**."

    focus_name = focus(question,duct_study=bool(fields.get('duct_study')))
    capacity = f"지원 가능 **{shown(cost['count'])}곳** · 예산 잔액 **{shown(cost['balance'])}원**" if cost['count'] is not None else ''
    if notice:
        details = []
        if cost['count'] is not None:
            basis = '공고 최대 지원액으로 ' if cost['grant_basis']=='notice_cap' and fields.get('scope')=='public' else ''
            if cost['grant_basis']=='notice_allocation_proxy' and cost.get('scope')=='public':
                basis = '공고 예산을 점포에 균등 배분하면 '
            details.append(f"{basis}**{shown(cost['count'])}곳**을 편성할 수 있습니다. 예비 잔액은 **{shown(cost['balance'])}원**입니다.")
        if cost['grant'] is not None:
            label = '공고 최대 지원액' if cost['grant_basis']=='notice_cap' else '계산에 적용한 지원금'
            if cost['grant_basis']=='notice_allocation_proxy':
                label = '계획 지원액(균등 배분 가정)'
            details.append(f"- 점포당 {label} **{shown(cost['grant'])}원**")
        if cost['announced'] is not None:
            details.append(f"- {notice['window']} · 모집 물량 **{shown(cost['announced'])}곳**")
        if 'public_budget' in cost:
            details.append(f"- 이 회차에 배정된 공공지원금 **{shown(cost['public_budget'])}원**")
        capacity = '\n\n'.join(details)
    amounts = ' · '.join(f"{item['label']} **{shown(item['kg'])}kg/년**" for item in effects.values())
    if amounts:
        amounts = f"{POLLUTANTS[fields['pollutant']]} 감축 추정 · " + amounts
    if change is not None:
        amounts += f' · 선정안 간 감축량 차이 **{shown(change)}kg/년**'
    air = ''
    if work['duct'] is not None or work['street'] is not None:
        air = ' · '.join(f"{label} **{shown(work[key])}{unit}**" for key,label,unit in
                         (('duct','덕트 제거율','%'),('street','보행자 높이 전후 차','µg/m³')) if work[key] is not None)
    elif observed:
        study = observed['result']
        air = (f"국내 {study['selected_sites']}개 음식점의 {POLLUTANTS[observed['pollutant']]} 덕트 측정 "
               f"{study['selected_pairs']}쌍에서 발표 제거율 단순평균 **{shown(study['mean_published_device_concentration_reduction_pct'])}%**")
    priority = {'지원 예산':capacity,'조리시간과 감축':amounts,'농도 근거':air,DUCT_TAB:duct_summary}
    missing = {
        '지원 예산':'설치 지원과 점주 부담은 확인된 항목부터 표시합니다.',
        '조리시간과 감축':'두 대상의 조리시간과 집진 조건을 확인하면 감축량 차이를 계산합니다.',
        '농도 근거':'덕트와 보행자 높이의 관측 자료를 확인합니다.',
        DUCT_TAB:'같은 방식으로 구운 원육 조리량을 확인하면 덕트 질량을 추정할 수 있습니다.',
    }
    summary = priority[focus_name] or missing[focus_name]
    if not notice and focus_name=='지원 예산' and re.search(r'점주|필터|자부담|주민\s*노출',question.splitlines()[-1]):
        items = [f'{label} **{shown(cost[key])}{unit}**' for key,label,unit in
                 (('grant','점포당 지원금','원'),('filter_y','점주 필터비','원/년')) if cost[key] is not None]
        if fields.get('observations'):
            items.append('주민 노출은 별도 측정 필요')
        if items:
            summary = '\n\n'.join([part for part in (capacity,' · '.join(items)) if part])
    sources = [dict(title=row['title'],url=row['url']) for row in data['manifest']['sources']]
    if fields.get('rule')=='seoul2026':
        sources.append(dict(title='2026년 서울시 음식점 방지시설 설치 지원 공고 · 8번',url=SEOUL_SOURCE))
    limits = LIMITS
    if notice:
        sources.append(dict(title=notice['title'],url=notice['url']))
        sources.extend(notice[key] for key in ('grant_source','units_source') if key in notice)
        limits = ['해당 지역·연도·회차의 공개 공고 조건을 적용합니다. 공고상 최대 지원액으로 계산한 편성 예시는 실제 견적·교부액·현재 접수 및 잔여 물량과 구분합니다.', *LIMITS[1:]]
        if 'public_budget' in cost:
            limits.append('공고의 배정액은 국비·도비·시비 합계입니다. 견적이 없을 때는 배정액을 모집 물량에 균등 배분합니다. '
                          '견적이 들어오면 일반 지원 상한을 적용하여 다시 계산합니다. 심사 예외, 실제 점포별 교부액과 잔여 재원은 별도입니다.')
    if fields.get('duct_study') and not fields.get('duct_site_only'):
        sources.append(DUCT_SOURCE)
        limits = [*limits,'숯불·석쇠를 쓴 모형 식당 덕트에서 산정한 조리량당 계수입니다. 다른 점포에는 조건부로 전용합니다. '
                  '이미 후드와 덕트를 거친 질량이므로 포집률이나 덕트 전달률을 다시 곱하지 않습니다. '
                  'PM2.5는 PM10에 포함되며, 두 결과는 합산하지 않습니다. 실내 미포집 배출·보행자 농도·건강편익은 별도입니다.']
    doc = dict(version='cooking-program-v1', method=METHOD, trace=work, focus=focus_name, selection_change=change,
               source_snapshot={'sources':sources}, data_versions=data['versions'])
    result = dict(kind=KIND,title=TITLE,summary=summary,metrics=metrics,inputs=inputs,tables=tables,rows=[],
                  limitations=limits,document=doc,adapter_request=dict(fields=deepcopy(fields),question=question,pending=pending))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question'],request['pending']) != result:
        raise ValueError('조리매연 지원의 입력과 저장한 계산 기록이 일치하지 않습니다.')
