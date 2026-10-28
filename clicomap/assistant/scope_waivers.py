"""Only explicit affirmative scope changes, never a bare exclusion word."""
import re

SIMPLE=r'(?:제외(?:해줘|해주세요|해요|할게(?:요)?|하겠습니다|합니다|하자)?|빼(?:줘|주세요)|뺄게(?:요)?|적용하지\s*않(?:을게(?:요)?|겠습니다))'
COMPOUND=r'(?:제외하고|제외해서|빼고|말고|적용하지\s*않고|(?:계산|평가|검토)하지\s*말고)'
ENDING=r'(?:계산|비교|검토)(?:해줘|해주세요|하자|할게(?:요)?|해요)?|보자|볼게(?:요)?|보여줘|알려줘|찾아줘|추천해줘|골라줘|달성해줘'


def affirmative_tail(text,end):
    tail=text[end:]
    # Decimals are not sentence boundaries. A question about removing a
    # condition is not permission to remove it from the current calculation.
    boundary=re.search(r'(?<!\d)[.!?;](?!\d)|\n',tail)
    fragment=tail[:boundary.start()] if boundary else tail
    if boundary and boundary[0]=='?':return False
    fragment=re.sub(r'^\s*(?:(?:조건|제약|상한|제한|목표|평가|분석|검증)\s*)?(?:은|는|을|를|만|도)?\s*','',fragment)
    fragment=re.sub(r'^(?:(?:이번|현재)\s*(?:검토|계산)(?:에서는|에서|에\s*한해)?\s*)?','',fragment).strip()
    if re.fullmatch(SIMPLE,fragment):return True
    match=re.match(COMPOUND,fragment)
    if not match:return False
    rest=fragment[match.end():].strip()
    if not rest:return True
    if re.search(r'싶|원치|원하지|뜻.{0,15}아니|하지\s*말|않|안\s*(?:돼|되)|아니|할\s*생각|해야|할까|될까',rest):return False
    return bool(re.fullmatch(r'.{0,180}(?:'+ENDING+r')',rest))


def has_waiver(text,alias):
    return any(affirmative_tail(text,m.end()) for m in re.finditer(r'(?<![A-Za-z0-9가-힣])(?:'+alias+r')(?![A-Za-z0-9])',text,re.I))
