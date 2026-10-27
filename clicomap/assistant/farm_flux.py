"""Conservative farm NH3 candidate, without guessing policy efficiencies."""
import re

EXAMPLE = '돈사 환기나 저단백 사료 변경의 암모니아 배출량과 비용을 비교해줘'


def is_candidate(text):
    if re.search(r'액비\s*순환|피트\s*순환|ATAD',text,re.I):
        return True
    return bool(re.search(r'돈사|양돈|축사|가축분뇨|축산|저단백\s*사료|액비순환|피트순환|ATAD', text,re.I)
                and re.search(r'암모니아|NH3|사료|환기|분뇨|배출|악취', text, re.I))
