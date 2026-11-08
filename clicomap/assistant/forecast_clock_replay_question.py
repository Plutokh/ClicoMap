"""Identify read-only or paired observation-clock follow-ups."""
import re


QUICK_COMPARE = '같은 시행안에서 관측 자료 시점만 비교'
MISSING = '이 시행안의 기존 기상 선택 예보는 전날 자료 기록만 있습니다. 두 시점에 공통인 예보를 선택한 뒤 비교할 수 있습니다.'


def requests_comparison(text):
    if text==QUICK_COMPARE:
        return True
    value = re.sub(r'PM\s*2[.]5','PM',text,flags=re.I)
    if re.search(r'\d|다시\s*계산|바꿔\s*(?:줘|요|서)|새\s*질문|감축량|건강\s*편익|해제해\s*줘',value):
        return False
    if not re.search(r'차이|달라|비교|더\s*놓|대응.{0,10}변',value):
        return False
    reference = re.search(r'전날|전일|지연\s*전|지연\s*없이',value)
    delayed = re.search(r'이틀\s*전|하루\s*지연|지연\s*후',value)
    before_after = re.search(r'(?:자료|관측|하루).{0,10}지연\s*전후',value)
    return bool((reference and delayed) or before_after)
