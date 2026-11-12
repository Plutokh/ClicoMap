"""Recognize a request to compare two previously saved analyses."""
from copy import deepcopy
import re

from .conversation_state import result_revision


def requested(text):
    comparison = re.search(r'비교|차이|달라진|바뀐\s*(?:점|항목)', text)
    saved = re.search(r'저장한|저장된|기록에\s*(?:있는|남은)|작년에\s*본|지난번|이전\s*(?:계산|분석|정책안)', text)
    analyses = re.search(r'계산|분석|정책안|입력과\s*결과', text)
    return bool(comparison and saved and analyses and re.search(r'다시|나란히|한\s*화면|두\s*(?:개|건)|기록|저장', text))


def respond(state, text):
    from .conversation import new_state

    updated = deepcopy(state if state is not None else new_state())
    if updated.get('result'):
        updated['result_revision'] = result_revision(updated)
    updated['revision'] += 1
    updated['view_request'] = '기록 비교'
    updated['messages'] = [*updated['messages'][-38:],
                           dict(role='user', content=text),
                           dict(role='assistant', content='기록 비교에서 기준과 대안으로 볼 저장 분석을 골라주세요. 각 분석의 입력과 결과, 사용한 근거를 나란히 볼 수 있습니다.')]
    return updated
