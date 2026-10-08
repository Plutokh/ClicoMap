"""Keep the saved policy list beside the form without affecting other columns."""
import streamlit as st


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
