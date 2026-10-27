"""Conservative routing for road cleaning and resuspension, without inferring local effects."""
import re

EXAMPLE='도로 분진흡입청소를 늘리면 수거량과 재비산 미세먼지 감축은 어떻게 계산할 수 있을까?'


def is_candidate(text):
    return bool(re.search(r'재비산|노면\s*청소|분진\s*흡입|도로\s*(청소|세척|살수)|도로\s*분진',text))
