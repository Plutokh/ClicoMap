"""Prepare a financial support-count request without inventing physical effects."""
from copy import deepcopy
import math,re
from clicomap.assistant.funding_intake import clarification as fund_clarification
from clicomap.assistant.portfolio import _check_requested_scope
from .capacity_intake import guard,REFERENCE,DESIGN_UNIT,FINANCIAL_ONLY
from clicomap.planning.support_capacity import assess


def request(fields,resources,question):
    from .conversation_models import NeedInput
    f=deepcopy(fields)
    fiscal=fund_clarification(f)
    if fiscal:raise NeedInput(**fiscal)
    _check_requested_scope(f)
    from .portfolio import COST_INPUTS
    if (COST_INPUTS-{'unit_support_krw'})&f.keys():
        raise NeedInput('입력한 설치비·운영비·요금·할인 조건은 이 정액 공공지원 물량 산정과 다릅니다. 비용 범위를 확인하거나 합산 공공지원금 범위로 별도 검토해 주세요.',['합산 공공지원금 예산으로 검토'],reason='전체 사업비를 지원금 단가로 바꾸어 계산하지 않습니다.')
    if (f.get('decision_context') in ('health','equity','social_cost','observations','criteria_recheck') or any(k.endswith('_minimum_tonnes') or k=='minimum_tonnes' for k in f)) and f.get('quantity_scope')!='financial_only_confirmed':
        raise NeedInput('원래 감축·건강·경제성 또는 관측 평가 기준은 유지했습니다. 이번에는 그 기준의 달성 여부와 별도로 재정상 지원 물량 상한만 볼까요?',[FINANCIAL_ONLY],reason='물량 상한이 원래 정책 목표까지 달성한다는 뜻은 아닙니다.')
    if not f.get('region'):raise NeedInput('어느 시도·시군구의 지원사업인가요?',['서울 강남구','부산 해운대구','울산 남구'],field='region')
    if f.get('execution_focus')!='boiler':raise NeedInput('현재 지원 물량 자동 계산은 가정용 LNG 보일러 지원금에 연결되어 있습니다. 차량 장치와 보일러의 지원단가는 다르므로 둘의 물량을 같은 단가로 계산하지 않습니다. 보일러 지원 물량만 검토할지, 원래 정책의 단가와 분담 자료를 확인할지 알려주세요.',reason='여러 정책이나 다른 정책의 물량을 보일러 가구 수로 자동 대체하지 않습니다.')
    if not re.search(r'보일러',question):raise NeedInput('지원 물량을 계산할 사업의 종류와 대당 공공지원 단가를 확인해 주세요. 가정용 LNG 보일러와 다른 기술을 같은 단가로 계산하지 않습니다.')
    from .extraction_grounding import NUM,number_value
    units=re.findall(r'(?:가구|집|세대)\s*당\s*(?:보일러\s*)?('+NUM+r'|한|두|세|네)\s*대|(?:한|1)\s*(?:가구|집|세대).{0,12}보일러\s*('+NUM+r'|한|두|세|네)\s*대',question)
    unit_values=[{'한':1,'두':2,'세':3,'네':4}.get(word) if word in ('한','두','세','네') else number_value(word) for pair in units for word in pair if word]
    if any(value!=1 for value in unit_values):
        raise NeedInput('현재 물량 산정은1가구에 보일러1대를 지원하는 설계입니다. 가구당 여러 대를 지원하려면 가구별 설치 대수와 대당·가구당 지원 규칙을 나누어 확인해야 합니다.',reason='보일러 대수와 지원 가구 수를 같은 수로 자동 환산하지 않습니다.')
    reason=guard(f,question)
    if reason and not ('현재 신청' in reason and f.get('quantity_basis')=='design_confirmed'):
        choices=[DESIGN_UNIT if f.get('unit_support_krw') is not None else REFERENCE] if '현재 신청' in reason else ['합산 공공지원금 예산으로 검토'] if reason.startswith('전체 설치') else []
        raise NeedInput(reason,choices)
    if re.search(r'(?:\d+\s*(?:일|개월|달)|올해|연말).{0,18}(?:안에|까지).{0,18}(?:설치|시공|교체)\s*(?:완료|마무리)',question):
        raise NeedInput('설치 완료 기한의 실행 가능성에는 신청·적격 수와 시공 속도·준비기간이 필요합니다. 재정상 지원 상한과 실제 기한 내 완료 물량을 나누어 확인해야 합니다.')
    if any(k in f for k in ('national_fund_krw','city_fund_krw','district_fund_krw','local_fund_krw','province_fund_krw','county_fund_krw')):
        raise NeedInput('주체별 재원 한도를 적용하려면 대당 국비·지방비 등의 분담액이 필요합니다. 공공지원금 합계 단가만으로 자체 재원 충족을 판정하지 않습니다.')
    budget=None
    if f.get('budget_million') is not None:
        raw=f['budget_million']*1_000_000
        if not math.isfinite(raw) or not math.isclose(raw,round(raw),rel_tol=0,abs_tol=1e-4):raise NeedInput('예산을 정수 원 단위로 알려주세요.',field='budget_million')
        budget=int(round(raw))
    if budget is None and f.get('boiler_fund_krw') is None:raise NeedInput('보일러 공공지원에 쓸 수 있는 합계 또는 전용 예산은 얼마인가요?',['공공지원 예산5천만원'],field='budget_million')
    material=resources.get('portfolio')
    if material is None:raise NeedInput('공개 지원단가 자료를 읽지 못했습니다. 자료를 확인한 뒤 다시 계산해 주세요.')
    rate=f.get('unit_support_krw')
    if rate is not None and (type(rate) not in (int,float) or not math.isfinite(rate) or not float(rate).is_integer() or rate<=0):raise NeedInput('대당 지원금은 양의 정수 원 단위로 알려주세요.',field='unit_support_krw')
    if f.get('quantity_basis')!='design_confirmed':
        desc='2025년 강남구 공개표의 대당60만원' if rate is None else '말씀하신 대당'+format(rate,',g')+'원'
        raise NeedInput(desc+'을 신규 사업 설계에 써서1가구에 보일러1대씩 지원하는 예산상 상한을 계산할까요? 현재 신청 가능한 공고·실제 잔여 재원·지원 적격 가구 수와 전체 설치비를 확인한 결과는 아닙니다.',[REFERENCE if rate is None else DESIGN_UNIT],reason='지원 물량 질문에는 감축 목표·기간·가스 사용량을 추가하지 않습니다.')
    integer=lambda key:None if f.get(key) is None else int(f[key]) if type(f[key]) in (int,float) and math.isfinite(f[key]) and float(f[key]).is_integer() else f[key]
    names={r['code']:r['name'] for r in resources['regions']}
    return dict(question=question,region=f['region'],region_name=names[f['region']],budget_krw=budget,
        boiler_fund_krw=integer('boiler_fund_krw'),eligible_quantity_cap=integer('boiler_capacity'),
        applicant_quantity=integer('boiler_applicants'),requested_quantity=integer('boiler_quantity'),
        reference_scenario_confirmed=True,unit_support_krw=None if rate is None else int(rate),
        unit_support_basis='reference_2025_design' if rate is None else 'user_unit_design')


def evaluate(fields,resources,question,today):
    from .conversation_models import _envelope,_input,_metric
    from clicomap.reporting.support_capacity import summary,allocation_rows,application_rows
    r=request(fields,resources,question);doc=assess(resources['portfolio'],r)
    inputs=[_input('대상 지역',r['region_name']),_input('공공지원 합계 예산',r['budget_krw'],'원','사용자 입력 · 미설정 시 합계를 만들지 않음'),
        _input('보일러 전용 재원',r['boiler_fund_krw'],'원','사용자가 선언한 목적별 한도'),
        _input('적용 대당 지원금',doc['rate']['value_krw'],'원/대','2025공개표를 신규 설계에 전용' if r['unit_support_basis']=='reference_2025_design' else '사용자 신규 설계 가정 · 공개 단가 아님'),
        _input('지원 적격 상한',r['eligible_quantity_cap'],'가구','사용자 선언 · 미입력 시 실제 지원 가구 수를 확인하지 않음'),
        _input('신청 가구',r['applicant_quantity'],'가구','사용자 신고 · 지원 적격 상한에 자동 대입하지 않음'),
        _input('당초 지원 계획',r['requested_quantity'],'가구','계획 물량을 예산상 상한으로 덮어쓰지 않음')]
    conditions=list(doc['conditions'])
    if fields.get('quantity_scope')=='financial_only_confirmed':
        conditions.append('사용자가 원래 감축·건강·경제성·관측 평가 기준과 별도로 재정상 지원 물량만 검토했습니다. 그 기준의 충족 여부를 판정한 결과가 아닙니다.')
        inputs.append(_input('원래 평가 기준과의 관계','이번에는 재정상 물량만 산정','','사용자가 명시한 별도 검토 · 기존 목표는 충족 판정하지 않음'))
    metrics=[_metric('예산상 지원 물량 상한',doc['conditional_quantity_upper'],'가구','실제 수혜 확정 전'),
        _metric('상한 물량의 지원금',doc['public_support_at_upper_krw'],'원','전체 설치비 아님'),_metric('대당 지원단가',doc['rate']['value_krw'],'원/대')]
    return _envelope('capacity','예산으로 지원할 수 있는 물량',summary(doc),metrics,allocation_rows(doc),inputs,doc,conditions,
        adapter_request=dict(fields=deepcopy(fields),question=question,today=today),tables={'신청·적격·당초 계획':application_rows(doc)})
