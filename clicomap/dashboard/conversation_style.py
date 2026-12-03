"""Scoped visual language for the conversation workspace."""
import streamlit as st
from .theme import palette,is_dark


def inject():
    p=palette()
    dark=is_dark()
    rail, ink, rule, accent, soft = (
        ('#202526','#ebefee','#394140','#a1c9bc','#253631') if dark else
        ('#f1f3f2','#202623','#d9dfdc','#285e52','#e8efec')
    )
    st.markdown(f'''<style>
    [data-testid="stAppDeployButton"] {{display:none;}}
    body:has(.st-key-cw_shell) {{
      --cw-paper:{p['bg']};--cw-rail:{rail};--cw-ink:{ink};--cw-rule:{rule};--cw-accent:{accent};--cw-soft:{soft};
      --cw-control-height:38px;
    }}
    body:has(.st-key-cw_shell) .stApp {{background:var(--cw-paper);}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"] {{max-width:1296px;padding:14px 24px 86px!important;}}
    body:has(.st-key-cw_model_implementation) [data-testid="stMainBlockContainer"] {{padding-bottom:8px!important;}}
    body:has(.st-key-cw_shell) [data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"] {{gap:.25rem;}}
    body:has(.st-key-cw_shell) [data-testid="stHeader"] {{display:none;}}
    body:has(.st-key-cw_shell) [data-testid="stBottom"] {{background:var(--cw-paper);border-top:1px solid var(--cw-rule);}}
    .st-key-cw_composer {{position:fixed;bottom:0;left:50%;transform:translateX(-50%);width:min(1296px,100%);
      padding:9px 24px 10px;box-sizing:border-box;z-index:99;background:var(--cw-paper);border-top:1px solid var(--cw-rule);}}
    body:has(.cw-reading-view) .st-key-cw_composer {{display:none;}}
    body:has(.st-key-cw_shell .cw-reading-view) [data-testid="stMainBlockContainer"] {{padding-bottom:20px!important;}}
    .st-key-cw_shell [data-testid="stElementContainer"]:has(.cw-reading-view) {{display:none;}}
    .cw-draft-hint {{margin:0;color:var(--cw-ink);font-size:13px;line-height:1.45;}}
    body:has(.cw-draft-hint) [data-testid="stMainBlockContainer"] {{padding-bottom:126px!important;}}
    body:has(.st-key-cw_composer .cw-guide-step) [data-testid="stMainBlockContainer"] {{padding-bottom:155px!important;}}
    .cw-guide-step {{display:flex;flex-wrap:wrap;align-items:center;column-gap:6px;margin:0!important;
      padding:7px 10px;border-inline-start:3px solid var(--cw-accent);background:var(--cw-soft);
      color:var(--cw-ink);font-size:13px;line-height:1.45;}}
    .cw-guide-step span {{color:var(--cw-accent);font-size:17px;font-weight:700;}}
    [class*="st-key-cw_guide_end_"] button {{font-size:12px;min-height:32px;}}
    .cw-voc-followup {{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:8px;}}
    .cw-voc-followup section {{min-width:0;border:1px solid var(--cw-rule);border-radius:5px;padding:9px 12px;}}
    .cw-voc-followup section:first-child {{border-inline-start:3px solid var(--cw-accent);background:var(--cw-soft);}}
    .cw-voc-followup h3 {{font-size:14px!important;margin:0 0 4px!important;padding:0!important;}}
    .cw-voc-followup :is(dl,p) {{margin:0;font-size:13px;line-height:1.5;}}
    .cw-voc-followup dl>div {{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 8px;overflow-wrap:anywhere;}}
    .cw-voc-followup dt {{font-weight:600;color:{p['text_muted']};}}
    .cw-voc-followup dd {{margin:0;font-variant-numeric:tabular-nums;}}
    body:has(.st-key-cw_model_implementation) :is([data-testid="stBottom"],.st-key-cw_composer) {{display:none;}}
    [data-testid="stBottom"]>div {{max-width:1296px;margin:auto;padding:9px 24px 10px;}}
    [data-testid="stBottomBlockContainer"] {{padding:0!important;}}
    :is([data-testid="stBottom"],.st-key-cw_composer) [data-testid="stChatInput"] {{border:1px solid var(--cw-rule);border-radius:6px;background:{p['surface']};min-height:48px;box-shadow:none;}}
    :is([data-testid="stBottom"],.st-key-cw_composer) [data-testid="stChatInput"]:focus-within {{border-color:var(--cw-accent);outline:2px solid var(--cw-accent);outline-offset:1px;}}
    :is([data-testid="stBottom"],.st-key-cw_composer) textarea {{font-size:15px!important;line-height:1.6!important;}}
    :is([data-testid="stBottom"],.st-key-cw_composer) button[data-testid="stChatInputSubmitButton"]:not(:disabled) {{background:var(--cw-soft);color:var(--cw-accent);}}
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
    .st-key-cw_shell [data-testid="stVerticalBlock"] {{gap:var(--app-stack-gap);}}
    .st-key-cw_shell :is([data-testid="stMarkdownContainer"],[data-testid="stCaptionContainer"]) {{
      min-width:0;margin-block-end:0;overflow-wrap:anywhere;
    }}
    .st-key-cw_shell [data-testid="stCaptionContainer"] p {{margin-block:0;line-height:1.55;}}
    .st-key-cw_shell :is(h2,h3,h4,h5) {{line-height:1.4;word-break:keep-all;overflow-wrap:anywhere;}}
    .st-key-cw_workbench {{border-bottom:1px solid var(--cw-rule);padding-block:5px;}}
    .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar) {{
      display:grid;grid-template-columns:minmax(0,1fr) 324px;align-items:center;gap:12px!important;
    }}
    .st-key-cw_toolbar [data-testid="stHorizontalBlock"] {{
      display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:center;gap:8px!important;
    }}
    .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar)>[data-testid="stColumn"],
    .st-key-cw_toolbar [data-testid="stHorizontalBlock"]>[data-testid="stColumn"] {{width:auto!important;min-width:0!important;}}
    .st-key-cw_shell button {{border-radius:4px;}}
    .st-key-cw_shell [data-testid="stButton"] button,.st-key-cw_shell [data-testid="stDownloadButton"] button {{min-height:34px;padding:4px 10px;}}
    .st-key-cw_shell button [data-testid="stMarkdownContainer"] p,
    body:has(.st-key-cw_shell) .st-key-app_navigation button [data-testid="stMarkdownContainer"] p {{
      display:block;margin-block:0;
    }}
    .st-key-cw_toolbar :is([data-testid="stPopoverButton"],.st-key-cw_new button),
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stPopoverButton"] {{
      min-width:0;height:var(--cw-control-height);min-height:var(--cw-control-height);
      align-items:center;justify-content:center;gap:6px;padding:0 9px;box-sizing:border-box;
      border-color:var(--cw-rule);border-radius:4px;white-space:nowrap;
    }}
    .st-key-cw_toolbar :is([data-testid="stPopoverButton"],.st-key-cw_new button) p,
    body:has(.st-key-cw_shell) .st-key-app_navigation [data-testid="stPopoverButton"] p {{
      font-size:13px;line-height:1.25;font-weight:600;white-space:nowrap;
    }}
    .st-key-cw_toolbar .st-key-cw_new button {{background:transparent;}}
    .st-key-cw_toolbar .st-key-cw_new button p,.st-key-cw_toolbar .st-key-cw_new button span {{color:var(--cw-accent);}}
    .st-key-cw_toolbar .st-key-cw_new button:hover {{border-color:var(--cw-accent);}}
    .st-key-cw_mode_nav :is([data-testid="stButton"] button,[data-testid="stPopoverButton"]) {{
      background:transparent!important;color:var(--cw-ink)!important;border:0!important;
      border-radius:0;border-bottom:2px solid transparent!important;box-shadow:none!important;
    }}
    .st-key-cw_mode_nav button[data-testid="stBaseButton-primary"] {{
      border-bottom-color:var(--cw-accent)!important;font-weight:700;
    }}
    .st-key-cw_mode_nav button[data-testid="stBaseButton-primary"] p {{color:var(--cw-accent)!important;font-weight:700;}}
    .st-key-cw_mode_nav :is([data-testid="stButton"] button,[data-testid="stPopoverButton"]):hover {{background:var(--cw-rail)!important;}}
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
    .st-key-cw_shell [data-testid="stMetric"] {{padding:5px 9px!important;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:24px!important;}}
    [data-testid="stElementContainer"]:has(iframe[title*="clicomap_history_profile"]) {{display:none;}}
    .st-key-cw_start {{padding:16px 0 12px;border-bottom:1px solid var(--cw-rule);}}
    .cw-hero {{text-align:left;max-width:460px;padding:0 0 8px;}}
    .cw-hero h1 {{font-size:clamp(24px,2.5vw,34px)!important;line-height:1.28!important;letter-spacing:-.035em;font-weight:700;color:var(--cw-ink)!important;margin:0 0 8px!important;padding:0!important;}}
    .cw-hero p {{font-size:15px;line-height:1.65;color:{p['text_muted']};margin:0;max-width:390px;word-break:keep-all;}}
    .st-key-cw_practice {{background:var(--cw-soft);border-color:var(--cw-rule)!important;padding:14px 16px;}}
    .st-key-cw_practice h4 {{padding:0;font-size:17px;line-height:1.35;}}
    .st-key-cw_practice button {{min-height:44px;}}
    .st-key-cw_public_examples button {{
      min-height:42px!important;text-align:left;justify-content:flex-start;white-space:normal;
    }}
    .st-key-cw_public_examples button [data-testid="stMarkdownContainer"] p {{text-align:left;}}
    .st-key-cw_public_examples button:focus-visible,
    .st-key-cw_result_tools button:focus-visible {{outline:2px solid var(--cw-accent);outline-offset:2px;}}
    :is(.st-key-cw_example_scope_list,.st-key-cw_example_source_list,.st-key-cw_model_source_list) {{
      max-width:min(590px,calc(100vw - 64px));max-height:min(360px,54vh);scrollbar-gutter:stable;
      padding:2px 12px 6px 0;
    }}
    .cw-reference-intro {{font-size:13px;line-height:1.65;margin:0 0 5px;color:{p['text_muted']};word-break:keep-all;}}
    .cw-reference-list {{list-style:none;padding:0;margin:0;}}
    .cw-reference-list>li {{padding:10px 0;border-bottom:1px solid {p['border']};}}
    .cw-reference-list>li:last-child {{border:0;}}
    .cw-reference-list h4 {{font-size:14px!important;line-height:1.4!important;margin:0 0 4px!important;padding:0!important;}}
    .cw-reference-list p {{font-size:13px;line-height:1.6;margin:0;word-break:keep-all;overflow-wrap:break-word;}}
    .cw-reference-list small {{display:block;font-size:12px;line-height:1.55;margin-top:5px;color:{p['text_muted']};word-break:keep-all;}}
    .st-key-cw_example_source_list [data-testid="stMarkdownContainer"] p {{font-size:13px;line-height:1.65;margin-bottom:6px;word-break:keep-all;}}
    .cw-section-title {{font-size:18px!important;font-weight:700;color:var(--cw-ink)!important;padding:0;margin:0;}}
    .st-key-cw_result_body {{padding-top:var(--app-stack-gap);}}
    .st-key-cw_result_tools {{gap:6px!important;flex-wrap:wrap!important;padding-block-end:3px;}}
    .st-key-cw_result_tools button {{min-height:40px;font-size:13px;}}
    .st-key-cw_open_calculation button {{background:var(--cw-soft)!important;color:var(--cw-accent)!important;}}
    .st-key-cw_road_pairs :is(th,td) {{white-space:normal;overflow-wrap:anywhere;}}
    .st-key-cw_settlement_values tr:nth-child(3n+2) {{font-weight:700;}}
    .st-key-cw_settlement_values :is(th,td) {{white-space:normal;overflow-wrap:anywhere;}}
    .st-key-cw_shell:has(.st-key-cw_model_implementation) h3[tabindex="-1"]:focus {{outline:none;}}
    .st-key-cw_shell .st-key-cw_model_implementation [data-testid="stVerticalBlock"] {{gap:.4rem;}}
    @keyframes cw-side-panel-in {{from {{opacity:.55;}} to {{opacity:1;}}}}
    @media(prefers-reduced-motion:reduce) {{
      .st-key-cw_docked_panel {{animation:none!important;}}
    }}
    .st-key-cw_docked_panel {{box-sizing:border-box;background:var(--cw-paper);color:var(--cw-ink);
      border:1px solid var(--cw-rule);padding:0 16px 16px;scroll-margin-top:8px;}}
    .st-key-cw_docked_panel_header {{position:sticky;top:0;z-index:2;flex-wrap:wrap!important;
      padding:10px 0;background:var(--cw-paper);border-bottom:1px solid var(--cw-rule);}}
    .st-key-cw_docked_panel_header h2 {{font-size:19px!important;margin:0;padding:0;line-height:1.4;}}
    .st-key-cw_docked_panel :is(button, summary) {{border-radius:4px!important;}}
    .st-key-cw_docked_panel [data-testid="stExpander"] {{width:100%;margin-block:4px;}}
    .st-key-cw_docked_panel [data-testid="stExpander"] details {{border-radius:4px!important;border:1px solid var(--cw-rule);}}
    .st-key-cw_docked_panel [data-testid="stExpander"] summary {{width:100%;min-height:46px;
      padding:10px 12px;background:var(--cw-rail);box-sizing:border-box;}}
    .st-key-cw_docked_panel [data-testid="stExpander"] summary:hover {{background:var(--cw-soft);}}
    .st-key-cw_docked_panel :is(summary,button):focus-visible,.st-key-cw_docked_panel:focus-visible {{
      outline:2px solid var(--cw-accent);outline-offset:2px;}}
    @media(min-width:900px) {{
      body:has(.st-key-cw_docked_panel) {{--cw-docked-width:clamp(360px,37vw,560px);}}
      body:has(.st-key-cw_docked_panel) [data-testid="stMainBlockContainer"] {{
        max-width:min(1296px,calc(100% - var(--cw-docked-width)))!important;margin-inline:0 auto;}}
      .st-key-cw_docked_panel {{position:fixed;inset:0 0 0 auto;width:var(--cw-docked-width);
        overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable;z-index:110;
        border-width:0 0 0 1px;padding-inline:20px;animation:cw-side-panel-in 190ms ease-out both;}}
    }}
    .st-key-cw_docked_panel [data-testid="stText"] {{white-space:pre-wrap;overflow-wrap:anywhere;}}
    .st-key-cw_docked_panel h3 {{font-size:19px;line-height:1.35;}}
    .st-key-cw_docked_panel h4 {{font-size:16px;line-height:1.4;}}
    .st-key-cw_docked_panel [class*="st-key-cw_walkthrough_"]:not([class*="st-key-cw_walkthrough_step_"]) {{
      border-block-start:1px solid var(--cw-rule);padding-block:14px 6px;
    }}
    .st-key-cw_docked_panel .katex-display {{overflow-x:auto;margin:.35rem 0 .6rem;}}
    .st-key-cw_docked_panel .katex-display>.katex {{font-size:clamp(14px,1.35vw,17px);}}
    .st-key-cw_docked_panel .cw-input-policy {{max-height:none;}}
    .cw-worked-values {{margin:0;padding:0;border-top:1px solid var(--cw-rule);}}
    .cw-worked-values>div {{padding:7px 0;border-bottom:1px solid var(--cw-rule);}}
    .cw-worked-values dt {{color:{p['text_muted']};font-size:12px;line-height:1.4;font-weight:600;}}
    .cw-worked-values dd {{margin:3px 0 0;font-size:13px;line-height:1.45;color:var(--cw-ink);
      font-variant-numeric:tabular-nums;overflow-wrap:anywhere;}}
    .cw-worked-values small {{display:block;margin-top:3px;color:var(--cw-accent);font-size:12px;font-weight:650;}}
    .cw-calculation-record {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:4px 0 10px;}}
    .cw-calculation-record section {{min-width:0;border:1px solid var(--cw-rule);padding:9px 12px;}}
    .cw-calculation-record h4 {{font-size:14px;font-weight:650;padding:0;margin:0 0 4px;}}
    .cw-calculation-record dl {{margin:0;padding:0;}}
    .cw-calculation-record dl>div {{border-top:1px solid var(--cw-rule);padding:4px 0;}}
    .cw-calculation-record dt {{font-size:11px;color:{p['text_muted']};font-weight:600;line-height:1.35;}}
    .cw-calculation-record dd {{overflow-wrap:anywhere;margin:1px 0 0;font-size:13px;line-height:1.4;}}
    @media(min-width:651px) {{
        .cw-calculation-record[data-aligned][data-compact] section {{padding-block:5px;}}
        .cw-calculation-record[data-aligned][data-compact] h4 {{line-height:1.2;margin-bottom:3px;}}
        .cw-calculation-record[data-aligned][data-compact] dl>div {{padding-block:2px;}}
        .cw-calculation-record[data-aligned][data-compact] dt {{line-height:1.25;}}
        .cw-calculation-record[data-aligned][data-compact] dd {{line-height:1.3;}}
    }}
    @supports (grid-template-rows:subgrid) {{
      @media(min-width:651px) {{
        .cw-calculation-record[data-aligned] {{row-gap:0;}}
        .cw-calculation-record[data-aligned]>section {{display:grid;grid-row:span var(--cw-proof-rows);grid-template-rows:subgrid;}}
        .cw-calculation-record[data-aligned] dl {{display:grid;grid-row:2 / -1;grid-template-rows:subgrid;}}
      }}
    }}
    .cw-input-policy {{max-height:370px;overflow:auto;border-block:1px solid var(--cw-rule);}}
    .cw-input-policy table {{width:100%;border-collapse:collapse;table-layout:fixed;font-size:13px;line-height:1.45;}}
    .cw-input-policy :is(th,td) {{padding:7px 9px;text-align:left;vertical-align:top;
      border-bottom:1px solid var(--cw-rule);word-break:keep-all;overflow-wrap:anywhere;}}
    .cw-input-policy th {{position:sticky;top:0;background:var(--cw-rail);font-weight:650;}}
    .cw-input-policy th:nth-child(1) {{width:16%;}}
    .cw-input-policy th:nth-child(2) {{width:17%;}}
    .cw-input-policy th:nth-child(3) {{width:27%;}}
    @media(max-width:650px) {{.cw-calculation-record {{grid-template-columns:1fr;gap:6px;}}}}
    .cw-model-selection {{display:grid;gap:10px;color:var(--cw-ink);}}
    .cw-model-selection h4 {{font-size:15px!important;line-height:1.35;margin:0;padding:0;}}
    .cw-model-selection p {{font-size:12px;line-height:1.4;margin:4px 0 6px;color:{p['text_muted']};}}
    .cw-selection-totals {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:0;padding:0;
      border-block:1px solid var(--cw-rule);}}
    .cw-selection-totals>div {{padding:7px 10px;}}
    .cw-selection-totals>div+div {{border-inline-start:1px solid var(--cw-rule);}}
    .cw-selection-totals dt {{font-size:12px;color:{p['text_muted']};}}
    .cw-selection-totals dd {{margin:2px 0 0;font-size:18px;font-weight:650;font-variant-numeric:tabular-nums;}}
    .cw-selection-layout {{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:18px;}}
    .cw-selection-table {{width:100%;overflow-x:auto;}}
    .cw-selection-table table {{border-collapse:collapse;width:100%;font-size:12px;line-height:1.4;
      font-variant-numeric:tabular-nums;text-align:left;}}
    .cw-selection-table :is(th,td) {{border-bottom:1px solid var(--cw-rule);padding:5px 8px;}}
    .cw-selection-table thead th {{background:var(--cw-rail);font-weight:650;}}
    .cw-selection-table tbody th {{font-weight:550;}}
    .cw-selection-layout > :first-child td {{white-space:nowrap;}}
    .cw-selection-layout > :last-child th:nth-child(2),.cw-selection-layout > :last-child td:nth-child(2) {{white-space:nowrap;}}
    @media(max-width:850px){{
      .cw-selection-layout {{grid-template-columns:minmax(0,1fr);gap:12px;}}
      .cw-selection-totals {{grid-template-columns:repeat(2,minmax(0,1fr));}}
      .cw-selection-totals>div:nth-child(odd) {{border-inline-start:0;}}
      .cw-selection-totals>div:nth-child(n+3) {{border-top:1px solid var(--cw-rule);}}
    }}
    :is(.st-key-cw_result_body,.st-key-cw_conditions) :is(h2,h3)[tabindex="-1"]:focus {{outline:none;}}
    :is(.st-key-cw_result_body,.st-key-cw_conditions) [data-testid="stTabPanel"] {{padding-top:var(--app-stack-gap);}}
    .st-key-cw_conditions {{position:relative;padding-top:var(--app-stack-gap);}}
    .cw-condition-summary {{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));margin:0;
      border-block:1px solid var(--cw-rule);background:var(--cw-paper);}}
    .cw-condition-summary>div {{padding:8px 12px;min-width:0;}}
    .cw-condition-summary>div:only-child {{grid-column:1 / -1;}}
    .cw-condition-summary>div+div {{border-inline-start:1px solid var(--cw-rule);}}
    .cw-condition-summary dt {{color:{p['text_muted']};font-size:12px;line-height:1.4;}}
    .cw-condition-summary dd {{margin:3px 0 0;font-size:14px;font-weight:650;line-height:1.4;
      font-variant-numeric:tabular-nums;overflow-wrap:anywhere;}}
    .st-key-cw_condition_actions {{border-top:1px solid var(--cw-rule);padding-top:4px;}}
    @media(min-width:701px){{
      .st-key-cw_conditions:has(.st-key-cw_condition_actions) h3 {{padding-inline-end:220px;}}
      .st-key-cw_condition_actions {{position:absolute;top:8px;right:0;width:max-content;
        border-top:0;padding-top:0;}}
    }}
    @media(max-width:700px){{
      .cw-condition-summary {{grid-template-columns:repeat(2,minmax(0,1fr));}}
      .cw-condition-summary>div:nth-child(odd) {{border-inline-start:0;}}
      .cw-condition-summary>div:nth-child(n+3) {{border-top:1px solid var(--cw-rule);}}
      .cw-condition-summary>div {{padding:6px 8px;}}
    }}
    .cw-facts {{display:grid;grid-template-columns:2fr 1.15fr 1fr;gap:0;margin:2px 0 8px;padding:0;border-block:1px solid var(--cw-rule);background:var(--cw-rail);}}
    .cw-facts>div {{padding:5px 9px;min-width:0;border-inline-end:1px solid var(--cw-rule);}}
    .cw-facts>div:last-child {{border-inline-end:0;}}
    .cw-facts dt {{color:{p['text_muted']};font-size:12px;}}
    .cw-facts dd {{margin:3px 0 0;color:var(--cw-ink);font-size:14px;font-weight:650;font-variant-numeric:tabular-nums;}}
    .cw-comparison {{width:100%;border-collapse:collapse;font-size:14px;line-height:1.45;font-variant-numeric:tabular-nums;}}
    .cw-comparison th,.cw-comparison td {{text-align:right;border-bottom:1px solid var(--cw-rule);padding:5px 8px;}}
    .cw-comparison thead {{background:var(--cw-rail);}}
    .cw-comparison thead th {{font-size:12px;color:var(--cw-ink);}}
    .cw-comparison th:first-child {{text-align:left;}}
    .cw-comparison td {{white-space:nowrap;}}
    .cw-answer {{border-block:1px solid var(--cw-rule);padding:9px 0;margin:3px 0 7px;}}
    .cw-answer h2 {{font-size:25px;letter-spacing:-.04em;margin:0 0 7px;}}
    .cw-answer p {{line-height:1.8;color:{p['text']};margin:0;}}
    .cw-basis {{font-size:12px;font-weight:650;color:var(--cw-accent);display:inline-block;margin-bottom:7px;}}
    .st-key-cw_shell [data-testid="stMetric"] {{background:transparent;border:0;border-top:1px solid var(--cw-rule);border-radius:0;}}
    .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:29px;letter-spacing:-.04em;}}
    .st-key-cw_conversation_panes {{padding-top:5px;--cw-chat-height:clamp(220px,56dvh,510px);}}
    .st-key-cw_conversation_panes [data-testid="stLayoutWrapper"]:has(>.st-key-cw_chat_feed),
    .st-key-cw_conversation_panes .st-key-cw_chat_feed {{height:auto!important;max-height:var(--cw-chat-height);flex:0 1 auto;}}
    .st-key-cw_shell .st-key-cw_chat_feed {{gap:0;overflow:auto;overscroll-behavior:contain;}}
    .st-key-cw_chat_feed [data-testid="stChatMessage"] {{border:0;border-bottom:1px solid var(--cw-rule);border-radius:0;background:transparent;padding:6px 8px;}}
    .st-key-cw_chat_feed [data-testid^="stChatMessageAvatar"] {{display:none;}}
    .st-key-cw_chat_feed [data-testid="stChatMessageContent"] {{min-width:0;}}
    .st-key-cw_chat_feed [data-testid="stChatMessageContent"] > [data-testid="stVerticalBlock"] {{gap:4px;}}
    .cw-message-label {{font-size:12px;font-weight:650;line-height:1.3;color:{p['text_muted']};}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] {{margin-block:0;overflow-wrap:anywhere;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] :is(p,ul,ol) {{margin-block:0 5px;line-height:1.5;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] > :last-child {{margin-block-end:0;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] li {{margin-block:0;padding-inline-start:3px;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] table {{
      width:100%;margin-block:var(--app-title-visual-offset) 5px;border-collapse:collapse;font-size:14px;
      line-height:1.4;font-variant-numeric:tabular-nums;
    }}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] :is(th,td) {{padding:4px 8px;text-align:left;vertical-align:top;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] :is(th,td) p {{margin:0;line-height:1.45;}}
    .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] th {{background:var(--cw-rail);}}
    .cw-answer-notes {{display:grid;gap:3px;padding:5px 8px;border-inline-start:2px solid var(--cw-rule);background:var(--cw-rail);font-size:13px;line-height:1.45;color:{p['text_muted']};}}
    .cw-answer-notes strong {{color:var(--cw-ink);}}
    .cw-answer-notes ul {{padding-inline-start:16px;margin:0;}}
    .cw-answer-notes li {{margin:0;}}
    .st-key-cw_welcome [data-testid="stVerticalBlock"] {{gap:5px;}}
    .st-key-cw_welcome [data-testid="stButton"] button {{min-height:42px;text-align:left;justify-content:space-between;padding:6px 8px;background:transparent;border:0;border-bottom:1px solid var(--cw-rule);border-radius:0;}}
    .st-key-cw_welcome [data-testid="stButton"] button>div:first-child {{flex:1;min-width:0;justify-content:flex-start;}}
    .st-key-cw_welcome [data-testid="stButton"] [data-testid="stMarkdownContainer"] {{flex:1;}}
    .st-key-cw_welcome [data-testid="stButton"] button p {{text-align:left;}}
    .st-key-cw_welcome [data-testid="stButton"] button:hover {{background:var(--cw-rail);}}
    .st-key-cw_example_purpose button {{min-height:38px;padding-inline:9px;}}
    .st-key-cw_example_purpose button p {{white-space:nowrap;font-size:13px;}}
    .st-key-cw_choices [data-testid="stButton"] button {{border-radius:4px;font-size:13px;}}
    .st-key-cw_shell [data-testid="stSegmentedControl"] {{margin:4px 0;}}
    .st-key-cw_shell .st-key-cw_context_rail {{padding:10px 11px;gap:8px;max-height:var(--cw-chat-height);overflow:auto;}}
    .st-key-cw_context_rail .cw-review-title {{margin:0!important;padding:0;font-size:15px;line-height:1.4;font-weight:650;}}
    .st-key-cw_shell .st-key-cw_context_rail [data-testid="stCaptionContainer"] p {{
      font-size:13px;line-height:1.55;word-break:keep-all;overflow-wrap:anywhere;
    }}
    .cw-review-facts {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 8px;margin:0;padding:0;}}
    .cw-review-facts dt {{font-size:11px;color:{p['text_muted']};}}
    .cw-review-facts dd {{margin:0;font-size:13px;font-weight:600;overflow-wrap:anywhere;}}
    .cw-location {{font-size:12px;font-weight:600;color:var(--cw-ink);border-inline-start:1px solid var(--cw-rule);padding-inline:10px;white-space:nowrap;}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector {{position:relative;border:1px solid var(--cw-rule);border-radius:4px;padding:8px 12px;background:var(--cw-paper);}}
    .st-key-cw_analysis_split .st-key-cw_primary_sector [data-testid="stVerticalBlock"] {{gap:var(--app-stack-gap);}}
    .st-key-cw_analysis_split .st-key-cw_exports [data-testid="stPopoverButton"] {{justify-content:flex-start;}}
    @media(max-width:700px){{
      .st-key-cw_conversation_panes {{--cw-chat-height:clamp(190px,45dvh,340px);}}
      .st-key-cw_conversation_panes [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_chat_feed) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_conversation_panes [data-testid="stColumn"] {{width:100%!important;}}
      .st-key-cw_shell .st-key-cw_context_rail {{max-height:clamp(155px,32dvh,240px);}}
      .st-key-cw_chat_feed [data-testid="stMarkdownContainer"] :is(th,td) {{padding-inline:5px;}}
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_result_side) {{display:grid;grid-template-columns:minmax(0,1fr);}}
      .st-key-cw_analysis_split [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_result_side)>[data-testid="stColumn"] {{width:100%!important;}}
      .st-key-cw_sector_open_result {{display:none;}}
      .st-key-cw_result_tools button {{min-height:44px;}}
      .st-key-cw_road_pairs :is(th,td) {{font-size:12px;padding:6px;}}
      .st-key-cw_primary_sector :is([data-testid="stMetricLabel"],[data-testid="stMetricValue"])
        :is([data-testid="stMarkdownContainer"],[data-testid="stMarkdownContainer"] p) {{white-space:normal;overflow:visible;overflow-wrap:anywhere;}}
    }}
    .cw-footnote {{font-size:12px;line-height:1.6;color:{p['text_faint']};margin-top:4px;}}
    .cw-board-top {{display:flex;align-items:center;justify-content:space-between;gap:var(--app-stack-gap);margin:5px 0 var(--app-section-gap);}}
    .cw-board-kicker {{font-size:11px;font-weight:600;color:{p['text_muted']};}}
    .cw-board-title {{font-size:23px;line-height:1.35;font-weight:650;letter-spacing:-.04em;margin-top:3px;}}
    .cw-board-title span {{font-size:16px;color:{p['text_muted']};font-weight:400;margin-left:10px;}}
    .cw-record {{font:11px ui-monospace,monospace;color:{p['text_faint']};white-space:nowrap;}}
    .cw-context-strip {{display:flex;flex-wrap:wrap;gap:4px 16px;padding:5px 9px;border-block:1px solid var(--cw-rule);background:var(--cw-rail);font-size:12px;color:{p['text_muted']};}}
    .cw-context-strip b {{margin-left:8px;color:{p['text']};font-weight:600;font-variant-numeric:tabular-nums;}}
    .cw-decision {{padding:6px 0;border-block:1px solid var(--cw-rule);margin:5px 0;}}
    .cw-decision-label {{font-size:11px;font-weight:650;color:var(--cw-ink);margin-bottom:5px;}}
    .cw-assumption-tag {{display:inline-block;margin-left:10px;color:{p['text_muted']};font-weight:500;}}
    .cw-decision strong {{font-size:19px;letter-spacing:-.03em;}}
    .cw-decision p {{font-size:11px;line-height:1.7;color:{p['text_muted']};margin:6px 0 0!important;}}
    .cw-board-tiles {{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;margin:0 0 7px;border-block:1px solid var(--cw-rule);}}
    .cw-board-tiles>div {{border-inline-end:1px solid var(--cw-rule);padding:5px 9px;min-width:0;}}
    .cw-board-tiles>div:last-child {{border-inline-end:0;}}
    .cw-board-tiles span {{display:block;font-size:11px;color:{p['text_muted']};}}
    .cw-board-tiles strong {{display:block;font-size:23px;font-weight:650;letter-spacing:-.04em;margin:3px 0;font-variant-numeric:tabular-nums;}}
    .cw-board-tiles small {{font-size:10px;line-height:1.55;color:{p['text_faint']};display:block;}}
    .st-key-cw_board [data-testid="stVerticalBlockBorderWrapper"] {{border-radius:4px!important;background:{p['surface']};}}
    .st-key-cw_board [class*="st-key-cw_panel_"],.st-key-cw_adaptive_board [class*="st-key-cw_adaptive_panel_"] {{border-radius:4px!important;background:{p['surface']};padding:7px 9px!important;}}
    :is(.st-key-cw_board,.st-key-cw_adaptive_board) [data-testid="stHorizontalBlock"] {{gap:8px;}}
    .cw-panel-head {{display:flex;align-items:center;gap:9px;margin-bottom:var(--app-title-visual-offset);}}
    .cw-panel-head>span {{font:10px ui-monospace,monospace;color:{p['accent']};border:1px solid {p['border']};padding:2px 4px;}}
    .cw-panel-title {{font-size:14px;line-height:1.4;font-weight:650;letter-spacing:-.02em;}}
    .cw-panel-detail {{font-size:10px;line-height:1.6;color:{p['text_faint']};margin-bottom:6px;}}
    .cw-fact {{border-top:1px solid {p['border_soft']};padding:5px 0;font-size:11px;line-height:1.65;}}
    .cw-fact b {{display:block;font-size:10px;font-weight:650;margin-bottom:4px;color:{p['accent']};}}
    .cw-fact span {{color:{p['text_muted']};}}
    .st-key-cw_board [data-testid="stCaptionContainer"] {{font-size:10px;line-height:1.6;}}
    .st-key-cw_compact_summary [data-testid="stMetricValue"] {{font-size:20px!important;}}
    .st-key-cw_compact_result_summary [data-testid="stMetricValue"] {{font-size:20px!important;}}
    .st-key-cw_compact_result_summary [data-testid="stMetric"] {{padding:4px 9px!important;}}
    .cw-portfolio-outcome {{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:8px 18px;margin:0!important;padding:10px 12px;border:1px solid var(--cw-rule);border-radius:6px;background:var(--cw-rail);color:var(--cw-ink);}}
    .cw-portfolio-outcome dt {{font-size:12px;font-weight:650;color:{p['text_muted']};margin:0 0 2px;}}
    .cw-portfolio-outcome dd {{margin:0;font-size:19px;line-height:1.45;font-variant-numeric:tabular-nums;}}
    .cw-portfolio-outcome small {{display:block;font-size:12px;color:{p['text_muted']};}}
    .cw-portfolio-outcome .cw-portfolio-quantities {{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:15px;}}
    .cw-portfolio-quantities strong {{white-space:nowrap;}}
    .cw-policy-flow {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));list-style:none;padding:0!important;margin:0!important;border-block:1px solid var(--cw-rule);background:var(--cw-rail);}}
    .cw-policy-flow li {{min-width:0;margin:0!important;padding:6px 12px;position:relative;overflow-wrap:anywhere;}}
    .cw-policy-flow li+li {{border-inline-start:1px solid var(--cw-rule);}}
    .cw-policy-flow li+li::before {{content:'›';position:absolute;left:-5px;top:calc(50% - 10px);background:var(--cw-rail);color:{p['accent']};}}
    .cw-policy-flow span {{display:block;font-size:11px;color:{p['text_muted']};}}
    .cw-policy-flow strong {{display:block;font-size:14px;color:{p['text']};font-variant-numeric:tabular-nums;}}
    [class*="st-key-cw_compact_panel_"] {{max-height:205px;overflow-y:auto;overflow-x:hidden;}}
    [class*="st-key-cw_compact_panel_process_"] {{max-height:270px;}}
    @media(max-height:780px) and (min-width:701px){{
      .st-key-cw_result_body [class*="st-key-cw_compact_panel_"] {{max-height:clamp(130px,calc(100dvh - 536px),184px);}}
      .st-key-cw_result_body [class*="st-key-cw_compact_panel_process_"] {{max-height:clamp(170px,calc(100dvh - 481px),239px);}}
    }}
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
      .cw-replay-model-mobile table {{line-height:1.4;}}
      .cw-replay-model-mobile th,.cw-replay-model-mobile td {{padding:3px 4px;}}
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
      .st-key-cw_shell [data-testid="stCaptionContainer"] p {{font-size:12px;line-height:1.5;}}
      .st-key-cw_shell [data-testid="stMetric"] {{padding:4px 7px!important;}}
      .st-key-cw_shell [data-testid="stMetricLabel"] p {{font-size:11px;line-height:1.25;}}
      .st-key-cw_shell [data-testid="stMetricValue"] {{font-size:20px!important;line-height:1.4;}}
      .st-key-cw_shell [role="tablist"] {{gap:4px!important;}}
      .st-key-cw_shell [role="tab"] {{padding:3px;min-width:0;}}
      .st-key-cw_shell [role="tab"] p {{font-size:11px;white-space:normal;line-height:1.4;overflow-wrap:anywhere;}}
      .st-key-cw_exports button {{font-size:12px;padding:4px 6px!important;}}
      [data-testid="stBottom"]>div {{padding:7px 12px 8px;}}
      [data-testid="stBottom"] textarea {{font-size:13px!important;line-height:1.5!important;}}
    }}
    @media(max-width:880px){{
      .st-key-cw_view [role="radiogroup"] {{display:flex;width:100%;gap:0;}}
      .st-key-cw_view [role="radio"] {{flex:1 1 auto;min-width:0;padding:3px 5px;}}
      .st-key-cw_view [role="radio"] p {{font-size:12px;}}
    }}
    @media(max-width:720px){{
      .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar) {{
        grid-template-columns:minmax(0,1fr);gap:7px!important;
      }}
      .st-key-cw_toolbar {{max-width:360px;margin-inline-start:auto;}}
      body:has(.st-key-cw_shell) .st-key-cw_mode_nav {{gap:3px!important;flex-wrap:wrap!important;}}
      .st-key-cw_mode_nav > :is([data-testid="stElementContainer"],[data-testid="stLayoutWrapper"]) {{flex-shrink:0;}}
      .st-key-cw_shell .st-key-cw_mode_nav :is([data-testid="stButton"] button,[data-testid="stPopoverButton"]) {{padding-inline:6px;}}
      .st-key-cw_mode_nav .cw-location {{padding-inline:6px;}}
    }}
    @media(min-width:550px) and (max-width:720px){{
      body:has(.cw-reading-view) .st-key-cw_workbench [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-cw_toolbar) {{
        grid-template-columns:minmax(0,1fr) auto;gap:10px!important;
      }}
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
      .cw-facts>div {{padding:4px 6px;}}
      .cw-facts dt,.cw-comparison thead th {{font-size:11px;}}
      .cw-facts dd,.cw-comparison {{font-size:12px;}}
      .cw-comparison th,.cw-comparison td {{padding:4px 5px;}}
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
      .st-key-cw_composer {{padding-inline:12px;}}
      .st-key-cw_example_purpose [data-testid="stButtonGroup"] div:has(>button) {{flex-wrap:wrap!important;}}
      .st-key-cw_example_purpose button {{min-height:42px;padding-inline:6px;}}
      .st-key-cw_example_purpose button p {{font-size:12px;}}
    }}
    </style>''',unsafe_allow_html=True)
