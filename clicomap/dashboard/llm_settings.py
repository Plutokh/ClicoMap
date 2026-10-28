"""Session-only credentials; no cache, exports, disk persistence or auto calls."""
import streamlit as st
from clicomap.assistant import provider


def render():
    if st.session_state.pop('llm_clear_pending',False):st.session_state['llm_api_key']=''
    with st.expander('AI 연결 설정',expanded=False):
        source=st.radio('연결 설정 방식',['직접 설정','서버 환경변수'],key='llm_source',horizontal=True)
        config=None
        if source=='직접 설정':
            base=st.text_input('Base URL',value=provider.CAMPUS_BASE_URL,key='llm_base_url')
            model=st.text_input('모델명',value=provider.CAMPUS_MODEL,key='llm_model')
            key=st.text_input('API 키',value='',type='password',key='llm_api_key',help='현재 세션에서만 사용하며 보고서·파일에 저장하지 않습니다.')
            st.caption('입력한 질문은 설정된 AI 서비스로 전달됩니다. API 키는 현재 세션에서만 사용합니다.')
            if key and base.strip().startswith('http://'):
                st.caption('현재 연결 주소는 HTTP이므로 전송 구간이 암호화되지 않습니다.')
            if key:
                try:config=provider.connection(base,model,key)
                except ValueError as exc:st.info(str(exc))
        elif provider.configured():
            config=provider.environment_connection()
            st.caption('서버 환경변수의 주소·모델·키를 사용합니다. 키는 표시하지 않습니다.')
        else:st.info('AI 서비스의 연결 정보와 API 키를 설정하세요.')
        if st.button('연결 확인',key='llm_probe',disabled=config is None):
            try:
                with st.spinner('LLM 연결 확인 중…'):provider.probe(config)
                st.success('연결과 JSON 응답 형식을 확인했습니다.')
                st.caption('짧은 연결 점검 결과입니다. 실제 질문의 조건 추출은 질문을 보내면 별도로 확인합니다.')
            except ValueError as exc:st.error(str(exc))
        if st.button('입력한 API 키 지우기',key='llm_clear_key'):
            st.session_state['llm_clear_pending']=True
            st.rerun()
    return config
