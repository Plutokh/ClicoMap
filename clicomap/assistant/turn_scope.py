"""Keep unrelated chat out of the policy input and out of pending confirmations."""

import re

from .extraction_grounding import positive_species
from .policy_navigation import TOPICS
from .region_intake import resolve_reply


_OFF_TOPIC = re.compile(
    r'(?<![가-힣])(?:주식(?!회사)|주가|증시|(?:비트)?코인(?!덱스)|맛집|레시피|회식)'
    r'|(?:아침|점심|저녁|야식|식사|끼니)(?:\s*으로|\s*에)?\s*(?:메뉴|식단|추천|뭐\s*(?:먹|시켜))'
    r'|(?:메뉴|식단)\s*(?:추천|골라)'
    r'|(?:고양이|강아지|반려동물).{0,28}(?:사진|영상|품종|간식|키우|얘기|이야기)'
    r'|(?:사진|영상|품종|간식).{0,12}(?:고양이|강아지|반려동물)'
    r'|날씨.{0,36}(?:어때|어떨|알려|궁금|좋아|나빠|되나요|예보|[?？])'
    r'|(?:오늘|내일|모레|주말).{0,28}날씨\s*(?:좀)?[?.!？]?$|강수\s*확률'
    r'|(?:비|눈)(?:가|이)?\s*(?:오(?:나요|겠|는지|나[?？])|올(?:까|지|까요|까요?))'
    r'|(?:비|눈)\s*와(?:요|[?？])|우산.{0,24}(?:챙|필요|가져|쓸|들고)',
    re.I,
)
_POLICY = re.compile(r'대기질|대기\s*오염|미세\s*먼지|배출(?:량|원|가스|을|을\s*줄)|공공지원금|감축|저감|CAPSS', re.I)
_POLICY_ACTION = re.compile(
    r'정책|시행|가동\s*조정|운행\s*제한|통행\s*규제|효과|교체|비교|지원|설치|도입|운영비|대수|\d\s*(?:대|km)'
)
_RETURN = re.compile(
    r'(?:아까|앞서|이전|기존|같은|원래|이어서)\s*(?:의\s*)?(?:조건|분석|계산|평가|정책|예산|기간|비교)'
    r'|(?:예산|기간|시작일|가동일|대수)만\s*[^?\n]{1,24}(?:바꿔|변경|수정|늘려|줄여)'
)
_DISMISSAL = re.compile(
    r'됐고|됐으니|접어\s*두고|제쳐\s*두고|미뤄\s*두고|그만(?:하고)?|관두고|말고|빼고|대신|나중에'
)
_SEPARATOR = re.compile(r'[,;!?。！？\n]+\s*|\.\s+|\s+(?:그리고|그런데|별개로)\s+')
_EXAMPLE = re.compile(r'예시|예문|설명\s*용|참고\s*(?:용|로만)|샘플')
_COPULA = r'(?:입니다|예요|에요|이에요|이야|야|이구요|이고요?|이며|이었어요|였어요|이었어|였어|였고|였다)'
_EXAMPLE_ROLE = (
    r'(?:은|는|이|가)\s*(?:(?:그냥|단순히|오직)\s*)?'
    r'(?:(?P<both>둘\s*다)|(?P<all>모두|전부))?\s*'
    r'(?:(?:설명\s*용\s*|참고\s*용\s*)?(?:예시|예문|샘플)(?:\s*일\s*뿐)?'
    r'|설명\s*용|(?:예시|참고)\s*로만\s*(?:적은|쓴|언급한|들었던?|든|말한)\s*(?:값|수치|숫자)?)')
_NON_INPUT_ROLE = re.compile(_EXAMPLE_ROLE+rf'(?:\s*{_COPULA})?\s*$')
_NO_INPUT = r'(?:입력하|반영하|적용하|사용하|쓰|넣)지\s*(?:말고|말아\s*(?:줘요?|주세요)|마(?:세요|요)?)'
_REFUSED_INPUT = re.compile(_NO_INPUT+r'\s*$')
_INPUT_BOUNDARY = re.compile(
    rf'(?P<refusal>{_NO_INPUT})(?=\s|[,，;])(?:\s*[,，;])?'
    r'|(?P<comma>,(?!\d)|(?<!\d),|，)|[;!?。！？\n]+|\.(?=\s|[가-힣]|$)|\s+(?:그리고|그런데|다만)(?=\s)'
    r'|\s+(?=실제로는\s|이번\s*계산에는?\s)')
_COMMITTED_CLAUSE = re.compile(
    r'(?:해\s*(?:줘|주세요)|바꿔\s*(?:줘|주세요)?|(?:변경|적용|계산|비교|검토)하고|바꾸고|늘리고|줄이고)\s*$')
_QUOTES = re.compile(r'“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|"[^"]*"|\([^()]*\)')
_QUOTED_INTRO = re.compile(r'(?<!\w)(?:(?:설명|참고)\s*용\s*)?(?:예시|예문|샘플)(?:은|는|이|가)\s*$')
_QUOTE_END = r'(?=[ \t]*(?:[.!?。！？;，,\n]|$|실제로는\b|그리고\b|이번\s*계산에는?\b))'
_QUOTED_ROLE = re.compile(rf'\s*{_EXAMPLE_ROLE}(?:\s*{_COPULA})?{_QUOTE_END}')
_END_OF_QUOTED_EXAMPLE = re.compile(rf'(?:\s*{_COPULA})?{_QUOTE_END}')
_EXAMPLE_END_PUNCTUATION = re.compile(r'[ \t]*[.!?。！？;,，]+')
_SECTION = re.compile(
    r'(?<!\w)(?:#{1,4}[ \t]+|\[|\*\*)?'
    r'(?:(?P<example>(?:(?:설명|참고)\s*용\s*)?예시(?:\s*(?:값|조건|입력))?|설명\s*용|참고\s*용|예문|샘플)'
    r'|(?P<active>실제(?:\s*(?:적용\s*값|값|입력|조건|계산))?|적용\s*(?:값|조건|입력)|이번\s*계산))'
    r'(?:\]|\*\*)?[ \t]*(?:[:：][ \t]*|(?<=\])|(?<=\*\*)|(?=\n|$))'
    r'|(?P<transition>(?<!\w)(?:실제로는|이번\s*계산에는?)[ \t]+)')
_EXAMPLE_REQUEST = re.compile(
    r'(?:얼마나?\s*(?:줄|늘|들|나오|돼|되|달라|차이)|어떻게\s*(?:돼|되|달라)|'
    r'(?:계산|비교|검토)\s*해\s*(?:줘요?|주세요)|'
    r'(?:위|이|그)\s*예시(?:를|로)?\s*그대로\s*(?:계산|적용|비교))')


def _remove_spans(text, spans):
    if not spans:
        return text
    parts = []
    start = 0
    for first,last in sorted(spans):
        if first>start:
            parts.append(text[start:first].strip(' ,，;\n\t'))
        start = max(start,last)
    parts.append(text[start:].strip(' ,，;\n\t'))
    return '\n'.join(part for part in parts if part.strip(' .,，;!?。！？\r\n\t'))


def _example_groups(text):
    quotes = list(_QUOTES.finditer(text))
    headers = [label for label in _SECTION.finditer(text)
               if not any(quote.start()<label.start()<quote.end() for quote in quotes)]
    has_operative_section = any(not label['example'] for label in headers)
    excluded = []
    for index,label in enumerate(headers):
        if label['example']:
            end = headers[index+1].start() if index+1<len(headers) else len(text)
            is_only_example = re.search(r'(?:설명|참고)\s*용',label['example'])
            if has_operative_section or is_only_example or not _EXAMPLE_REQUEST.search(text[label.end():end]):
                excluded.append((label.start(),end))
    if excluded and has_operative_section:
        excluded.extend((label.start(),label.end()) for label in headers if label['active'])
    for quote in quotes:
        if role := _QUOTED_ROLE.match(text,quote.end()):
            first,last = quote.start(),role.end()
        elif intro := _QUOTED_INTRO.search(text[:quote.start()]):
            end = _END_OF_QUOTED_EXAMPLE.match(text,quote.end())
            if not end:
                continue
            first,last = intro.start(),end.end()
        else:
            continue
        if punctuation := _EXAMPLE_END_PUNCTUATION.match(text,last):
            last = punctuation.end()
        excluded.append((first,last))
    return excluded


def calculation_text(text):
    """Remove explicitly illustrative clauses while retaining the actual request."""
    if not _EXAMPLE.search(text):
        return text
    text = _remove_spans(text,_example_groups(text))
    excluded = []
    start = 0
    list_items = []

    def add_clause(first,last,end):
        clause = text[first:last].strip(' ,，;')
        if role := _NON_INPUT_ROLE.search(clause):
            if list_items and role['both']:
                first = list_items[-1]
            elif list_items and role['all']:
                first = list_items[0]
            excluded.append((first,end))
        elif _EXAMPLE.search(clause) and _REFUSED_INPUT.search(clause):
            excluded.append((first,end))
        return clause

    for boundary in _INPUT_BOUNDARY.finditer(text):
        end = boundary.end() if boundary['refusal'] else boundary.start()
        earlier = len(excluded)
        clause = add_clause(start,end,boundary.end())
        if boundary['comma'] and clause and earlier==len(excluded) and not _COMMITTED_CLAUSE.search(clause):
            list_items.append(start)
        else:
            list_items.clear()
        start = boundary.end()
    add_clause(start,len(text),len(text))
    return _remove_spans(text,excluded)


def _policy_signal(text, continuing, regions):
    return bool(_POLICY.search(text) or positive_species(text) or continuing and _RETURN.search(text)
                or _POLICY_ACTION.search(text) and any(re.search(pattern, text, re.I) for _, pattern, _, _ in TOPICS)
                or continuing and regions and any(resolve_reply(text,regions)))


def _separate(text, continuing, regions):
    for separator in _DISMISSAL.finditer(text):
        before = text[:separator.start()]
        after = text[separator.end():].lstrip(' ,.!?;。！？\t\r\n')
        if _OFF_TOPIC.search(before) and not _policy_signal(before, continuing, regions) and _policy_signal(after, continuing, regions):
            return after
    for separator in _SEPARATOR.finditer(text):
        before = text[:separator.start()].rstrip()
        after = text[separator.end():].lstrip()
        has_policy_before = _policy_signal(before, continuing, regions)
        has_policy_after = _policy_signal(after, continuing, regions)
        if _OFF_TOPIC.search(before) and not has_policy_before and has_policy_after:
            return after
        if _OFF_TOPIC.search(after) and has_policy_before and not has_policy_after:
            return before
    return None


def policy_part(text, *, continuing=False, regions=()):
    """Return a verbatim policy span, or an empty string for a clear detour."""
    while _OFF_TOPIC.search(text):
        separated = _separate(text, continuing, regions)
        if separated is None:
            return text if _policy_signal(text, continuing, regions) else ''
        text = separated
    return text
