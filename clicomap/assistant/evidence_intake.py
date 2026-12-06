"""Explicit evidence preferences, separate from admitting a scenario is observed."""
import re

CONFIRM='공개 근거·대용값으로 예비 비교'


def extract(text):
    if text==CONFIRM:return dict(evidence_preference='scenario_allowed',portfolio_basis='references_confirmed')
    observed=bool(re.search(r'(?:실측(?:\s*자료|\s*값)?|실제\s*자료|(?:우리\s*(?:구|시)|관내)\s*관측값)(?:으?로)?\s*만|가정(?:과|·)?\s*대용값\s*없이|대용값(?:과|·)?\s*가정(?:을|은)?\s*사용하지\s*(?:말|않)|대용값(?:과|·)?\s*가정(?:을|은)?\s*사용하면\s*안',text))
    refused=bool(re.search(r'(?:가정|대용값|추정값|대용치|시도\s*평균).{0,16}(?:쓰지\s*(?:마|말)|넣지\s*(?:마|말)|사용하지\s*(?:마|말|않)|(?:쓰면|사용하면)\s*안|사용\s*금지|사용하고\s*싶지|동의(?:를)?\s*취소|동의한\s*(?:건|것이)\s*아니)',text))
    if observed or refused:return dict(evidence_preference='observed_only')
    # An entire affirmative clause is required. Questions, double negation and
    # a word such as "사용" within a longer refusal do not establish consent.
    compact=re.sub(r'\s+','',text).strip(' .!。')
    allowed=(r'대용값(?:과|·)?가정(?:을|은|으로)?(?:사용해줘|사용하겠습니다|사용할게|확인하고예비비교해줘|확인하고비교해줘)',
             r'공개근거(?:와|·)대용값(?:과|·)?가정(?:으로|을)?(?:예비비교해줘|검토해줘)')
    if any(re.fullmatch(p,compact) for p in allowed):
        return dict(evidence_preference='scenario_allowed',portfolio_basis='references_confirmed')
    return {}


def clarification(fields):
    if fields.get('evidence_preference')!='observed_only':return None
    return dict(prompt='실측만 사용한다는 조건을 유지했습니다. 현재 정책효과 계산에는 공개 시험계수·연구값과 지역 평균 또는 현장 미확보 가정이 포함되어, 실측 정책효과로 제공할 수 없습니다. 관내 전후 측정·활동량 자료를 연결하거나, 공개자료와 대용 가정을 구분한 예비 비교를 명시적으로 선택해 주세요.',
        choices=[CONFIRM],reason='관측된 입력 자료와 계산한 정책효과를 구분하며, 대용값 사용 거부를 예산 변경이나 일반 확인으로 지우지 않습니다.')
