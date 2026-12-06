"""Short labels from frozen result inputs, without rescore or source loading."""
import math

VERSION = 1


def label(result):
    if not isinstance(result, dict): return '저장된 분석'
    doc = result.get('document') or {}
    if not isinstance(doc, dict): doc = {}
    request = doc.get('request') or {}
    if not isinstance(request, dict): request = {}
    inputs = {r.get('label'): r.get('value') for r in result.get('inputs', []) if isinstance(r, dict)}
    region = doc.get('region_name') or inputs.get('지역') or inputs.get('대상 지역') or inputs.get('검토 지역')
    if not region: region = doc.get('region') or request.get('region')
    start, end = doc.get('start') or request.get('start'), doc.get('end')
    parts = [str(region)] if region else []
    if start:
        if end: parts.append(str(start)+'–'+str(end))
        elif request.get('months'): parts.append(str(start)+' · '+str(request['months'])+'개월')
        else: parts.append(str(start))
    if result.get('kind') == 'forecast_review':
        purpose = {'decision': '미탐·오탐', 'compute_cost': '추론시간', 'accuracy': '예측 정확도', 'policy_replay': '대응 일정·비용'}.get(doc.get('display_intent'), '예측 정확도')
        parts.append(purpose)
        if doc.get('display_intent') == 'decision' and isinstance(doc.get('decision'), dict):
            event = doc['decision']; threshold = event.get('threshold')
            target = 'P80' if event.get('event') == 'P80' else f'{threshold:g}' if type(threshold) in (int, float) and math.isfinite(threshold) else ''
            rule = {'point': '점예측', 'upper': '상한', 'lower': '하한'}.get(event.get('rule'), '')
            direction = {'gt': '초과', 'ge': '이상', 'lt': '미만', 'le': '이하'}.get(event.get('operator'), '')
            parts.append(rule+' '+target+direction)
        if doc.get('input_clock', {}).get('horizon') == 2: parts.append('자료 하루 지연')
    else:
        parts.append({'pathway': '기간별 정책 계획', 'portfolio': '정책 조합', 'requirements': '감축 목표',
                      'calendar': '운영 일정', 'capacity': '설치·용량', 'forecast': '농도 전망'}.get(result.get('kind'), result.get('title', '저장된 분석')))
    return ' · '.join(p for p in parts if p).strip()[:240]
