"""One current view selection, shared by analysis and implementation controls."""
import streamlit as st


_KEY = 'cw_forecast_record_selection'


def identity(seal, choice):
    from clicomap.planning.documents import fingerprint
    for field in ('frontier_scope', 'clock_scope', 'notice_scope'):
        if field in choice:
            return seal[:12]+fingerprint(choice[field])[:8]
    return seal[:12]+('' if choice.get('response_weight') else '_')+fingerprint(choice)[:8]


def read(identity):
    value = st.session_state.get(_KEY, {})
    return dict(value.get('selection', {})) if value.get('identity') == (st.session_state.get('cw_thread_id'), identity) else {}


def remember(identity, **selection):
    st.session_state[_KEY] = dict(identity=(st.session_state.get('cw_thread_id'), identity),
                                  selection=dict(read(identity), **selection))


def from_widget(identity, field, key, values=None):
    selected = st.session_state[key]
    remember(identity, **{field: values[selected] if values is not None else selected})


def prepare(identity, field, key, values):
    saved = read(identity)
    if field not in saved:
        return None
    preferred = saved[field]
    mapping = values if isinstance(values, dict) else {value: value for value in values}
    matches = [key for key, value in mapping.items() if value == preferred]
    if not matches:
        return None
    selected = matches[0]
    if key in st.session_state and st.session_state[key] != selected:
        st.session_state[key] = selected
    return selected


def panel(identity, label, values, default, key, *, format_func=str):
    selected = prepare(identity, 'panel', key, values)
    selected = st.segmented_control(label, values, default=selected or default, label_visibility='collapsed',
        key=key, on_change=from_widget, args=(identity, 'panel', key), format_func=format_func) or default
    remember(identity, panel=selected)
    return selected
