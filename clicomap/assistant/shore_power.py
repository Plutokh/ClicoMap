"""Offer a bounded shore-electricity route, never infer a port-wide inventory."""
import re

EXAMPLE = '나라호의 2023년 육상전력 사용량과 비용을 확인하고 발전기 사용과 비교해줘'


def is_candidate(text):
    return bool(re.search(r'육상\s*(?:전력|전원)|선박\s*전기|(?<![A-Za-z])AMP(?![A-Za-z])|shore\s*power', text, re.I))


def suggested_year(text):
    years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', text))
    return int(next(iter(years))) if len(years) == 1 and years <= {str(y) for y in range(2019, 2024)} else None
