"""Recognize questions about an edge of a previously compared budget range."""
import re


BACK = '증액 결과 보기'
_EXPLICIT = re.compile(r'공지\s*후보\s*(?P<case>[1-9][0-9]?)번\s+충족\s*구간\s*'
                       r'(?P<interval>[1-9][0-9]{0,3})번\s+(?P<edge>하한|상한)\s*근거')
_ENTRY = re.compile(r'(?:왜\s*)?(?:최소\s*예산|이\s*금액|이\s*예산)(?:부터|에서)\s*'
                    r'(?:목표를\s*)?(?:맞춰|충족해|달성해)(?:요)?')
_EXIT = re.compile(r'(?:왜\s*)?(?:예산을?\s*)?(?:더\s*)?(?:늘리면|올리면|증액하면)\s*'
                   r'(?:목표를\s*)?(?:다시\s*)?(?:못\s*맞춰|충족하지\s*못해|초과해)(?:요)?')


def requested(text):
    query = text.strip().rstrip('.!?。！？')
    if match := _EXPLICIT.fullmatch(query):
        return dict(direction='entry' if match['edge'] == '하한' else 'exit',
                    case=int(match['case']), interval=int(match['interval']))
    if query in ('최소 예산 근거', '충족 구간 하한 근거') or _ENTRY.fullmatch(query):
        return dict(direction='entry')
    if query in ('충족 구간 상한 근거', '증액하면 다시 미충족하는 이유') or _EXIT.fullmatch(query):
        return dict(direction='exit')
    return None


def question(case, interval, direction):
    edge = '하한' if direction == 'entry' else '상한'
    return f'공지 후보 {case}번 충족 구간 {interval}번 {edge} 근거'
