"""Route explicit indoor filtration questions without inferring room conditions."""
import re

EXAMPLE='교실 공기청정기를 종일 켜는 것과 쉬는 시간에 끄는 것을 비교해서 미세먼지 노출과 전기요금 차이를 알려줘'


def is_candidate(text):
    return bool(re.search(r'공기\s*청정기|(?:실내|교실|유치원|경로당).{0,30}(?:정화|여과|환기)',text))
