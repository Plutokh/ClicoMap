"""Scoped visual language for the conversation workspace."""
import streamlit as st
from .theme import palette,is_dark


def inject():
    p=palette();soft='#16312e' if is_dark() else '#eaf3ef'
    st.markdown(f'''<style>
    [data-testid="stAppDeployButton"] {{display:none;}}
    .st-key-cw_shell {{max-width:1440px;margin:0 auto;padding-bottom:8px;}}
    [data-testid="stBottom"] {{background:{p['bg'] if 'bg' in p else p['surface']};}}
    [data-testid="stBottom"]>div {{max-width:1100px;margin:0 auto;padding:6px 24px 8px;}}
    [data-testid="stBottomBlockContainer"] {{padding:0!important;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{padding-top:8px!important;padding-bottom:4px!important;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"] {{gap:.25rem;}}
    body:has(.st-key-cw_shell) [data-testid="stHeader"] {{display:none;}}
    [data-testid="stBottom"] [data-testid="stChatInput"] {{border:1.5px solid {p['accent']};border-radius:18px;background:{p['surface']};box-shadow:0 -4px 28px #173c4812;min-height:64px;}}
    [data-testid="stBottom"] textarea {{font-size:15px!important;line-height:1.7!important;}}
    .st-key-cw_chat_feed {{height:clamp(120px,29dvh,270px)!important;}}
    .st-key-cw_shell [data-testid="stVerticalBlock"] {{gap:.45rem;}}
    .st-key-cw_shell [data-testid="stButton"] button,.st-key-cw_shell [data-testid="stDownloadButton"] button {{min-height:32px;padding:4px 10px;}}
    .st-key-cw_shell [role="tab"] {{padding-top:4px;padding-bottom:4px;min-height:30px;}}
    .st-key-cw_shell h3 {{font-size:20px;padding:.15rem 0;}}
    .st-key-cw_shell [data-testid="stMetric"] {{padding:8px 12px!important;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:24px!important;}}
    [data-testid="stElementContainer"]:has(iframe[title*="clicomap_history_profile"]) {{display:none;}}
    .cw-kicker {{font-size:11px;letter-spacing:.16em;font-weight:700;color:{p['accent']};text-transform:uppercase;margin-bottom:14px;}}
    .cw-hero {{padding:6px 0;max-width:880px;margin:auto;text-align:center;}}
    .cw-hero h1 {{font-size:32px;line-height:1.35;letter-spacing:-.055em;font-weight:730;color:{p['text']};margin:6px 0 12px!important;padding:0!important;}}
    .cw-hero p {{font-size:14px;line-height:1.7;color:{p['text_muted']};margin:0 auto 10px;max-width:680px;}}
    .cw-status {{display:inline-flex;align-items:center;gap:7px;padding:5px 11px;border-radius:30px;background:{soft};font-size:11px;color:{p['text']};}}
    .cw-dot {{width:6px;height:6px;background:{p['accent']};border-radius:100%;display:inline-block;}}
    .cw-intro {{font-size:12px;color:{p['text_muted']};letter-spacing:.03em;padding:0;}}
    .cw-answer {{background:{p['surface']};border:1px solid {p['border']};border-left:3px solid {p['accent']};border-radius:16px;padding:26px 28px;margin:12px 0 22px;}}
    .cw-answer h2 {{font-size:25px;letter-spacing:-.04em;margin:0 0 12px;}}
    .cw-answer p {{line-height:1.8;color:{p['text']};margin:0;}}
    .cw-basis {{font-size:11px;font-weight:600;background:{soft};color:{p['text_muted']};border-radius:6px;padding:4px 7px;display:inline-block;margin-bottom:10px;}}
    .st-key-cw_shell [data-testid="stMetric"] {{background:{p['surface']};border:1px solid {p['border']};border-radius:14px;padding:18px 20px;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:29px;letter-spacing:-.04em;}}
    .st-key-cw_shell [data-testid="stChatMessage"] {{border-radius:16px;}}
    .st-key-cw_welcome [data-testid="stButton"] button {{min-height:70px;text-align:left;justify-content:flex-start;padding:14px 18px;background:{p['surface']};border-color:{p['border']};border-radius:14px;}}
    .st-key-cw_choices [data-testid="stButton"] button {{border-radius:20px;font-size:12px;}}
    .st-key-cw_shell [data-testid="stSegmentedControl"] {{margin:4px 0;}}
    .cw-footnote {{font-size:11px;line-height:1.7;color:{p['text_faint']};text-align:center;margin-top:10px;}}
    .cw-board-top {{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:8px 0 12px;}}
    .cw-board-kicker {{font-size:10px;font-weight:700;letter-spacing:.12em;color:{p['accent']};}}
    .cw-board-title {{font-size:23px;line-height:1.35;font-weight:650;letter-spacing:-.04em;margin-top:3px;}}
    .cw-board-title span {{font-size:16px;color:{p['text_muted']};font-weight:400;margin-left:10px;}}
    .cw-record {{font:11px ui-monospace,monospace;color:{p['text_faint']};white-space:nowrap;}}
    .cw-context-strip {{display:flex;flex-wrap:wrap;gap:8px 24px;padding:10px 14px;border:1px solid {p['border']};background:{p['surface_alt']};font-size:11px;color:{p['text_muted']};}}
    .cw-context-strip b {{margin-left:8px;color:{p['text']};font-weight:600;font-variant-numeric:tabular-nums;}}
    .cw-decision {{padding:10px 15px;border-left:3px solid {p['accent']};background:{soft};margin:9px 0;}}
    .cw-decision-label {{font-size:10px;font-weight:700;color:{p['accent']};margin-bottom:5px;}}
    .cw-assumption-tag {{display:inline-block;margin-left:10px;padding:2px 6px;border:1px solid {p['border']};color:{p['text_muted']};background:{p['surface']};font-weight:500;}}
    .cw-decision strong {{font-size:19px;letter-spacing:-.03em;}}
    .cw-decision p {{font-size:11px;line-height:1.7;color:{p['text_muted']};margin:6px 0 0!important;}}
    .cw-board-tiles {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:0 0 12px;}}
    .cw-board-tiles>div {{border:1px solid {p['border']};background:{p['surface']};padding:9px 13px;min-width:0;}}
    .cw-board-tiles span {{display:block;font-size:11px;color:{p['text_muted']};}}
    .cw-board-tiles strong {{display:block;font-size:23px;font-weight:650;letter-spacing:-.04em;margin:3px 0;font-variant-numeric:tabular-nums;}}
    .cw-board-tiles small {{font-size:10px;line-height:1.55;color:{p['text_faint']};display:block;}}
    .st-key-cw_board [data-testid="stVerticalBlockBorderWrapper"] {{border-radius:4px!important;background:{p['surface']};}}
    .st-key-cw_board [class*="st-key-cw_panel_"] {{border-radius:4px!important;background:{p['surface']};padding:12px!important;}}
    .st-key-cw_board [data-testid="stHorizontalBlock"] {{gap:12px;}}
    .cw-panel-head {{display:flex;align-items:center;gap:9px;margin-bottom:4px;}}
    .cw-panel-head>span {{font:10px ui-monospace,monospace;color:{p['accent']};border:1px solid {p['border']};padding:2px 4px;}}
    .cw-panel-title {{font-size:14px;line-height:1.4;font-weight:650;letter-spacing:-.02em;}}
    .cw-panel-detail {{font-size:10px;line-height:1.6;color:{p['text_faint']};margin-bottom:10px;}}
    .cw-fact {{border-top:1px solid {p['border_soft']};padding:9px 0;font-size:11px;line-height:1.65;}}
    .cw-fact b {{display:block;font-size:10px;font-weight:650;margin-bottom:4px;color:{p['accent']};}}
    .cw-fact span {{color:{p['text_muted']};}}
    .st-key-cw_board [data-testid="stCaptionContainer"] {{font-size:10px;line-height:1.6;}}
    .st-key-cw_adaptive_board [class*="st-key-cw_adaptive_panel_"] {{border-radius:4px!important;background:{p['surface']};padding:12px!important;}}
    .st-key-cw_adaptive_board [data-testid="stHorizontalBlock"] {{gap:12px;}}
    .st-key-cw_compact_summary [data-testid="stMetricValue"] {{font-size:20px!important;}}
    .st-key-cw_compact_result_summary [data-testid="stMetricValue"] {{font-size:20px!important;}}
    .st-key-cw_compact_result_summary [data-testid="stMetric"] {{padding:4px 12px!important;}}
    [class*="st-key-cw_compact_panel_"] {{overflow-x:hidden!important;}}
    [class*="st-key-cw_compact_panel_"]>[data-testid="stElementContainer"]:has([data-testid="stDataFrame"]) {{overflow:hidden;}}
    [data-testid="stElementContainer"]:has(.cw-tradeoff-mobile) {{display:none;}}
    @media(max-width:600px){{
      .st-key-cw_tradeoff_grid,.st-key-cw_replay_model_grid,.st-key-cw_replay_choice_grid,.st-key-cw_replay_rank_grid,.st-key-cw_replay_budget_grid {{display:none;}}
      .cw-replay-choice-mobile {{max-height:155px;overflow-y:auto;}}
      [data-testid="stElementContainer"]:has(.cw-tradeoff-mobile) {{display:block;}}
      .cw-tradeoff-mobile table {{width:100%;table-layout:fixed;border-collapse:collapse;font-size:11px;line-height:1.25;}}
      .cw-tradeoff-mobile th,.cw-tradeoff-mobile td {{padding:4px 3px;border-bottom:1px solid {p['border']};overflow-wrap:anywhere;text-align:center;}}
      .cw-tradeoff-mobile th:first-child {{width:22%;text-align:left;}}
      .cw-tradeoff-mobile th:nth-child(2) {{width:13%;}}
      .cw-tradeoff-mobile th:nth-child(3) {{width:32%;}}
      .cw-tradeoff-mobile th:nth-child(4) {{width:19%;}}
      .cw-replay-model-mobile table {{line-height:1.1;}}
      .cw-replay-model-mobile th,.cw-replay-model-mobile td {{padding:2px 3px;}}
      .cw-replay-model-mobile th:nth-child(1) {{width:28%;}}
      .cw-replay-model-mobile th:nth-child(n+2) {{width:24%;}}
      .cw-replay-rank-mobile th:nth-child(1) {{width:26%;}}
      .cw-replay-rank-mobile th:nth-child(2) {{width:30%;}}
      .cw-replay-rank-mobile th:nth-child(3) {{width:44%;}}
      .cw-replay-budget-mobile {{max-height:142px;overflow-y:auto;}}
      .cw-replay-budget-mobile th:nth-child(n) {{width:auto;}}
      .st-key-cw_replay_model_controls [data-testid="stButtonGroup"] button {{padding-inline:5px;min-width:0;font-size:11px;}}
    }}
    @media(max-width:1000px){{.cw-board-tiles{{grid-template-columns:repeat(2,minmax(0,1fr));}}.cw-board-top{{flex-wrap:wrap;}}}}
    @media(max-width:600px){{.cw-board-title{{font-size:21px;}}.cw-board-title span{{display:block;margin:4px 0 0;}}.cw-board-tiles strong{{font-size:21px;}}.cw-context-strip{{gap:7px 14px;}}}}
    @media(max-width:700px){{.cw-hero{{padding:8px 0;}}.cw-hero h1{{font-size:27px;}}.cw-hero p{{font-size:13px;}}.cw-answer{{padding:20px;}}}}
    /* The general dashboard stacks 310px columns. A chat workspace needs its
       navigation, three KPIs and composer together at a narrow viewport. */
    @media(max-width:1000px){{
      body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{padding-left:12px!important;padding-right:12px!important;}}
      body:has(.st-key-cw_shell) [data-testid="stHorizontalBlock"] {{flex-wrap:nowrap!important;gap:6px!important;}}
      body:has(.st-key-cw_shell) [data-testid="stColumn"] {{min-width:0!important;flex:1 1 0!important;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stColumn"]:nth-child(1) {{flex:.8 1 0!important;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stColumn"]:nth-child(2) {{flex:2.2 1 0!important;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stColumn"]:nth-child(3) {{flex:.6 1 0!important;}}
      body:has(.st-key-cw_shell) .app-wordmark {{font-size:18px!important;}}
      body:has(.st-key-cw_shell) .app-tagline {{display:none;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation p {{font-size:11px;white-space:nowrap;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stRadioGroup"] {{flex-wrap:nowrap!important;gap:4px!important;}}
      .st-key-cw_toolbar [data-testid="stColumn"]:has(.cw-intro) {{display:none;}}
      .st-key-cw_toolbar button {{min-height:32px;font-size:12px;}}
      .st-key-cw_shell [role="radiogroup"][aria-label="작업공간"] {{display:flex;flex-wrap:nowrap!important;width:100%;gap:0;}}
      .st-key-cw_shell [role="radiogroup"][aria-label="작업공간"]>button {{min-width:0;flex:1 1 0;padding:4px 3px;}}
      .st-key-cw_shell [role="radiogroup"][aria-label="작업공간"] p {{font-size:11px;white-space:nowrap;}}
      .st-key-cw_shell h3 {{font-size:17px;line-height:1.25;padding:0;}}
      .st-key-cw_shell [data-testid="stCaptionContainer"] p {{font-size:11px;line-height:1.35;}}
      .st-key-cw_shell [data-testid="stMetric"] {{padding:6px 8px!important;min-height:68px;}}
      .st-key-cw_shell [data-testid="stMetricLabel"] p {{font-size:11px;line-height:1.25;}}
      .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:20px!important;line-height:1.4;}}
      .st-key-cw_shell [role="tablist"] {{gap:4px!important;}}
      .st-key-cw_shell [role="tab"] {{padding:3px;min-width:0;}}
      .st-key-cw_shell [role="tab"] p {{font-size:11px;white-space:nowrap;}}
      .st-key-cw_exports [data-testid="stColumn"]:has(.st-key-cw_to_conditions),
      .st-key-cw_exports [data-testid="stColumn"]:has(.st-key-cw_to_chat) {{display:none;}}
      .st-key-cw_exports button {{font-size:12px;padding:4px 6px!important;}}
      [data-testid="stBottom"]>div {{padding:4px 12px 6px;}}
      [data-testid="stBottom"] [data-testid="stChatInput"] {{min-height:52px;}}
      [data-testid="stBottom"] textarea {{font-size:13px!important;line-height:1.5!important;}}
      .cw-hero h1 {{font-size:22px;line-height:1.3;}}
    }}
    </style>''',unsafe_allow_html=True)
