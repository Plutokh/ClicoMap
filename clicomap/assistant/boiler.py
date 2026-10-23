"""Conservative local candidate routing; never choose a plant or infer efficiencies."""
import re

EXAMPLE = '산업용 LNG 보일러의 부하를 91.6%에서 61.2%로 바꾸면 같은 열공급량의 연료비와 NOx는 어떻게 달라질까?'


def is_candidate(text):
    return bool(re.search(r'보일러|저녹스\s*버너|LB[- ]?800', text, re.I))


def suggested_loads(text):
    match = re.search(r'부하(?:율)?\s*(?:를|을|이|가|:)?\s*([-+]?\d+(?:\.\d+)?)\s*%\s*에서\s*([-+]?\d+(?:\.\d+)?)\s*%', text)
    return (float(match[1]), float(match[2])) if match else (None, None)
