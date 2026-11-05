"""Literal policy exclusions and reference boundaries, independent of AI claims."""
import re

POLICIES={
    'vehicle_restriction':r'차량\s*(?:(?:운행|통행)\s*)?(?:규제|제한)|통행\s*규제|운행\s*제한|(?:자동차\s*)?(?<!\d)(?:2|이)\s*부제',
    'industrial_operation':r'사업장\s*가동\s*조정|공장\s*가동\s*조정|산업\s*가동\s*조정',
    'ev_transition':r'전기차\s*전환|전기버스\s*(?:교체|전환|도입)',
    'industrial_control':r'산업\s*저감시설|산업\s*저감\s*시설',
}
LABELS={'vehicle_restriction':'차량 운행제한','industrial_operation':'사업장 가동조정',
        'ev_transition':'전기차 전환','industrial_control':'산업 저감시설'}


def policy_actions(text):
    excluded=set();included=set()
    for key,pattern in POLICIES.items():
        action=None
        for m in re.finditer(pattern,text,re.I):
            tail=text[m.end():m.end()+50]
            prefix=r'\s*(?:은|는|을|를|도)?\s*(?:(?:후보|비교|대안|대상)(?:에서|에)?\s*)?'
            if re.match(prefix+r'(?:다시\s*)?(?:포함|허용|제외하지\s*말|빼지\s*말|제외\s*(?:해제|취소))',tail):action='include'
            elif re.match(prefix+r'(?:빼(?:고|줘|주세요|자)|제외|말고|아니라|아닌|하지\s*말|시행하지\s*말|실행하지\s*말)',tail):action='exclude'
        if action=='exclude':excluded.add(key)
        elif action=='include':included.add(key)
    from .vehicle_policy_intake import forbids_reduction
    if 'vehicle_restriction' not in included and forbids_reduction(text):excluded.add('vehicle_restriction')
    return excluded,included


def unpack(value):return set(filter(None,(value or '').split('|')))


def _negated_reference(text,end):
    tail=text[end:end+80]
    # Source names may be followed by a year and “공개 기록” before the negation.
    return bool(re.match(r'\s*(?:의\s*)?(?:20\d{2}\s*년\s*)?(?:(?:공개|발표|보고|연간|전체|육상전력|전력|전기|요금|사용량|기록|자료|사례|사업|분석|계산)\s*){0,8}(?:은|는|을|를|이|가)?\s*(?:말고|아니라|아닌|제외|빼고)',tail))


def nara_reference_allowed(question):
    # Parameter-only followups retain the last named site. An explicit new site
    # replaces the earlier one instead of reviving a rejected source name.
    ports=r'부산항|인천항|울산항|평택항|광양항|목포항|여수항|군산항|진해항|마산항|포항항|제주항|동해항|당진항|부산\s*신항|우리\s*(?:항만|항구|부두)|(?:여러|다른|전체)\s*항만|(?:항만|항구|부두)\s*전체'
    parts=re.split(r'\n(?:추가 조건|조건 재확인 입력):\s*',question)
    scope=None
    for part in parts:
        mentions=list(re.finditer('나라호',part));other=any(not _negated_reference(part,m.end()) for m in re.finditer(ports,part))
        if other:scope='other';continue
        if not mentions:continue
        if _negated_reference(part,mentions[-1].end()):scope='other';continue
        if scope=='other' and re.search(r'참고|예시|대용',part):continue
        scope='nara'
    return scope=='nara'
