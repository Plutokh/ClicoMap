"""Package actions and registered-policy timelines, without changing effect rules."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from clicomap.planning.drafts import evaluation_window
from clicomap.planning.policy_goals import validate_goal_overlap
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.policy_schedule import is_operating
from .planning_state import PACKAGES, reset_editor
from .planning_keys import editor_key
from .policy_presentation import policy_description, policy_identity


def start_policy(plan):
    reset_editor(st.session_state.pw_region)
    if plan == 'B':
        st.session_state['pw_b_enabled'] = True
    st.session_state[editor_key('rp_package')] = PACKAGES[plan]


def copy_policy(source, index, target):
    """Validate first: rejected copies leave both packages and editor untouched."""
    record = deepcopy(st.session_state[PACKAGES[source]][index])
    destination = st.session_state[PACKAGES[target]]
    try:
        if len(destination) >= 100:
            raise ValueError('한 계획에는 최대 100개 정책을 담을 수 있습니다.')
        if policy_identity(record) in {policy_identity(row) for row in destination}:
            raise ValueError('같은 정책이 이미 있습니다. 대상 안의 정책을 수정해 주세요.')
        validate_goal_overlap([*destination, record])
    except ValueError as exc:
        st.session_state['policy_package_error'] = str(exc)
        return
    st.session_state[PACKAGES[target]] = [*destination, record]
    if target == 'B':
        st.session_state['pw_b_enabled'] = True
    st.session_state['regional_notice'] = f'{source}안의 정책 한 개를 {target}안에 복사했습니다. 새 정책이 반영되도록 다시 계산하세요. 기존 비용·비금전 가정도 확인하세요.'


def schedule_cells(draft, records):
    start, end = map(date.fromisoformat, evaluation_window(draft))
    daily = (end - start).days < 31
    points = list(pd.date_range(start, end)) if daily else list(range(start.year, end.year + 1))
    cells = []
    for raw in records:
        policy = PolicyScenario(**raw)
        if daily:
            cells.append([is_operating(policy, point) for point in points])
        else:
            # Any scheduled day in the evaluated part of each year, not adoption completion.
            cells.append([any(is_operating(policy, day) for day in pd.date_range(
                max(start, date(year, 1, 1)), min(end, date(year, 12, 31)))) for year in points])
    return daily, points, cells


def render_schedule(draft, names, *, expanded=None):
    plans = ['A'] + (['B'] if st.session_state.pw_b_enabled else [])
    if draft['reference_mode'] == 'planned':
        plans.append('reference')
    count = sum(len(st.session_state[PACKAGES[plan]]) for plan in plans)
    if not count:
        return
    with st.expander('등록 정책을 한 일정표에서 보기', expanded=draft.get('project_kind') == 'short_term' if expanded is None else expanded):
        all_records = [raw for plan in plans for raw in st.session_state[PACKAGES[plan]]]
        daily, points, cells = schedule_cells(draft, all_records)
        headings = [f'{day.month}/{day.day}<br>{"월화수목금토일"[day.weekday()]}' for day in points] if daily else [f'{year}년' for year in points]
        body, position = [], 0
        for plan in plans:
            for index, record in enumerate(st.session_state[PACKAGES[plan]]):
                label = ('기준' if plan == 'reference' else plan + '안') + f' · {index+1}. ' + policy_description(record, names)
                body.append('<tr><th scope="row">' + escape(label) + '</th>' + ''.join(
                    '<td class="on" aria-label="시행 예정">●</td>' if active else '<td aria-label="시행 없음">·</td>' for active in cells[position]) + '</tr>')
                position += 1
        st.html('<style>.policy-schedule{overflow-x:auto}.policy-schedule table{border-collapse:collapse;width:100%;font-size:13px}.policy-schedule th,.policy-schedule td{border:1px solid #d9e3e8;padding:7px;text-align:center;white-space:nowrap}.policy-schedule th:first-child{text-align:left}.policy-schedule .on{background:#d9eee9;color:#186657}</style>'
            + '<div class="policy-schedule"><table aria-label="등록 정책 시행 일정"><thead><tr><th>계획·정책</th>'
            + ''.join('<th scope="col">' + value + '</th>' for value in headings) + '</tr></thead><tbody>' + ''.join(body) + '</tbody></table></div>')
        evidence_caption('●는 등록된 시행 일정입니다. 감축량·효과 크기를 나타내지 않습니다. A/B는 각각 별도 계획이며 서로 합산하지 않습니다.'
            + ('' if daily else ' 연도 셀은 평가기간 중 시행일이 하루 이상 있는 연도입니다.'))
        evidence_caption('지속형 대책은 도입 종료 뒤에도 운영됩니다. 각 정책의 적용 지역은 카드에서 확인하세요.')
