"""Keep the saved policy list beside the form without affecting other columns."""
import streamlit as st


def inject_step_style():
    st.html('''<style>
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > [data-baseweb="tab-list"],
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > div > [role="tablist"] {
        gap: .5rem; width: 100%;
    }
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > [data-baseweb="tab-list"] > button,
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > div > [role="tablist"] > [role="tab"] {
        flex: 1; min-height: 48px; padding: .65rem .8rem;
        border: 1px solid #879da566; border-radius: 8px;
    }
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > [data-baseweb="tab-list"] > button[aria-selected="true"],
    :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > div > [role="tablist"] > [role="tab"][aria-selected="true"] {
        background: #167f9920; border-color: #167f99;
    }
    @media(max-width:700px) {
        :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > [data-baseweb="tab-list"] > button,
        :is(.st-key-planning_step_long_term, .st-key-planning_step_short_term) > div > [role="tablist"] > [role="tab"] {
            padding: .45rem .3rem; white-space: normal;
        }
    }
    </style>''')


def inject_composer_style():
    st.html('''<style>
    .st-key-policy_composer [data-testid="stHorizontalBlock"]:first-child {
        align-items: flex-start;
    }
    .st-key-policy_composer > div > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
        position: sticky; top: 76px; align-self: flex-start;
    }
    .st-key-policy_overview {max-height:calc(100dvh - 100px); overflow-y:auto; padding-right:4px;}
    @media(max-width:1000px) {
        .st-key-policy_composer > div > [data-testid="stHorizontalBlock"] {flex-wrap:wrap;}
        .st-key-policy_composer > div > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {width:100%;flex:1 1 100%;min-width:0;position:relative!important;top:auto!important;}
        .st-key-policy_overview {max-height:none;overflow:visible;}
    }
    </style>''')
