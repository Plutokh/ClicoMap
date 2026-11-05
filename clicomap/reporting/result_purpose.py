"""Choose presentation priorities without recalculating or ranking a result."""
import re

PURPOSES=('budget','effects','target','comparison','evidence')
PANELS=('allocation','effects','physics','history','evidence')
_ORDER={
    'budget':('allocation','effects','evidence','physics','history'),
    'effects':('effects','physics','evidence','allocation','history'),
    'target':('allocation','effects','physics','evidence','history'),
    'comparison':('allocation','effects','physics','evidence','history'),
    'evidence':('evidence','history','physics','effects','allocation'),
}
_WORDS={
    'budget':('예산 안의 실행 대안','예산 배분과 실행 대수','예산 제약에 맞춘 검토',
        '입력 예산·물량·기간과 확인한 가정 안에서 실행 구성과 지원예약액을 먼저 확인합니다.'),
    'effects':('실행량에 따른 효과','배출 변화와 계산 조건','물질별 조건부 효과',
        '산정 가능한 물질의 감축·증가·경우 범위를 먼저 확인합니다. 현장 효과의 정확도·통계적 신뢰구간을 뜻하지 않습니다.'),
    'target':('목표 달성에 필요한 지원금','감축 목표와 제약 충족 여부','입력 목표의 충족 조건',
        '물질별 최소 목표와 예산·물량 제약을 먼저 확인합니다. 미평가 효과는 목표를 충족한 것으로 처리하지 않습니다.'),
    'comparison':('정책 대안별 차이','단일·복합 대안의 효과와 비용','대안 간 차이와 절충',
        '같은 조건의 대안을 나란히 확인합니다. 물질별 톤수를 합쳐 임의의 종합 순위를 만들지 않습니다.'),
    'evidence':('자료와 가정의 근거','효과 근거와 과거 관측 맥락','계산에 사용한 자료·가정',
        '공개자료·대용값·가정과 미확보 항목을 먼저 확인합니다. 과거 관측 차이는 이번 정책의 인과효과 검증과 구분합니다.'),
}


def _mapping(value):return value if isinstance(value,dict) else {}


def _evidence_question(text):
    return bool(re.search(
        r'(?:근거|출처|신뢰도|불확실성|가정|검증).{0,25}(?:알려|확인|설명|보여|검토|분석|보고|볼|봐)|'
        r'(?:과거|이전).{0,20}(?:관측|시계열|자료).{0,25}(?:비교|보여|검증)|'
        r'(?:관측|시계열).{0,15}(?:비교|보여|검증)|얼마나.{0,5}(?:정확|확실|믿을)',text))


def resolve(result):
    """Return only layout/wording; a display purpose never changes the scenario."""
    result=_mapping(result);doc=_mapping(result.get('document'));r=_mapping(doc.get('request'))
    adapter=_mapping(result.get('adapter_request'));fields=_mapping(adapter.get('fields'))
    kind=result.get('kind');native_kind=doc.get('kind')
    fixed=native_kind=='fixed_policy_effects' or doc.get('model')=='fixed_execution_effects_v1'
    optimized=kind=='portfolio' or native_kind=='municipal_policy_portfolio'
    compared=kind=='comparison' or native_kind in ('policy_demo_comparison','integrated_policy_comparison')
    mode='fixed' if fixed else 'optimized' if optimized else 'candidate_comparison' if compared else 'other'
    tradeoffs=r.get('goal')=='tradeoffs' or fields.get('portfolio_goal')=='tradeoffs'
    explicit=fields.get('view_purpose')
    question=adapter.get('question') or r.get('question') or ''
    if not isinstance(question,str):question=''
    if explicit in PURPOSES:purpose=explicit
    elif fixed:purpose='effects'
    elif r.get('mode')=='min_cost' or r.get('objective')=='min_cost' or fields.get('objective')=='min_cost':purpose='target'
    elif _evidence_question(question):purpose='evidence'
    elif tradeoffs:purpose='comparison'
    elif any(r.get(key) is not None or fields.get(key) is not None for key in ('budget_krw','budget_million')):purpose='budget'
    else:purpose='effects'
    focus=None
    if fixed:
        value=doc.get('requested_plan_id');focus=value if isinstance(value,str) and value else None
    elif not tradeoffs:
        best=doc.get('best_ids')
        if isinstance(best,(list,tuple)) and best and isinstance(best[0],str):focus=best[0]
    label,title,lead_label,lead_note=_WORDS[purpose]
    if fixed:
        lead_note='사용자가 지정한 실행 대수를 그대로 계산한 결과입니다. 표시 목적을 바꾸어도 대수·비용·물질 효과를 바꾸거나 최적안으로 추천하지 않습니다. '+lead_note
    if mode=='candidate_comparison':
        if purpose=='target':
            label='목표를 충족하는 비용 조건'
            lead_note='기록에 명시된 총지출 예산·물질 목표와 순현재비용을 구분해 확인합니다. 순현재비용은 사회적 순편익·B/C가 아닙니다.'
        elif purpose=='budget':
            lead_note='입력 총지출 한도와 물질별 목표에 따라 기록된 후보를 확인합니다. 총지출·순현재비용과 지자체 자체재원 부담은 서로 다릅니다.'
        elif purpose=='effects':
            label='정책 조건에 따른 효과';title='명시한 정책 조건의 배출 변화'
    if mode=='other' and purpose=='effects':
        title='질문에 연결된 계산과 근거'
        lead_note='이 분야에서 제공할 수 있는 계산값과 자료 범위를 먼저 확인합니다. 미연결된 물질·농도·건강·편익으로 자동 확장하지 않습니다.'
    return dict(purpose=purpose,label=label,title=title,lead_label=lead_label,lead_note=lead_note,
        panels=list(_ORDER[purpose]),focus_id=focus,calculation_mode=mode)
