"""Grant affordability, applications and eligible execution counts remain distinct."""
from copy import deepcopy
from clicomap.planning.documents import fingerprint

from .boiler_program_notices import SUPPORT_OUTCOMES, notice_for
from .support_capacity_reference import minimal_material,VERSION as CASE_VERSION

VERSION='support_capacity_v1'
KEYS={'question','region','region_name','budget_krw','boiler_fund_krw',
      'eligible_quantity_cap','applicant_quantity','requested_quantity',
      'reference_scenario_confirmed','unit_support_krw','unit_support_basis'}


def _integer(value,label,upper,*,optional=True):
    if optional and value is None:return
    if type(value) is not int or not 0<=value<=upper:raise ValueError(label+'은0 이상의 허용 범위 내 정수여야 합니다.')


def assess(material,request):
    if not isinstance(request,dict) or set(request)-{'include_support_outcome'} not in (KEYS,KEYS|{'program_year'}):raise ValueError('지원 물량의 입력 항목을 확인하세요.')
    material=minimal_material(material)
    r=deepcopy(request)
    for key in ('question','region','region_name'):
        if not isinstance(r[key],str) or not r[key].strip() or len(r[key])>4000:raise ValueError('질문과 대상 지역을 확인하세요.')
    for key in ('budget_krw','boiler_fund_krw'):_integer(r[key],key,1_000_000_000_000)
    for key in ('eligible_quantity_cap','applicant_quantity','requested_quantity'):_integer(r[key],key,1_000_000)
    _integer(r['unit_support_krw'],'대당 공공지원금',1_000_000_000)
    if r['reference_scenario_confirmed'] is not True:raise ValueError('현재 신청 가능성 확인과 신규 사업 설계 계산의 구분에 동의가 필요합니다.')
    if r['unit_support_basis'] not in ('reference_2025_design','user_unit_design','local_public_notice'):raise ValueError('지원 단가의 근거를 확인하세요.')
    notice=None
    support=material['catalog']['boiler']['support']
    reference=support['grant_krw']
    if type(reference) is not int or reference<=0:raise ValueError('검수한 공개 지원단가가 필요합니다.')
    if r['unit_support_basis']=='local_public_notice':
        year=r.get('program_year')
        if type(year) is not int or r['unit_support_krw'] is not None or (notice:=notice_for(r['region'],year)) is None:
            raise ValueError('지역·연도에 맞는 공식 공고 단가를 확인하세요.')
        rate=notice['rate_krw']
    elif 'program_year' in r:
        raise ValueError('공고 연도는 해당 지역의 공개 공고를 적용할 때 사용합니다.')
    elif r['unit_support_basis']=='reference_2025_design':
        if r['unit_support_krw'] is not None:raise ValueError('공개 참고 단가와 별도 입력 단가를 함께 적용하지 않습니다.')
        rate=reference
    else:
        rate=r['unit_support_krw']
        if rate is None or rate<=0:raise ValueError('신규 사업 설계에 적용할 양의 대당 공공지원금이 필요합니다.')
    announced = notice.get('announced_units') if notice else None
    limits=[dict(id=k,ceiling_krw=r[k]) for k in ('budget_krw','boiler_fund_krw') if r[k] is not None]
    if notice and 'budget_krw' in notice:
        limits.append(dict(id='notice_budget_krw',ceiling_krw=notice['budget_krw']))
    elif announced is not None and not limits:
        limits=[dict(id='notice_implied_ceiling',ceiling_krw=announced*rate)]
    if not limits:raise ValueError('합계 또는 보일러 전용 재원 한도가 필요합니다.')
    binding=min(row['ceiling_krw'] for row in limits)
    affordable=binding//rate
    conditional=min(affordable,r['eligible_quantity_cap']) if r['eligible_quantity_cap'] is not None else affordable
    if announced is not None:
        conditional=min(conditional,announced)
    for row in limits:
        row.update(used_support_at_upper_krw=conditional*rate,remainder_krw=row['ceiling_krw']-conditional*rate)
    planned=r['requested_quantity']
    planned_need=None if planned is None else planned*rate
    planned_gaps=[] if planned is None else [dict(id=row['id'],gap_krw=max(0,planned_need-row['ceiling_krw'])) for row in limits]
    quantity_gap=None if planned is None or r['eligible_quantity_cap'] is None else max(0,planned-r['eligible_quantity_cap'])
    conditions=['사용자가 선언한 재원 한도와 지원단가에 따른 예산상 상한이며 실제 신청 가능 공고·잔여 재원을 확인한 값이 아닙니다.',
        '1가구에 보일러1대를 지원하는 설계로 계산합니다. 실제 공고의 가구당 대수·중복 지원·설치비 대비 지급 상한은 별도 확인 전입니다.',
        '지원금은 전체 설치비·가구 자부담·전체 운영비와 다릅니다. 실제 설치비와 연계한 지급 상한·중복 지원 규칙은 확인 전입니다.',
        '신청 가구 수와 지원 적격·실제 시공 가능 물량은 구분합니다. 신청 수만으로 계산 상한을 줄이거나 실제 수혜 가구를 확정하지 않습니다.',
        '감축량을 묻지 않은 물량 질문에 임의의 평가기간·감축 목표·가스 사용량을 추가하지 않았습니다. 대기 농도·건강·사회적 편익은 이 산정의 결과가 아닙니다.']
    if notice:
        notice_scope = ('공고의 보급물량' if notice.get('scope') else '공고의 전체 보급물량') if announced is not None else '공표 예산'
        applied = f'{notice_scope}과 단가' if announced is not None or 'budget_krw' in notice else '공고 단가와 입력한 예산'
        conditions[0]=(f"{r['program_year']}년 {notice['region_name']} {applied}를 적용했습니다. "
                       '공고 물량과 달리 현재 잔여 재원·접수 상태·개별 적격 심사·수혜 실적은 별도 확인이 필요합니다.')
        if notice.get('scope'):
            conditions.insert(1, notice['scope'])
        if limits[0]['id']=='notice_implied_ceiling':
            conditions.insert(1,'참고 재원은 공고 물량 × 대당 지원금입니다. 별도 공개 예산이나 실제 지급액이 아닙니다.')
        if notice.get('rate_is_cap'):
            conditions.insert(1,'모든 가구에 공고상 대당 최대액을 편성한 경우입니다. 개별 지급액에 따라 같은 예산의 실제 지원 가능 물량은 달라질 수 있습니다.')
        if notice.get('funding'):
            conditions.insert(2,notice['funding'])
    elif r['unit_support_basis']=='reference_2025_design':conditions.insert(0,'2025년 강남구의 대당60만원 지원표를 신규 지자체 사업 설계의 참고값으로 사용합니다. 현행 전국 공통 수급 권리나2026년 동일 사업 공고로 안내하지 않습니다.')
    else:conditions.insert(0,'사용자가 정한 대당 지원금으로 신규 사업을 설계한 시나리오입니다. 공개 사업 단가나 현재 지급 규칙으로 검증하지 않았습니다.')
    doc=dict(model=VERSION,source_case_version=CASE_VERSION,request=r,source_snapshot=deepcopy(material),
        rate=dict(value_krw=rate,basis=r['unit_support_basis'],source_id=(notice['id'] if notice else
            support['source_id'] if r['unit_support_basis']=='reference_2025_design' else 'user_declared_design')),
        budget_only_quantity_upper=affordable,conditional_quantity_upper=conditional,
        public_support_at_upper_krw=conditional*rate,fund_ledger=limits,
        applications=dict(declared=r['applicant_quantity'],used_as_eligible_cap=False),
        eligible_cap=dict(declared=r['eligible_quantity_cap'],basis='user_declared_unverified' if r['eligible_quantity_cap'] is not None else 'not_provided'),
        requested_plan=dict(quantity=planned,required_support_krw=planned_need,fund_gaps=planned_gaps,eligible_quantity_gap=quantity_gap,
            fiscal_status='not_requested' if planned is None else 'fail' if any(row['gap_krw'] for row in planned_gaps) else 'pass',
            quantity_status='not_requested' if planned is None else 'unknown' if quantity_gap is None else 'fail' if quantity_gap else 'pass'),
        actual_supported_households=None,current_program_verified=False,current_remaining_funds_verified=False,
        actual_eligibility_verified=False,emission_effect_assessed=False,conditions=conditions)
    if notice:
        doc['local_program_notice']=notice
    if 'include_support_outcome' in r:
        key = (r['region'], r.get('program_year'))
        if notice is None or r['include_support_outcome'] is not True or key not in SUPPORT_OUTCOMES:
            raise ValueError('지원 실적의 지역과 연도를 확인해 주세요.')
        doc['reported_support_outcome'] = deepcopy(SUPPORT_OUTCOMES[key])
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if seal!=fingerprint(unsigned) or doc.get('model')!=VERSION or assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('지원 물량의 입력·단가·재원·재계산 결과가 다릅니다.')
    return doc
