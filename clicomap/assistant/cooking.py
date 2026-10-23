"""Route explicit cooking-fume questions to observation and capture/device boundaries."""
import re

EXAMPLE='음식점 조리매연을 줄이려고 후드와 집진기를 개선하면 어떤 자료와 비용이 필요할까?'


def is_candidate(text):
    return bool(re.search(r'조리\s*매연|직화\s*구이|고기\s*구이.*(매연|집진|후드)|(?:음식점|주방|조리).*(매연|후드|집진|연기|미세먼지)',text))
