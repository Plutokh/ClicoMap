"""Local routing only; site demand, operating mix and prices require confirmation."""
import re

EXAMPLE='기존 온수보일러를 공기-물 히트펌프로 바꾸면 추운 날과 공급수온에 따라 전력·비용·미세먼지 효과가 어떻게 달라질까?'


def is_candidate(text):
    return bool(re.search(r'히트\s*펌프|난방\s*전환',text))
