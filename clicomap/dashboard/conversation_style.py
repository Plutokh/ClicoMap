"""Scoped visual language for the conversation workspace."""
import streamlit as st
from .theme import palette,is_dark


def inject():
    p=palette()
    dark=is_dark()
    paper, rail, ink, rule, accent, soft = (
        ('#151d1a','#1d2924','#edf2ec','#35463d','#96d2b5','#20382e') if dark else
        ('#fcfcf9','#f0f3ee','#202c26','#d5ddd5','#235c45','#e8f0e9')
    )
    st.markdown(f'''<style>
    [data-testid="stAppDeployButton"] {{display:none;}}
    body:has(.st-key-cw_shell) {{
      --cw-paper:{paper};--cw-rail:{rail};--cw-ink:{ink};--cw-rule:{rule};--cw-accent:{accent};--cw-soft:{soft};
      --cw-control-height:38px;
    }}
    body:has(.st-key-cw_shell) .stApp {{background:var(--cw-paper);}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{max-width:1296px;padding:14px 24px 8px!important;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"] {{gap:.25rem;}}
    body:has(.st-key-cw_shell) [data-testid="stHeader"] {{display:none;}}
    body:has(.st-key-cw_shell) [data-testid="stBottom"] {{background:var(--cw-paper);border-top:1px solid var(--cw-rule);}}
    [data-testid="stBottom"]>div {{max-width:1296px;margin:auto;padding:9px 24px 10px;}}
    [data-testid="stBottomBlockContainer"] {{padding:0!important;}}
    [data-testid="stBottom"] [data-testid="stChatInput"] {{border:1px solid var(--cw-rule);border-radius:6px;background:{p['surface']};min-height:48px;box-shadow:none;}}
    [data-testid="stBottom"] [data-testid="stChatInput"]:focus-within {{border-color:var(--cw-accent);outline:2px solid var(--cw-accent);outline-offset:1px;}}
    [data-testid="stBottom"] textarea {{font-size:15px!important;line-height:1.6!important;}}
    [data-testid="stBottom"] button[data-testid="stChatInputSubmitButton"]:not(:disabled) {{background:var(--cw-soft);color:var(--cw-accent);}}
    body:has(.st-key-cw_shell) .st-key-app_navigation hr {{border-color:var(--cw-rule)!important;margin:8px 0 0!important;}}
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stHorizontalBlock"]:has(.app-brand)>[data-testid="stColumn"]:last-child {{
      flex:0 0 84px!important;width:84px!important;min-width:0!important;
    }}
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stMarkdownContainer"]:has(>.app-brand) {{
      margin-block-end:0!important;
    }}
    body:has(.st-key-cw_shell) .app-brand {{display:flex;gap:10px;align-items:center;}}
    body:has(.st-key-cw_shell) .app-mark {{position:relative;display:block;width:27px;height:27px;flex:none;background:var(--cw-accent);border-radius:3px;}}
    body:has(.st-key-cw_shell) .app-mark::before {{content:"";position:absolute;inset:7px;border:2px solid var(--cw-paper);border-right-color:transparent;border-radius:50%;}}
    body:has(.st-key-cw_shell) .app-wordmark {{color:var(--cw-ink)!important;line-height:1.15;}}
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stRadioGroup"] {{gap:14px;}}
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stRadioGroup"] label {{position:relative;margin:0;cursor:pointer;}}
    body:has(.st-key-cw_shell) .st-key-app_navigation label>span:has(>input[type="radio"]) {{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);}}
    body:has(.st-key-cw_shell) .st-key-app_navigation label:has(input:checked) p {{font-weight:700;color:var(--cw-accent)!important;}}
    body:has(.st-key-cw_shell) .st-key-app_navigation label:focus-within {{outline:2px solid var(--cw-accent);outline-offset:3px;}}
    .st-key-cw_shell {{padding-bottom:8px;}}
    .st-key-cw_shell [data-testid="stVerticalBlock"] {{gap:.55rem;}}
    .st-key-cw_workbench {{border-bottom:1px solid var(--cw-rule);padding-block:5px;}}
    .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar) {{
      display:grid;grid-template-columns:minmax(0,1fr) 324px;align-items:center;gap:12px!important;
    }}
    .st-key-cw_toolbar [data-testid="stHorizontalBlock"] {{
      display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:center;gap:8px!important;
    }}
    .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar)>[data-testid="stColumn"],
    .st-key-cw_toolbar [data-testid="stHorizontalBlock"]>[data-testid="stColumn"] {{width:auto!important;min-width:0!important;}}
    .st-key-cw_shell button {{border-radius:5px;}}
    .st-key-cw_shell [data-testid="stButton"] button,.st-key-cw_shell [data-testid="stDownloadButton"] button {{min-height:34px;padding:4px 10px;}}
    .st-key-cw_shell button [data-testid="stMarkdownContainer"] p,
    body:has(.st-key-cw_shell) .st-key-app_navigation button [data-testid="stMarkdownContainer"] p {{
      display:block;margin-block:0;
    }}
    .st-key-cw_toolbar :is([data-testid="stPopoverButton"],.st-key-cw_new button),
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stPopoverButton"] {{
      min-width:0;height:var(--cw-control-height);min-height:var(--cw-control-height);
      align-items:center;justify-content:center;gap:6px;padding:0 9px;box-sizing:border-box;
      border-color:var(--cw-rule);border-radius:6px;white-space:nowrap;
    }}
    .st-key-cw_toolbar :is([data-testid="stPopoverButton"],.st-key-cw_new button) p,
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stPopoverButton"] p {{
      font-size:13px;line-height:1.25;font-weight:600;white-space:nowrap;
    }}
    .st-key-cw_toolbar .st-key-cw_new button {{background:var(--cw-soft);}}
    .st-key-cw_toolbar .st-key-cw_new button p,.st-key-cw_toolbar .st-key-cw_new button span {{color:var(--cw-accent);}}
    .st-key-cw_toolbar .st-key-cw_new button:hover {{border-color:var(--cw-accent);}}
    .st-key-cw_mode_nav :is([data-testid="stButton"] button,[data-testid="stPopoverButton"]),
    .st-key-cw_exports :is([data-testid="stButton"] button,[data-testid="stDownloadButton"] button,[data-testid="stPopoverButton"]) {{
      min-height:36px;height:36px;align-items:center;justify-content:center;white-space:nowrap;
    }}
    .st-key-cw_workbench button:focus-visible,.st-key-cw_exports button:focus-visible {{
      outline:2px solid var(--cw-accent);outline-offset:2px;
    }}
    .st-key-cw_view [role="radiogroup"] {{gap:5px;}}
    .st-key-cw_view [role="radio"] {{min-height:42px;background:transparent!important;border:0!important;border-bottom:2px solid transparent!important;border-radius:0!important;box-shadow:none!important;padding:5px 9px;white-space:nowrap;}}
    .st-key-cw_view [role="radio"] p {{color:{p['text_muted']};font-size:13px;}}
    .st-key-cw_view [role="radio"][aria-checked="true"] {{border-bottom-color:var(--cw-accent)!important;}}
    .st-key-cw_view [role="radio"][aria-checked="true"] p {{font-weight:700;color:var(--cw-accent)!important;}}
    .st-key-cw_view [role="radio"]:hover {{background:var(--cw-rail)!important;}}
    .st-key-cw_view [role="radio"]:focus-visible {{outline:2px solid var(--cw-accent)!important;outline-offset:-3px;}}
    .st-key-cw_shell [role="tab"] {{padding-top:4px;padding-bottom:4px;min-height:30px;}}
    .st-key-cw_shell h3 {{font-size:20px!important;padding:.15rem 0;color:var(--cw-ink)!important;}}
    .st-key-cw_shell [data-testid="stMetric"] {{padding:8px 12px!important;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:24px!important;}}
    [data-testid="stElementContainer"]:has(iframe[title*="clicomap_history_profile"]) {{display:none;}}
    .st-key-cw_start {{padding:24px 0 18px;border-bottom:1px solid var(--cw-rule);}}
    .cw-kicker {{font-size:13px;font-weight:700;color:var(--cw-accent);margin-bottom:9px;}}
    .cw-hero {{text-align:left;max-width:460px;padding:4px 0 10px;}}
    .cw-hero h1 {{font-size:clamp(26px,3.35vw,43px)!important;line-height:1.28!important;letter-spacing:-.05em;font-weight:740;color:var(--cw-ink)!important;margin:0 0 10px!important;padding:0!important;}}
    .cw-hero p {{font-size:15px;line-height:1.65;color:{p['text_muted']};margin:0;max-width:365px;}}
    .cw-section-title {{font-size:14px!important;font-weight:700;color:var(--cw-ink)!important;padding:0;}}
    .cw-status {{display:inline-flex;align-items:center;gap:7px;padding:5px 11px;border-radius:30px;background:{soft};font-size:11px;color:{p['text']};}}
    .cw-dot {{width:6px;height:6px;background:{p['accent']};border-radius:100%;display:inline-block;}}
    .st-key-cw_result_body {{padding-top:8px;}}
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
    .st-key-cw_welcome [data-testid="stVerticalBlock"] {{gap:0;}}
    .st-key-cw_welcome [data-testid="stButton"] button {{min-height:42px;text-align:left;justify-content:space-between;padding:6px 8px;background:transparent;border:0;border-bottom:1px solid var(--cw-rule);border-radius:0;}}
    .st-key-cw_welcome [data-testid="stButton"] button>div:first-child {{flex:1;min-width:0;justify-content:flex-start;}}
    .st-key-cw_welcome [data-testid="stButton"] [data-testid="stMarkdownContainer"] {{flex:1;}}
    .st-key-cw_welcome [data-testid="stButton"] button p {{text-align:left;}}
    .st-key-cw_welcome [data-testid="stButton"] button::after {{content:"↗" / "";color:var(--cw-accent);flex:none;}}
    .st-key-cw_welcome [data-testid="stButton"] button:hover {{background:var(--cw-rail);}}
    .st-key-cw_choices [data-testid="stButton"] button {{border-radius:4px;font-size:13px;}}
    .st-key-cw_shell [data-testid="stSegmentedControl"] {{margin:4px 0;}}
    .st-key-cw_conversation_panes {{padding-top:8px;}}
    .st-key-cw_conversation_panes .st-key-cw_chat_feed {{height:clamp(205px,48dvh,475px)!important;}}
    .st-key-cw_context_rail {{max-height:clamp(170px,48dvh,475px);overflow:auto;}}
    .cw-review-facts {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:0;}}
    .cw-review-facts dt,.cw-result-trace span {{font-size:11px;color:{p['text_muted']};}}
    .cw-review-facts dd {{margin:0;font-size:13px;font-weight:600;overflow-wrap:anywhere;}}
    .cw-result-trace {{list-style:none!important;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;
      padding:1px!important;margin:0!important;background:var(--cw-rule);border-radius:3px;overflow:hidden;}}
    .cw-result-trace li {{padding:5px 9px;margin:0!important;background:var(--cw-rail);min-width:0;}}
    .cw-result-trace span,.cw-result-trace strong {{display:block;line-height:1.3;}}
    .cw-result-trace strong {{font-size:12px;color:var(--cw-ink);font-variant-numeric:tabular-nums;
      display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere;}}
    .st-key-cw_welcome [role="radio"] p {{font-size:12px;white-space:nowrap;}}
    .cw-location {{font-size:12px;font-weight:600;color:var(--cw-ink);border-inline-start:1px solid var(--cw-rule);padding-inline:10px;white-space:nowrap;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector {{position:relative;border:1px solid var(--cw-rule);border-radius:4px;padding:6px 10px 5px;background:var(--cw-paper);}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stVerticalBlock"] {{gap:.38rem;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector .st-key-cw_sector_open_result {{position:absolute;top:5px;right:8px;z-index:2;width:max-content;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector h3 {{padding-right:78px!important;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stColumn"]:has(.st-key-cw_to_conditions),
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stColumn"]:has(.st-key-cw_to_chat) {{display:none;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_"]:has(.cw-sector-copy) {{position:relative;border:1px solid var(--cw-rule);border-radius:4px;}}
    .st-key-cw_sectors [data-testid="stElementContainer"][class*="st-key-cw_sector_open_"] {{position:absolute!important;inset:0;z-index:2;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] :is([data-testid="stButton"],button) {{height:100%;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button {{height:100%;border:0;background:transparent!important;box-shadow:none!important;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button p {{opacity:0;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_open_"] button:focus-visible {{outline:2px solid var(--cw-accent);outline-offset:-2px;}}
    .cw-sector-copy {{min-height:74px;padding:10px 26px 9px 12px;position:relative;display:grid;align-content:center;gap:4px;}}
    .st-key-cw_sectors [class*="st-key-cw_sector_"]:has(> [class*="st-key-cw_sector_open_"] button:hover) .cw-sector-copy {{background:var(--cw-rail);}}
    .cw-sector-copy span,.cw-sector-copy small {{color:{p['text_muted']};font-size:11px;line-height:1.25;}}
    .cw-sector-copy strong {{font-size:14px;line-height:1.25;color:var(--cw-ink);font-variant-numeric:tabular-nums;}}
    .cw-sector-copy .cw-sector-arrow {{position:absolute;right:10px;top:10px;font-size:14px;color:var(--cw-accent);}}
    @media(max-height:780px) and (min-width:701px){{
      .st-key-cw_result_body [data-testid="stLayoutWrapper"]:has(> [class*="st-key-cw_compact_panel_"]),
      .st-key-cw_result_body [class*="st-key-cw_compact_panel_"] {{height:153px!important;max-height:153px!important;min-height:0!important;}}
      .st-key-cw_analysis_split .st-key-cw_primary_sector {{max-height:calc(100dvh - 281px);overflow-y:auto;overscroll-behavior:contain;}}
      .st-key-cw_result_body [data-testid="stVerticalBlock"] {{gap:.4rem;}}
      .st-key-cw_shell,.st-key-cw_result_body {{padding-bottom:0;}}
    }}
    @media(max-width:700px){{
      .st-key-cw_conversation_panes [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_chat_feed) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_conversation_panes [data-testid="stColumn"] {{width:100%!important;}}
      .st-key-cw_conversation_panes .st-key-cw_chat_feed {{height:clamp(165px,35dvh,270px)!important;}}
      .st-key-cw_context_rail {{max-height:155px;}}
      .cw-result-trace {{grid-template-columns:repeat(2,minmax(0,1fr));}}
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sectors) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_sectors)>[data-testid="stColumn"] {{width:100%!important;}}
      .st-key-cw_sectors {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px!important;}}
      .st-key-cw_analysis_split .st-key-cw_primary_sector :is([role="tablist"],[role="tabpanel"]) {{display:none!important;}}
      .cw-sector-copy {{min-height:56px;padding:6px 20px 6px 8px;gap:2px;}}
      .cw-sector-copy strong {{font-size:12px;}}
      .cw-sector-copy .cw-sector-arrow {{right:6px;top:6px;}}
    }}
    .cw-footnote {{font-size:12px;line-height:1.6;color:{p['text_faint']};margin-top:4px;}}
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
    .st-key-cw_compact_result_summary [data-testid="stMetric"] {{padding:4px 12px!important;}}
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
    /* The general dashboard stacks 310px columns. A chat workspace needs its
       navigation, three KPIs and composer together at a narrow viewport. */
    @media(max-width:1000px){{
      body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{padding-left:12px!important;padding-right:12px!important;}}
      body:has(.st-key-cw_shell) [data-testid="stHorizontalBlock"] {{flex-wrap:nowrap!important;gap:6px!important;}}
      body:has(.st-key-cw_shell) [data-testid="stColumn"] {{min-width:0!important;flex:1 1 0!important;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stColumn"]:first-child {{flex:1 1 auto!important;}}
      body:has(.st-key-cw_shell) .app-wordmark {{font-size:18px!important;}}
      body:has(.st-key-cw_shell) .app-tagline {{display:none;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation p {{font-size:11px;white-space:nowrap;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stRadioGroup"] {{flex-wrap:wrap!important;gap:5px 9px!important;}}
      .st-key-cw_shell h3 {{font-size:18px!important;line-height:1.3;padding:0;}}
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
      [data-testid="stBottom"]>div {{padding:7px 12px 8px;}}
      [data-testid="stBottom"] textarea {{font-size:13px!important;line-height:1.5!important;}}
    }}
    @media(max-width:880px){{
      .st-key-cw_view [role="radiogroup"] {{display:flex;width:100%;gap:0;}}
      .st-key-cw_view [role="radio"] {{flex:1 1 auto;min-width:0;padding:3px 5px;}}
      .st-key-cw_view [role="radio"] p {{font-size:12px;}}
      .st-key-cw_chat_feed {{height:clamp(150px,36dvh,330px)!important;}}
    }}
    @media(max-width:720px){{
      .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar) {{
        grid-template-columns:minmax(0,1fr);gap:7px!important;
      }}
      .st-key-cw_toolbar {{max-width:360px;margin-inline-start:auto;}}
      .st-key-cw_mode_nav [data-testid="stHorizontalBlock"] {{gap:8px!important;flex-wrap:wrap!important;}}
    }}
    @media(max-width:600px){{
      body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{padding-top:9px!important;}}
      body:has(.st-key-cw_shell) .app-brand {{gap:6px;}}
      body:has(.st-key-cw_shell) .app-mark {{width:21px;height:21px;}}
      body:has(.st-key-cw_shell) .app-mark::before {{inset:5px;}}
      body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stPopover"] button {{padding-inline:5px;}}
      .st-key-cw_start {{padding:14px 0 8px;}}
      .st-key-cw_start [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .cw-hero) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_start [data-testid="stColumn"] {{width:100%!important;}}
      .cw-hero {{max-width:100%;padding-bottom:5px;}}
      .cw-hero h1 {{font-size:25px!important;margin-bottom:5px!important;}}
      .cw-hero p {{font-size:13px;}}
      .cw-facts>div {{padding:6px;}}
      .cw-facts dt,.cw-comparison thead th {{font-size:11px;}}
      .cw-facts dd,.cw-comparison {{font-size:12px;}}
      .cw-comparison th,.cw-comparison td {{padding:7px 5px;}}
      .st-key-cw_vote_heading [data-testid="stColumn"]:first-child {{flex:1 1 auto!important;}}
      .st-key-cw_vote_heading [data-testid="stColumn"]:last-child {{flex:0 0 116px!important;}}
      .st-key-cw_welcome [data-testid="stButton"] button p {{font-size:12px;line-height:1.25;}}
    }}
    @media(max-width:430px){{
      body:has(.st-key-cw_shell) .app-mark {{display:none;}}
      .st-key-cw_view [role="radiogroup"] {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));}}
      .st-key-cw_view [role="radio"] {{min-height:34px;}}
    }}
    @media(max-width:500px){{
      .st-key-cw_toolbar {{max-width:none;}}
      .st-key-cw_example_purpose [data-testid="stButtonGroup"] div:has(>button) {{flex-wrap:nowrap!important;gap:0!important;}}
      .st-key-cw_example_purpose [data-testid="stButtonGroup"] button {{flex:1 1 0;min-width:0;min-height:34px;padding-inline:4px;}}
      .st-key-cw_example_purpose [data-testid="stButtonGroup"] button p {{font-size:11px;white-space:nowrap;}}
    }}
    </style>''',unsafe_allow_html=True)
