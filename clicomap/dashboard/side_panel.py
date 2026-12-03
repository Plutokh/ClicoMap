"""Side panel presentation for the conversation workspace."""

from contextlib import contextmanager
from html import escape

import streamlit as st


def select(state_key, value=None):
    if value is None:
        st.session_state.pop(state_key, None)
    else:
        st.session_state[state_key] = value


@contextmanager
def docked(title, state_key):
    with st.container(key='cw_docked_panel'):
        with st.container(key='cw_docked_panel_header', horizontal=True, horizontal_alignment='distribute',
                          vertical_alignment='center'):
            st.html(f'<h2 id="cw-docked-panel-title">{escape(title)}</h2>')
            st.button('패널 닫기', key='cw_docked_panel_close', type='tertiary',
                      on_click=select, args=(state_key,))
        st.html('''<script>
requestAnimationFrame(() => {
  const panel = document.querySelector('.st-key-cw_docked_panel');
  if (!panel || panel.hasAttribute('aria-labelledby')) return;
  panel.setAttribute('role', 'complementary');
  panel.setAttribute('aria-labelledby', 'cw-docked-panel-title');
  panel.tabIndex = 0;
  if (matchMedia('(max-width: 899px)').matches) {
    panel.focus({preventScroll: true});
    panel.scrollIntoView({block: 'start'});
  }
});
</script>''', unsafe_allow_javascript=True)
        yield
