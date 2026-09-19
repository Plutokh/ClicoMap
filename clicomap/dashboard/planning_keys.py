"""Distinct widget identities prevent browser values leaking between workspaces."""
import streamlit as st


def editor_key(name, mode=None):
    mode = mode or st.session_state.get('pw_mode', 'emissions')
    return f'{mode}_{name}' if mode in ('long_term', 'short_term') else name


def is_editor_key(key, mode=None):
    prefixes = (f'{mode}_rp_',) if mode in ('long_term', 'short_term') else ('rp_',)
    if mode is None:
        prefixes = ('rp_', 'long_term_rp_', 'short_term_rp_')
    return key.startswith(prefixes)
