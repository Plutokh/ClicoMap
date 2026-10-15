"""Keep multi-sentence source and interpretation notes scannable."""
import re
import streamlit as st


def caption(text,**kwargs):
    value=str(text)
    if len(value)>=90 and '\n' not in value and not value.lstrip().startswith(('- ','* ')):
        sentences=re.split(r'(?<=[가-힣A-Za-z])\.\s+(?=[가-힣A-Z0-9])',value)
        if len(sentences)>1:
            value='\n\n'.join('- '+sentence+('.' if i<len(sentences)-1 else '') for i,sentence in enumerate(sentences))
        elif len(value)>100:value='- '+value
    st.caption(value,**kwargs)
