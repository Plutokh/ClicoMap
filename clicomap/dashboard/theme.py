"""전역 라이트/다크 테마.

토글 상태(`st.session_state["dark_mode"]`)에 따라
- 색상 팔레트(`palette()`)
- 전역 CSS(`inject_css()`)
- Plotly 레이아웃(`style_fig()`)
- 지도 베이스 스타일(`palette()["map_style"]`)
를 제공해, 컴포넌트들이 하드코딩 색상 대신 팔레트를 참조하도록 한다.
"""

import streamlit as st

# 라이트 모드
_LIGHT = {
    "bg": "#ffffff",
    "surface": "#ffffff",
    "surface_alt": "#fafafa",
    "border": "#e8e8e8",
    "border_soft": "#eeeeee",
    "text": "#1a1a1a",
    "text_muted": "#666666",
    "text_faint": "#697785",
    "accent": "#176e87",
    "grid": "#eeeeee",
    "map_style": "carto-voyager",
    "plotly_template": "plotly_white",
    "badge_bg": "#e6f3ff",
    "badge_border": "#2c5aa0",
    "badge_text": "#1a4080",
    "badge_off_bg": "#f5f5f5",
    "badge_off_border": "#dddddd",
    "badge_off_text": "#666666",
}

# 다크 모드 — Streamlit 기본 다크(#0e1117) 계열에 맞춤
_DARK = {
    "bg": "#0e1117",
    "surface": "#1a1d24",
    "surface_alt": "#21252e",
    "border": "#333842",
    "border_soft": "#2a2e37",
    "text": "#e8eaed",
    "text_muted": "#9aa0a8",
    "text_faint": "#a0a9b6",
    "accent": "#4da3ff",
    "grid": "#2a2e37",
    "map_style": "carto-darkmatter",
    "plotly_template": "plotly_dark",
    "badge_bg": "#16324d",
    "badge_border": "#3b7cc4",
    "badge_text": "#9ecbff",
    "badge_off_bg": "#21252e",
    "badge_off_border": "#333842",
    "badge_off_text": "#9aa0a8",
}


def is_dark() -> bool:
    return bool(st.session_state.get("dark_mode", False))


def palette() -> dict:
    """현재 모드의 색상 팔레트."""
    return _DARK if is_dark() else _LIGHT


def render_toggle() -> None:
    """라이트/다크 토글 위젯 (헤더에서 호출)."""
    st.toggle(
        "다크 모드",
        key="dark_mode",
        help="전체 UI를 라이트/다크 테마로 전환합니다.",
    )


def style_fig(fig):
    """Plotly figure를 현재 테마에 맞게 정리 (투명 배경 + 폰트/그리드 색)."""
    p = palette()
    fig.update_layout(
        template=p["plotly_template"],
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=p["text"]),
    )
    # 카테시안 축이 있는 차트만 그리드 색 교체 (지도/히트맵엔 무해)
    fig.update_xaxes(gridcolor=p["grid"], zerolinecolor=p["grid"])
    fig.update_yaxes(gridcolor=p["grid"], zerolinecolor=p["grid"])
    return fig


def inject_css() -> None:
    """레이아웃 + 테마 색상 전역 CSS 주입 (app.py 최상단에서 1회 호출)."""
    p = palette()
    st.markdown(
        f"""
        <style>
            [data-testid="stCaptionContainer"] ul {{padding-left:1.15rem;margin:.15rem 0;}}
            [data-testid="stCaptionContainer"] li, [data-testid="stCaptionContainer"] li p {{margin:0;}}
            /* ── 레이아웃 (스크롤 최소화 단일 화면) ── */
            .main .block-container {{
                padding-top: 0.4rem;
                padding-bottom: 0.4rem;
                max-width: 1600px;
            }}
            h1, h2, h3, h4, h5 {{
                color: {p['text']} !important;
                letter-spacing: -0.01em;
                margin-top: 0.15rem !important;
                margin-bottom: 0.15rem !important;
            }}
            hr {{ margin: 0.2rem 0 !important; border-color: {p['border_soft']} !important; }}
            .stSlider {{ padding-top: 0.1rem; padding-bottom: 0 !important; }}
            .stButton > button {{
                border-radius: 6px;
                font-size: 12px;
                padding: 3px 8px;
            }}
            .st-key-app_home button {{
                position:relative;display:inline-flex;align-items:center;gap:7px;
                padding:3px 4px 3px 0!important;min-height:32px;border:0;background:transparent;
                color:{p['text']};
            }}
            .st-key-app_home button p {{
                margin:0;font-size:19px;font-weight:750;line-height:1.2;letter-spacing:-.035em;
            }}
            .st-key-app_home button::before {{
                content:"";width:23px;height:23px;flex:none;border-radius:4px;
                background:{'#80baa8' if is_dark() else '#395b50'};
            }}
            .st-key-app_home button::after {{
                content:"";position:absolute;left:5px;top:50%;transform:translateY(-50%);
                width:13px;height:13px;border:2px solid {p['bg']};border-right-color:transparent;border-radius:50%;
            }}
            .st-key-app_home button:hover p {{color:{p['accent']};}}
            .st-key-app_home button:focus-visible {{outline:2px solid {p['accent']};outline-offset:2px;}}
            .stTabs [data-baseweb="tab-list"] {{ gap: 2px; }}
            .stTabs [data-baseweb="tab"] {{ font-size: 12px; padding: 4px 8px; }}
            .element-container {{ margin-bottom: 0.05rem !important; }}
            [data-testid="stMarkdownContainer"] p {{ margin-bottom: 0.05rem; }}
            .stAlert {{ padding: 0.25rem 0.75rem !important; margin-bottom: 0.15rem !important; }}
            [data-testid="stInfo"] {{ padding: 0.25rem 0.75rem !important; }}
            [data-testid="column"] {{
                padding-left: 0.3rem !important;
                padding-right: 0.3rem !important;
            }}
            .stCaptionContainer {{ margin-top: 0 !important; margin-bottom: 0 !important; }}
            [data-testid="stCheckbox"] label {{ white-space: nowrap; }}

            /* ── 테마 색상 ── */
            .stApp {{ background-color: {p['bg']}; }}
            header[data-testid="stHeader"] {{ background: {p['bg']}; }}
            /* 코드 안의 글자색은 Streamlit이 코드 배경과 함께 정한다. */
            .stApp, .stApp p, .stApp span:not(:where(code *)), .stApp label, .stApp li,
            [data-testid="stMarkdownContainer"] {{ color: {p['text']}; }}
            [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {{
                color: {p['text_muted']} !important;
            }}
            .stTabs [data-baseweb="tab"] {{ color: {p['text_muted']}; }}
            [data-testid="stExpander"] {{
                border-color: {p['border']};
                background: {p['surface']};
            }}
            [data-testid="stExpander"] summary {{ color: {p['text']}; }}
            [data-testid="stMetricValue"] {{ color: {p['text']}; }}
            [data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * {{
                color: {p['text_muted']} !important;
            }}

            /* ── 다이얼로그(Edit policy 모달) ──
               st.dialog은 .stApp 밖 포털에 렌더되어 위 규칙이 닿지 않고
               Streamlit 기본 베이스 테마를 따라가므로 배경/텍스트를 명시 지정. */
            [data-testid="stDialog"] [role="dialog"] {{
                background-color: {p['surface']} !important;
            }}
            [data-testid="stDialog"] [data-testid="stMarkdownContainer"],
            [data-testid="stDialog"] [data-testid="stMarkdownContainer"] *,
            [data-testid="stDialog"] [data-testid="stWidgetLabel"],
            [data-testid="stDialog"] [data-testid="stWidgetLabel"] * {{
                color: {p['text']};
            }}
            [data-testid="stDialog"] [data-testid="stCaptionContainer"],
            [data-testid="stDialog"] [data-testid="stCaptionContainer"] * {{
                color: {p['text_muted']} !important;
            }}
            /* 프리셋/Reset/Cancel 등 secondary 버튼 — 네이티브 위젯이라 별도 지정.
               (active 프리셋·Save는 primary라 강조색 유지) */
            [data-testid="stDialog"] button[kind="secondary"],
            [data-testid="stDialog"] [data-testid="stBaseButton-secondary"] {{
                background-color: {p['surface_alt']} !important;
                color: {p['text']} !important;
                border: 1px solid {p['border']} !important;
            }}
            [data-testid="stDialog"] button[kind="secondary"]:hover,
            [data-testid="stDialog"] [data-testid="stBaseButton-secondary"]:hover {{
                border-color: {p['accent']} !important;
                color: {p['accent']} !important;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    # Comfortable reading and touch targets replace the original dense prototype.
    st.markdown(f"""
    <style>
    [data-testid="stMainBlockContainer"], .main .block-container {{
        max-width: 1480px; padding: 2rem 2.2rem 3rem;
    }}
    .stApp {{
        --app-stack-gap: .625rem;
        --app-section-gap: .875rem;
        --app-title-visual-offset: .5rem;
        --app-caption-visual-offset: .25rem;
    }}
    [data-testid="stVerticalBlock"] {{ gap: var(--app-stack-gap); }}
    /* Keep text blocks inside their own rows, including before another caption. */
    [data-testid="stVerticalBlock"]
        > [data-testid="stElementContainer"]
        > [data-testid="stMarkdown"] :is([data-testid="stMarkdownContainer"],[data-testid="stCaptionContainer"]) {{
        margin-block-end: 0;
    }}
    [data-testid="stVerticalBlock"]
        > [data-testid="stElementContainer"]:has(:is(h1,h2,h3,h4,h5,h6,[role="heading"],[data-testid="stMarkdownContainer"] p > strong:only-child))
        + [data-testid="stElementContainer"]:has(:is([data-testid="stDataFrame"],[data-testid="stTable"],[data-testid="stPlotlyChart"],[data-testid="stVegaLiteChart"],[data-testid="stCode"])) {{
        margin-block-start: var(--app-title-visual-offset);
    }}
    [data-testid="stVerticalBlock"]
        > [data-testid="stElementContainer"]:has([data-testid="stCaptionContainer"])
        + [data-testid="stElementContainer"]:has(:is([data-testid="stDataFrame"],[data-testid="stTable"],[data-testid="stPlotlyChart"],[data-testid="stVegaLiteChart"])) {{
        margin-block-start: var(--app-caption-visual-offset);
    }}
    [data-testid="stMarkdownContainer"] :is(h2,h3,h4,h5,h6,p:has(>strong:only-child)) + :is(table,[data-testid="stTable"]) {{
        margin-block-start: var(--app-title-visual-offset);
    }}
    h1 {{ font-size: clamp(1.6rem, 2.6vw, 2.35rem) !important; line-height: 1.3 !important; word-break: keep-all; }}
    h3 {{ font-size: 1.15rem !important; margin: .3rem 0 !important; }}
    .policy-eyebrow {{ color: {p['accent']}; font-size: .8rem; font-weight: 700; letter-spacing: .06em; margin-top: .8rem; }}
    .st-key-policy_editor_card, .st-key-policy_result_card {{ background: {p['surface']}; border-radius: 14px; }}
    [data-testid="stVerticalBlockBorderWrapper"] > div {{ border-radius: 14px; }}
    [data-testid="stVerticalBlockBorderWrapper"] {{ background: {p['surface']}; border-radius: 14px; }}
    [data-testid="stMarkdownContainer"] p {{ line-height: 1.65; margin-bottom: .2rem; }}
    [data-testid="stCaptionContainer"] {{ opacity: 1 !important; }}
    .st-key-planning_context {{ background: {p['surface']}; border-radius: 14px; }}
    [data-testid="stWidgetLabel"] p {{ font-weight: 550; }}
    .stButton > button, .stDownloadButton > button {{
        min-height: 42px; border-radius: 8px; font-size: 14px; padding: .4rem .7rem;
    }}
    button[kind="primary"], [data-testid="stBaseButton-primary"] {{ background: {p['accent']}; border-color: {p['accent']}; }}
    button[kind="primary"]:not(:disabled) p {{ color: {'#0e1117' if is_dark() else '#fff'} !important; }}
    button[kind="primary"]:disabled, [data-testid="stBaseButton-primary"]:disabled {{
        background: {p['surface_alt']} !important; border-color: {p['border']} !important; opacity: 1;
    }}
    button[kind="primary"]:disabled p, [data-testid="stBaseButton-primary"]:disabled p {{
        color: {p['text_muted']} !important;
    }}
    button:focus-visible, input:focus-visible {{ outline: 3px solid {p['accent']} !important; outline-offset: 2px; }}
    .stTabs [data-baseweb="tab-list"] {{ gap: 12px; }}
    .stTabs [data-baseweb="tab"] {{ font-size: 14px; padding: 10px 2px; min-height: 44px; }}
    .stAlert {{ padding: .7rem .9rem !important; border-radius: 10px; }}
    [data-testid="stMetricValue"] {{ font-size: clamp(1rem, 1.6vw, 1.65rem); line-height: 1.45; white-space: normal; overflow-wrap: anywhere; }}
    [data-testid="stCheckbox"] label {{ white-space: normal; }}
    [data-testid="stExpander"] {{ border-radius: 9px; }}
    [data-baseweb="input"], [data-baseweb="input"] input,
    [data-baseweb="select"] > div, [data-baseweb="textarea"] {{
        background-color: {p['surface_alt']} !important; color: {p['text']} !important;
    }}
    [data-testid="stSelectbox"] [role="group"], [data-testid="stSelectbox"] input,
    [data-testid="stMultiSelect"] [role="group"], [data-testid="stMultiSelect"] input,
    [data-testid="stDateInputField"], [data-testid="stDateInputField"] [role="group"],
    [data-testid="stNumberInput"] input, [data-testid="stTextInput"] input,
    [data-testid="stTextArea"] textarea, [data-testid="stNumberInput"] button {{
        background: {p['surface_alt']} !important; color: {p['text']} !important;
    }}
    [data-testid="stDateInputField"] span, [data-testid="stSelectbox"] button,
    [data-testid="stMultiSelect"] button {{ color: {p['text']} !important; }}
    [data-testid="stExpander"] summary {{ background: {p['surface']} !important; border-radius: 9px; }}
    [data-rac][role="listbox"], [data-rac][role="option"] {{ background: {p['surface']}; color: {p['text']}; }}
    [data-rac][role="option"][data-focused] {{ background: {p['surface_alt']}; }}
    button[kind="secondary"], [data-testid="stBaseButton-secondary"],
    [data-testid="stBaseButton-secondaryFormSubmit"] {{ background: {p['surface']}; color: {p['text']}; border-color: {p['border']}; }}
    @media (max-width: 850px) {{
        [data-testid="stMainBlockContainer"] {{ padding: 2rem 1rem; }}
        [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; }}
        [data-testid="stColumn"] {{ min-width: min(100%, 310px); flex: 1 1 310px; }}
        [data-testid="stMetricValue"] {{ font-size: 1.35rem; }}
        [data-testid="stHorizontalBlock"] {{ gap: .7rem; }}
        [data-testid="stRadio"] > div {{ flex-wrap: wrap; }}
    }}
    </style>
    """, unsafe_allow_html=True)
