"""Scoped visual language for the conversation workspace."""
import streamlit as st
from .theme import palette,is_dark


def inject():
    p=palette();soft='#16312e' if is_dark() else '#eaf3ef'
    st.markdown(f'''<style>
    [data-testid="stAppDeployButton"] {{display:none;}}
    .st-key-cw_shell {{max-width:1120px;margin:0 auto;padding-bottom:1rem;}}
    .cw-kicker {{font-size:11px;letter-spacing:.16em;font-weight:700;color:{p['accent']};text-transform:uppercase;margin-bottom:14px;}}
    .cw-hero {{padding:24px 0 10px;max-width:780px;margin:auto;text-align:center;}}
    .cw-hero h1 {{font-size:46px;line-height:1.28;letter-spacing:-.055em;font-weight:730;color:{p['text']};margin:0 0 20px;}}
    .cw-hero p {{font-size:16px;line-height:1.8;color:{p['text_muted']};margin:0 auto 18px;max-width:620px;}}
    .cw-status {{display:inline-flex;align-items:center;gap:7px;padding:5px 11px;border-radius:30px;background:{soft};font-size:11px;color:{p['text']};}}
    .cw-dot {{width:6px;height:6px;background:{p['accent']};border-radius:100%;display:inline-block;}}
    .cw-intro {{font-size:12px;color:{p['text_muted']};letter-spacing:.03em;padding:8px 0 14px;}}
    .cw-answer {{background:{p['surface']};border:1px solid {p['border']};border-left:3px solid {p['accent']};border-radius:16px;padding:26px 28px;margin:12px 0 22px;}}
    .cw-answer h2 {{font-size:25px;letter-spacing:-.04em;margin:0 0 12px;}}
    .cw-answer p {{line-height:1.8;color:{p['text']};margin:0;}}
    .cw-basis {{font-size:11px;font-weight:600;background:{soft};color:{p['text_muted']};border-radius:6px;padding:4px 7px;display:inline-block;margin-bottom:10px;}}
    .st-key-cw_shell [data-testid="stMetric"] {{background:{p['surface']};border:1px solid {p['border']};border-radius:14px;padding:18px 20px;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:29px;letter-spacing:-.04em;}}
    .st-key-cw_shell [data-testid="stChatMessage"] {{border-radius:16px;}}
    .st-key-cw_welcome [data-testid="stButton"] button {{min-height:90px;text-align:left;justify-content:flex-start;padding:18px 22px;background:{p['surface']};border-color:{p['border']};border-radius:14px;}}
    .st-key-cw_choices [data-testid="stButton"] button {{border-radius:20px;font-size:12px;}}
    .st-key-cw_shell [data-testid="stSegmentedControl"] {{margin:10px 0 16px;}}
    .cw-footnote {{font-size:11px;line-height:1.7;color:{p['text_faint']};text-align:center;margin-top:10px;}}
    @media(max-width:700px){{.cw-hero{{padding:22px 0 12px;}}.cw-hero h1{{font-size:33px;}}.cw-hero p{{font-size:14px;}}.cw-answer{{padding:20px;}}}}
    </style>''',unsafe_allow_html=True)
