"""Offer solvent-specific analysis while keeping atmospheric questions available for separate review."""
import re

EXAMPLE='도장·인쇄·세탁소의 도료와 용제를 바꿔서 VOC를 줄이면 어떤 자료와 비용이 필요할까?'


def is_candidate(text):
    return bool(re.search(r'(?<![A-Za-z])VOCs?(?![A-Za-z])|휘발성\s*유기|용제|(?:도료|잉크).*(교체|전환|저감|사용|배출)|(?:세탁소|인쇄소).*(회수|저감|방지|배출)',text,re.I))
