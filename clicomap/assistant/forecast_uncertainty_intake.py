"""Recognize an explicit request for uncertainty in a difference between forecasts."""
import re

OPEN = '두 예보 차이의 불확실성 비교'
BACK = '기존 예보 점수 보기'
ASK = '비교할 예보 두 가지를 순서대로 알려주세요. 예를 들어 “Timestral과 비선형 회귀”라고 적어주세요.'
_DIFFERENCE = re.compile(r'차이(?:가|의|는|를)?\s*(?:(?:얼마나\s*|\d+\s*%\s*)?(?:불확실(?:성)?|신뢰\s*(?:구간|범위)|유의|확실)|'
                         r'정말\s*(?:있|큰))|(?:부트스트랩|재표집)\s*(?:차이|비교|범위)')


def requested(text):
    if text == OPEN:
        return True
    return any(not re.match(r'\s*(?:은|는|을|를)?\s*(?:빼|제외|말고)', text[match.end():])
               for match in _DIFFERENCE.finditer(text))


def models(text, previous=()):
    from .forecast_policy_replay import MODEL_TEXT

    found = []
    for model, pattern in MODEL_TEXT.items():
        found.extend((item.start(), model) for item in re.finditer(pattern, text, re.I)
                     if not re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|제외|아니|빼)', text[item.end():]))
    named = list(dict.fromkeys(model for _, model in sorted(found)))
    if len(named) == 2:
        return named, None
    if len(named) == 1 and len(previous) == 1 and previous[0] != named[0]:
        return [previous[0], named[0]], None
    if not named and len(previous) == 2:
        return list(previous), None
    return named[:1] if len(named) == 1 else [], ASK
