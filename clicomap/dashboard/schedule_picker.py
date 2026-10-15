"""Native calendar controls; selection is explicit and separate from computation."""
from .evidence_notes import caption as evidence_caption
import calendar
from datetime import date, timedelta

import streamlit as st


def date_options(start, end):
    if not isinstance(start, date) or not isinstance(end, date) or not 0 <= (end - start).days < 366:
        return []
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def _from_range(key, start_key, end_key):
    # Saving/resetting or switching plans can remove widgets before a delayed
    # browser event is delivered. It must not recreate the previous editor.
    if key not in st.session_state:
        return
    values = st.session_state[key] or ()
    st.session_state[start_key] = values[0] if values else None
    st.session_state[end_key] = values[1] if len(values) == 2 else None


def _from_pair(key, start_key, end_key):
    if start_key not in st.session_state or end_key not in st.session_state:
        return
    start, end = st.session_state[start_key], st.session_state[end_key]
    st.session_state[key] = (start, end) if start and end and start <= end else ()


def choose_duration(key, start_key, end_key, count, fallback):
    start = st.session_state.get(start_key) or fallback
    end = start + timedelta(days=count - 1)
    st.session_state.update({key: (start, end), start_key: start, end_key: end})


def date_range(label, key, start_key, end_key, *, start, end, help=None):
    st.session_state.setdefault(start_key, start)
    st.session_state.setdefault(end_key, end)
    pair = (st.session_state[start_key], st.session_state[end_key])
    st.session_state.setdefault(key, pair if all(pair) and pair[0] <= pair[1] else ())
    st.date_input(label, key=key, format='YYYY-MM-DD', help=help,
        on_change=_from_range, args=(key, start_key, end_key))
    with st.expander('시작·종료일 직접 입력', expanded=False):
        a, b = st.columns(2)
        a.date_input('평가 시작일' if key == 'pw_period_range' else '정책 시작일', key=start_key,
            format='YYYY-MM-DD', on_change=_from_pair, args=(key, start_key, end_key))
        b.date_input('평가 종료일' if key == 'pw_period_range' else '운영 종료일', key=end_key,
            format='YYYY-MM-DD', on_change=_from_pair, args=(key, start_key, end_key))
    return st.session_state[start_key], st.session_state[end_key]


def _set_days(key, options, mode):
    st.session_state[key] = [day for day in options if mode == 'all'
        or mode == 'weekdays' and date.fromisoformat(day).weekday() < 5
        or mode == 'weekends' and date.fromisoformat(day).weekday() >= 5]


def _toggle(key, day):
    selected = set(st.session_state[key])
    selected.remove(day) if day in selected else selected.add(day)
    st.session_state[key] = sorted(selected)


def day_calendar(label, options, key, *, weekdays_key=None):
    """Keep [] distinct from all dates; changing display month never changes input."""
    st.session_state.setdefault(key, list(options))
    before = list(st.session_state[key])
    previous_options = st.session_state.get(key + '_options')
    if previous_options and set(before) == set(previous_options) and previous_options != options:
        before = list(options)
    available = set(options)
    st.session_state[key] = [day for day in before if day in available]
    st.session_state[key + '_options'] = list(options)
    if set(before) - available:
        evidence_caption('변경한 기간 밖의 선택일을 제외했습니다. 달력에서 시행일을 다시 확인하세요.')
    st.markdown('**' + label + '**')
    if not options:
        st.info('날짜를 올바르게 입력하면 시행일 달력이 표시됩니다.')
        return []
    for col, mode, title in zip(st.columns(4), ('all', 'weekdays', 'weekends', 'none'),
                               ('매일', '월~금', '토·일', '모두 해제')):
        col.button(title, key=weekdays_key if mode == 'weekdays' and weekdays_key else 'calendar:' + key + '_' + mode,
            width='stretch', on_click=_set_days, args=(key, list(options), mode))
    months = sorted({day[:7] for day in options})
    month_key = key + '_month'
    if st.session_state.get(month_key) not in months:
        st.session_state[month_key] = months[0]
    if len(months) > 1:
        month = st.selectbox('달력 표시 월', months, key=month_key,
            format_func=lambda s: s[:4] + '년 ' + str(int(s[5:])) + '월')
    else:
        month = months[0]
    year, number = map(int, month.split('-'))
    evidence_caption(f'{year}년 {number}월 · 색이 채워진 날짜가 선택일입니다.')
    grid_key = 'calendar_grid_' + key
    st.html(f'''<style>
    .st-key-{grid_key} [data-testid="stHorizontalBlock"] {{flex-wrap:nowrap!important;gap:4px!important}}
    .st-key-{grid_key} [data-testid="stColumn"] {{flex:1 1 0!important;width:calc(100% / 7)!important;min-width:0!important}}
    .st-key-{grid_key} button {{padding:0!important;min-height:40px!important;white-space:nowrap}}
    .st-key-{grid_key} [data-testid="stCaptionContainer"] {{text-align:center}}
    </style>''')
    available, selected = set(options), set(st.session_state[key])
    with st.container(key=grid_key):
        for col, weekday in zip(st.columns(7), '월화수목금토일'):
            col.caption(weekday)
        for week in calendar.Calendar().monthdatescalendar(year, number):
            for col, day in zip(st.columns(7, gap='small'), week):
                iso = day.isoformat()
                col.button(str(day.day) if day.month == number else '·', key='calendar:' + key + '_day_' + iso,
                    width='stretch', type='primary' if iso in selected else 'secondary',
                    disabled=iso not in available or day.month != number,
                    help=f'{iso} ({"월화수목금토일"[day.weekday()]}) · ' + ('선택됨' if iso in selected else '선택 안 됨'),
                    on_click=_toggle, args=(key, iso))
    evidence_caption(f'선택 {len(selected)}일 / 기간 {len(options)}일 · 월~금은 공휴일을 자동 제외하지 않습니다.')
    return list(st.session_state[key])
