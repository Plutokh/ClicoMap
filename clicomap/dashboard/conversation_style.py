"""Scoped visual language for the conversation workspace."""
import streamlit as st
from .theme import palette,is_dark


def inject():
    p=palette()
    dark=is_dark()
    paper, rail, ink, rule, accent, soft = (
        ('#151618','#1c1d20','#f2f3f5','#393b41','#a9c0ff','#242e49') if dark else
        ('#ffffff','#f7f8fa','#17181a','#e0e2e7','#2655b7','#edf2ff')
    )
    st.markdown(f'''<style>
    body:has(.st-key-cw_shell) {{
      --cw-paper:{paper};--cw-rail:{rail};--cw-ink:{ink};--cw-rule:{rule};--cw-accent:{accent};--cw-soft:{soft};
      --cw-muted:{p['text_muted']};--cw-primary-text:{paper};--cw-radius:6px;--cw-rail-width:208px;
      --cw-font:Inter,"Segoe UI","Malgun Gothic","Apple SD Gothic Neo",sans-serif;
    }}
    body:has(.st-key-cw_shell) .stApp {{background:var(--cw-paper);font-family:var(--cw-font);}}
    body:has(.st-key-cw_shell) :is([data-testid="stHeader"],[data-testid="stAppDeployButton"]) {{display:none;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{max-width:1512px;padding:0 0 8px!important;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"] {{gap:0;}}
    .st-key-cw_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sidebar) {{
      display:grid;grid-template-columns:var(--cw-rail-width) minmax(0,1fr);gap:0!important;align-items:stretch;
    }}
    .st-key-cw_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sidebar)>[data-testid="stColumn"] {{width:100%!important;min-width:0!important;}}
    .st-key-cw_sidebar {{background:var(--cw-rail);border-inline-end:1px solid var(--cw-rule);min-height:calc(100dvh - 92px);padding:20px 12px 16px;}}
    .st-key-cw_shell:has(.st-key-cw_start) .st-key-cw_sidebar {{min-height:calc(100dvh - 12px);}}
    .cw-brand {{display:grid;gap:2px;padding:0 7px 12px;}}
    .cw-brand strong {{color:var(--cw-ink);font-weight:720;font-size:20px;letter-spacing:-.045em;line-height:1.2;}}
    .cw-brand span,.cw-rail-label {{color:var(--cw-muted);font-size:12px;}}
    .cw-rail-label {{font-weight:650;padding:0 8px 2px;}}
    .st-key-cw_main {{padding:18px 24px 6px;min-width:0;}}
    .cw-page-heading {{padding-bottom:11px;border-bottom:1px solid var(--cw-rule);}}
    .cw-page-path {{font-size:12px;color:var(--cw-muted);line-height:1.35;}}
    .cw-page-path span {{margin-inline:5px;color:var(--cw-muted);}}
    .cw-page-heading h1 {{font-size:clamp(20px,2.35vw,30px)!important;line-height:1.27!important;letter-spacing:-.035em;
      margin:5px 0 0!important;padding:0!important;color:var(--cw-ink)!important;font-weight:700;}}
    .cw-page-heading h1:focus {{outline:none;}}
    .st-key-cw_sidebar [data-testid="stVerticalBlock"] {{gap:3px;}}
    .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar,.st-key-cw_recent) {{padding-top:8px;border-top:1px solid var(--cw-rule);}}
    .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar,.st-key-cw_recent) button {{justify-content:space-between;text-align:left;}}
    .st-key-cw_sidebar button [data-testid="stMarkdownContainer"] {{min-width:0;}}
    .st-key-cw_sidebar button p {{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}}
    .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_recent) button p {{text-align:left!important;}}
    .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_recent) [data-testid="stButton"] button>div {{justify-content:flex-start;}}
    .st-key-cw_sidebar :is(.st-key-cw_toolbar,.st-key-cw_mode_nav) [data-testid="stPopover"] button {{background:transparent;border-color:transparent;}}
    .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar,.st-key-cw_recent) button:hover {{background:var(--cw-soft);}}
    .st-key-cw_mode_nav button[kind="primary"] {{background:var(--cw-paper);color:var(--cw-ink);border:1px solid var(--cw-rule);}}
    .st-key-cw_mode_nav button[kind="primary"] p {{color:var(--cw-ink)!important;font-weight:650;}}
    .st-key-cw_rail_new {{padding-bottom:8px;}}
    .st-key-cw_rail_new button[kind="primary"] {{background:var(--cw-ink);border-color:var(--cw-ink);color:var(--cw-primary-text);}}
    .st-key-cw_rail_new button[kind="primary"] :is(p,span) {{color:var(--cw-primary-text)!important;}}
    .st-key-cw_shell [data-testid="stVerticalBlock"] {{gap:8px;}}
    .st-key-cw_shell :is(button,[data-testid="stExpander"],details,summary,[data-testid="stDataFrame"]) {{border-radius:var(--cw-radius);box-shadow:none;}}
    .st-key-cw_shell :is([data-testid="stButton"],[data-testid="stDownloadButton"],[data-testid="stPopover"]) button {{min-height:34px;padding:4px 9px;}}
    .st-key-cw_shell [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-cw_shell [data-testid="stVerticalBlockBorderWrapper"]>div {{border-radius:var(--cw-radius);box-shadow:none;}}
    .st-key-cw_shell [role="tab"] {{padding:4px 2px;min-height:32px;}}
    .st-key-cw_shell h3 {{font-size:18px!important;padding:0;color:var(--cw-ink)!important;}}
    .st-key-cw_shell [data-testid="stMetric"] {{padding:8px 12px!important;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:24px!important;}}
    .st-key-cw_shell [data-testid="stMetricValue"],.cw-result-trace,.cw-sector-copy {{font-variant-numeric:tabular-nums;}}
    body:has(.st-key-cw_shell) [data-testid="stBottom"] {{background:var(--cw-paper);border-top:1px solid var(--cw-rule);}}
    body:has(.st-key-cw_shell) [data-testid="stBottom"]>div {{max-width:1512px;margin:auto;padding:8px 24px 10px calc(var(--cw-rail-width) + 24px);}}
    body:has(.st-key-cw_shell) [data-testid="stBottomBlockContainer"] {{padding:0!important;}}
    body:has(.st-key-cw_shell) [data-testid="stChatInput"] {{border:1px solid var(--cw-rule);border-radius:var(--cw-radius);background:var(--cw-paper);min-height:46px;box-shadow:none;}}
    body:has(.st-key-cw_shell) [data-testid="stChatInput"]:focus-within {{border-color:var(--cw-accent);outline:2px solid var(--cw-accent);outline-offset:1px;}}
    body:has(.st-key-cw_shell) [data-testid="stChatInput"] textarea {{font-family:var(--cw-font);font-size:14px!important;line-height:1.6!important;}}
    body:has(.st-key-cw_shell) button[data-testid="stChatInputSubmitButton"]:not(:disabled) {{background:var(--cw-ink);color:var(--cw-primary-text);}}
    [data-testid="stElementContainer"]:has(iframe[title*="clicomap_history_profile"]) {{display:none;}}
    .st-key-cw_start {{max-width:850px;}}
    .cw-start-hint {{color:var(--cw-muted)!important;font-size:14px;margin:0;}}
    .st-key-cw_start [data-testid="stChatInput"] {{min-height:58px!important;}}
    .cw-section-title {{font-size:14px!important;font-weight:650;color:var(--cw-ink)!important;padding:0;line-height:1.45;}}
    .st-key-cw_result_body :is(h2,h3)[tabindex="-1"]:focus {{outline:none;}}
    .cw-facts {{display:grid;grid-template-columns:2fr 1.15fr 1fr;gap:0;margin:2px 0 8px;padding:0;border-block:1px solid var(--cw-rule);background:var(--cw-rail);}}
    .cw-facts>div {{padding:8px 12px;min-width:0;border-inline-end:1px solid var(--cw-rule);}}
    .cw-facts>div:last-child {{border-inline-end:0;}}
    .cw-facts dt {{color:{p['text_muted']};font-size:12px;}}
    .cw-facts dd {{margin:3px 0 0;color:var(--cw-ink);font-size:14px;font-weight:650;font-variant-numeric:tabular-nums;}}
    .cw-comparison {{width:100%;border-collapse:collapse;font-size:14px;line-height:1.45;font-variant-numeric:tabular-nums;}}
    .cw-comparison th,.cw-comparison td {{text-align:right;border-bottom:1px solid var(--cw-rule);padding:10px 12px;}}
    .cw-comparison thead {{background:var(--cw-rail);}}
    .cw-comparison thead th {{font-size:12px;color:var(--cw-ink);}}
    .cw-comparison th:first-child {{text-align:left;}}
    .cw-comparison td {{white-space:nowrap;}}
    .cw-answer {{border-block:1px solid var(--cw-rule);padding:16px 0;margin:4px 0 12px;}}
    .cw-answer h2 {{font-size:25px;letter-spacing:-.04em;margin:0 0 12px;}}
    .cw-answer p {{line-height:1.8;color:{p['text']};margin:0;}}
    .cw-basis {{font-size:12px;font-weight:650;color:var(--cw-accent);display:inline-block;margin-bottom:7px;}}
    .st-key-cw_shell [data-testid="stMetric"] {{background:var(--cw-rail);border:0;border-top:1px solid var(--cw-rule);border-radius:0;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:29px;letter-spacing:-.04em;}}
    .st-key-cw_chat_feed {{height:clamp(165px,41dvh,490px)!important;}}
    .st-key-cw_chat_feed [data-testid="stChatMessage"] {{border:0;border-bottom:1px solid var(--cw-rule);border-radius:0;background:transparent;padding:10px 12px;}}
    .st-key-cw_chat_feed [data-testid^="stChatMessageAvatar"] {{display:none;}}
    .cw-message-label {{font-size:12px;font-weight:700;color:var(--cw-accent);}}
    .st-key-cw_welcome {{margin-top:12px;}}
    .st-key-cw_welcome [data-testid="stVerticalBlock"] {{gap:0;}}
    .st-key-cw_welcome [data-testid="stSegmentedControl"] {{padding:6px 0 9px;border-bottom:1px solid var(--cw-rule);}}
    .st-key-cw_welcome [data-testid="stButton"] button {{min-height:42px;text-align:left;justify-content:space-between;padding:6px 8px;background:transparent;border:0;border-bottom:1px solid var(--cw-rule);border-radius:0;}}
    .st-key-cw_welcome [data-testid="stButton"] button>div {{flex:1;justify-content:flex-start;}}
    .st-key-cw_welcome [data-testid="stButton"] :is([data-testid="stMarkdownContainer"],p) {{flex:1;min-width:0;text-align:left!important;}}
    .st-key-cw_welcome [data-testid="stButton"] button::after {{content:"›" / "";color:var(--cw-muted);flex:none;}}
    .st-key-cw_welcome [data-testid="stButton"] button:hover {{background:var(--cw-rail);}}
    .st-key-cw_choices button {{font-size:13px;}}
    .st-key-cw_conversation_panes .st-key-cw_chat_feed {{height:clamp(205px,51dvh,510px)!important;}}
    .st-key-cw_context_rail {{max-height:clamp(170px,51dvh,510px);overflow:auto;border-radius:0!important;}}
    .cw-review-facts {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:0;}}
    .cw-review-facts dt,.cw-result-trace span {{font-size:11px;color:var(--cw-muted);}}
    .cw-review-facts dd {{margin:0;font-size:13px;font-weight:600;overflow-wrap:anywhere;}}
    .cw-result-trace {{list-style:none!important;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;
      padding:0!important;margin:0!important;border-block:1px solid var(--cw-rule);}}
    .cw-result-trace li {{padding:8px 10px;margin:0!important;background:var(--cw-rail);min-width:0;}}
    .cw-result-trace li+li {{border-inline-start:1px solid var(--cw-rule);}}
    .cw-result-trace span,.cw-result-trace strong {{display:block;line-height:1.4;}}
    .cw-result-trace strong {{font-size:12px;color:var(--cw-ink);font-weight:620;overflow-wrap:anywhere;
      display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;}}
    .st-key-cw_welcome [role="radio"] p {{font-size:12px;white-space:nowrap;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector {{position:relative;min-width:0;border-top:1px solid var(--cw-rule);padding:5px 0;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stVerticalBlock"] {{gap:6px;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector .st-key-cw_sector_open_result {{position:absolute;top:2px;right:0;z-index:2;width:max-content;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector h3 {{padding-right:82px!important;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stColumn"]:has(.st-key-cw_to_conditions),
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stColumn"]:has(.st-key-cw_to_chat) {{display:none;}}
    .st-key-cw_sectors {{border:1px solid var(--cw-rule);border-radius:var(--cw-radius);gap:0!important;overflow:hidden;}}
    .cw-sector-heading {{margin:0!important;padding:9px 11px;background:var(--cw-rail);}}
    .st-key-cw_sectors [class*="st-key-cw_sector_"]:has(.cw-sector-copy) {{position:relative;border-top:1px solid var(--cw-rule);gap:0!important;}}
    .st-key-cw_sectors [data-testid="stElementContainer"][class*="st-key-cw_sector_open_"] {{position:absolute!important;inset:0;z-index:2;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] :is([data-testid="stButton"],button) {{height:100%;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button {{border:0;background:transparent!important;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button p {{opacity:0;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button:focus-visible {{outline:2px solid var(--cw-accent)!important;outline-offset:-2px;}}
    .cw-sector-copy {{min-height:66px;padding:8px 23px 8px 11px;position:relative;display:grid;align-content:center;gap:3px;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_"]:has(button:hover) .cw-sector-copy {{background:var(--cw-rail);}}
    .cw-sector-copy span,.cw-sector-copy small {{color:var(--cw-muted);font-size:11px;line-height:1.25;}}
    .cw-sector-copy strong {{font-size:13px;line-height:1.3;color:var(--cw-ink);font-weight:650;}}
    .cw-sector-copy .cw-sector-arrow {{position:absolute;right:9px;top:calc(50% - 9px);font-size:17px;}}
    @media(max-height:800px) and (min-width:761px){{
      .st-key-cw_result_body [data-testid="stLayoutWrapper"]:has(> [class*="st-key-cw_compact_panel_"]),
      .st-key-cw_result_body [class*="st-key-cw_compact_panel_"] {{height:153px!important;max-height:153px!important;min-height:0!important;}}
      .st-key-cw_analysis_split .st-key-cw_primary_sector {{max-height:calc(100dvh - 258px);overflow-y:auto;overscroll-behavior:contain;}}
    }}
    .cw-board-top {{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:8px 0 12px;}}
    .cw-board-kicker {{font-size:10px;font-weight:700;letter-spacing:.12em;color:{p['accent']};}}
    .cw-board-title {{font-size:23px;line-height:1.35;font-weight:650;letter-spacing:-.04em;margin-top:3px;}}
    .cw-board-title span {{font-size:16px;color:{p['text_muted']};font-weight:400;margin-left:10px;}}
    .cw-record {{font:11px ui-monospace,monospace;color:{p['text_faint']};white-space:nowrap;}}
    .cw-context-strip {{display:flex;flex-wrap:wrap;gap:8px 24px;padding:9px 12px;border-block:1px solid var(--cw-rule);background:var(--cw-rail);font-size:12px;color:{p['text_muted']};}}
    .cw-context-strip b {{margin-left:8px;color:{p['text']};font-weight:600;font-variant-numeric:tabular-nums;}}
    .cw-decision {{padding:10px 15px;border-left:3px solid {p['accent']};background:{soft};margin:9px 0;}}
    .cw-decision-label {{font-size:10px;font-weight:700;color:{p['accent']};margin-bottom:5px;}}
    .cw-assumption-tag {{display:inline-block;margin-left:10px;padding:2px 6px;border:1px solid {p['border']};color:{p['text_muted']};background:{p['surface']};font-weight:500;}}
    .cw-decision strong {{font-size:19px;letter-spacing:-.03em;}}
    .cw-decision p {{font-size:11px;line-height:1.7;color:{p['text_muted']};margin:6px 0 0!important;}}
    .cw-board-tiles {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;margin:0 0 12px;border-block:1px solid var(--cw-rule);}}
    .cw-board-tiles>div {{border-inline-end:1px solid var(--cw-rule);padding:9px 13px;min-width:0;}}
    .cw-board-tiles>div:last-child {{border-inline-end:0;}}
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
    :is(.st-key-cw_compact_result_summary,.st-key-cw_compact_summary) [data-testid="stHorizontalBlock"] {{gap:0!important;border-block:1px solid var(--cw-rule);background:var(--cw-rail);}}
    :is(.st-key-cw_compact_result_summary,.st-key-cw_compact_summary) [data-testid="stColumn"]+[data-testid="stColumn"] {{border-inline-start:1px solid var(--cw-rule);}}
    :is(.st-key-cw_compact_result_summary,.st-key-cw_compact_summary) [data-testid="stMetric"] {{padding:6px 10px!important;border:0;}}
    .cw-policy-flow {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));list-style:none;padding:0!important;margin:0!important;border-block:1px solid var(--cw-rule);background:var(--cw-rail);}}
    .cw-policy-flow li {{min-width:0;margin:0!important;padding:6px 12px;position:relative;overflow-wrap:anywhere;}}
    .cw-policy-flow li+li {{border-inline-start:1px solid var(--cw-rule);}}
    .cw-policy-flow li+li::before {{content:'›';position:absolute;left:-5px;top:calc(50% - 10px);background:var(--cw-rail);color:{p['accent']};}}
    .cw-policy-flow span {{display:block;font-size:11px;color:{p['text_muted']};}}
    .cw-policy-flow strong {{display:block;font-size:14px;color:{p['text']};font-variant-numeric:tabular-nums;}}
    [class*="st-key-cw_compact_panel_"] {{overflow-x:hidden!important;}}
    [class*="st-key-cw_compact_panel_"]>[data-testid="stElementContainer"]:has([data-testid="stDataFrame"]) {{overflow:hidden;}}
    [data-testid="stElementContainer"]:has(.cw-tradeoff-mobile) {{display:none;}}
    @media(max-width:600px){{
      [class*="st-key-cw_compact_panel_"] [role="radiogroup"] {{flex-wrap:wrap;}}
      [class*="st-key-cw_compact_panel_"] [role="radio"] p {{font-size:11px;}}
      body:has(.st-key-cw_shell) .st-key-cw_process_toolbar [data-testid="stHorizontalBlock"] {{flex-wrap:wrap!important;}}
      body:has(.st-key-cw_shell) .st-key-cw_process_toolbar [data-testid="stColumn"]:first-child {{flex:1 1 100%!important;}}
      .cw-policy-flow li {{padding:5px 8px;}}
      .cw-policy-flow strong {{font-size:12px;}}
      .st-key-cw_operation_controls [data-testid="stColumn"]:first-child {{flex:1 1 auto!important;}}
      .st-key-cw_operation_controls [data-testid="stColumn"]:last-child {{flex:0 0 auto!important;}}
      .st-key-cw_operation_controls [role="radio"] {{padding-inline:4px;}}
      .st-key-cw_operation_controls [role="radio"] p {{font-size:11px;}}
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
    @media(max-width:1050px){{
      body:has(.st-key-cw_shell){{--cw-rail-width:176px;}}
      .st-key-cw_main {{padding-inline:16px;}}
      body:has(.st-key-cw_shell) [data-testid="stBottom"]>div {{padding-inline:calc(var(--cw-rail-width) + 16px) 16px;}}
      .st-key-cw_shell [data-testid="stHorizontalBlock"] {{flex-wrap:nowrap!important;gap:6px!important;}}
      .st-key-cw_shell [data-testid="stColumn"] {{min-width:0!important;}}
      .st-key-cw_shell [role="tablist"] {{gap:9px!important;overflow-x:auto;}}
      .st-key-cw_shell [role="tab"] {{white-space:nowrap;}}
      .st-key-cw_shell [data-testid="stMetricLabel"] p {{font-size:11px;line-height:1.3;}}
      .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:20px!important;}}
    }}
    @media(max-width:760px){{
      .st-key-cw_shell [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sidebar) {{grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_shell .st-key-cw_sidebar,.st-key-cw_shell:has(.st-key-cw_start) .st-key-cw_sidebar {{min-height:auto;padding:9px 12px;border-inline-end:0;border-bottom:1px solid var(--cw-rule);}}
      .st-key-cw_sidebar.stVerticalBlock {{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:4px 8px!important;}}
      .cw-brand {{padding:2px 0;}}
      .cw-brand strong {{font-size:17px;}}
      .cw-brand span,.st-key-cw_recent {{display:none;}}
      .st-key-cw_rail_new {{padding:0;}}
      .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar) {{display:flex;flex-direction:row;gap:2px!important;padding:3px 0 0;}}
      .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar) button {{padding-inline:5px;}}
      .st-key-cw_sidebar button p {{font-size:11px;}}
      .st-key-cw_main {{padding:10px 12px 5px;}}
      body:has(.st-key-cw_shell) [data-testid="stBottom"]>div {{padding:6px 12px 8px;}}
      .cw-page-heading {{padding-bottom:8px;}}
      .st-key-cw_conversation_panes [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_chat_feed),
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sectors) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_conversation_panes [data-testid="stColumn"],
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sectors)>[data-testid="stColumn"] {{width:100%!important;}}
      .st-key-cw_conversation_panes .st-key-cw_chat_feed {{height:clamp(165px,33dvh,270px)!important;}}
      .st-key-cw_context_rail {{max-height:155px;}}
      .cw-result-trace {{grid-template-columns:repeat(2,minmax(0,1fr));}}
      .cw-result-trace li:nth-child(n+3) {{border-top:1px solid var(--cw-rule);}}
      .cw-result-trace li:nth-child(3) {{border-inline-start:0;}}
      .st-key-cw_sectors {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));}}
      .st-key-cw_sectors>[data-testid="stElementContainer"]:has(.cw-sector-heading) {{grid-column:1/-1;}}
      .st-key-cw_sectors [class*="st-key-cw_sector_"]:has(.cw-sector-copy):nth-child(odd) {{border-inline-start:1px solid var(--cw-rule);}}
      .st-key-cw_analysis_split .st-key-cw_primary_sector :is([role="tablist"],[role="tabpanel"]) {{display:none!important;}}
      .cw-sector-copy {{min-height:54px;padding-block:5px;gap:2px;}}
      .cw-sector-copy strong {{font-size:12px;}}
      .st-key-cw_exports [data-testid="stColumn"]:has(.st-key-cw_to_conditions),
      .st-key-cw_exports [data-testid="stColumn"]:has(.st-key-cw_to_chat) {{display:none;}}
      .st-key-cw_exports button {{font-size:12px;padding-inline:4px!important;}}
      .st-key-cw_welcome [data-testid="stButton"] button p {{font-size:13px;line-height:1.35;}}
    }}
    @media(max-width:420px){{
      .st-key-cw_sidebar :is(.st-key-cw_mode_nav,.st-key-cw_toolbar) button {{padding-inline:3px;}}
      .cw-sector-copy small {{font-size:10px;}}
      .cw-facts>div,.cw-comparison :is(th,td) {{padding:6px;}}
    }}
    </style>''',unsafe_allow_html=True)
