"""Automatic server/local connection or optional session-only credentials."""
import streamlit as st
from clicomap.assistant import provider


def render():
    if st.session_state.pop('llm_clear_pending',False):st.session_state['llm_api_key']=''
    if st.session_state.pop('llm_auto_pending',False):st.session_state['llm_source']='자동 연결'
    if st.session_state.pop('llm_direct_pending',False):st.session_state['llm_source']='직접 설정'
    if st.session_state.get('llm_source')=='서버 환경변수':st.session_state['llm_source']='자동 연결'
    automatic=provider.default_connection()
    with st.expander('AI 연결 설정',expanded=False):
        source=st.radio('연결 설정 방식',['자동 연결','직접 설정'],index=0 if automatic else 1,key='llm_source',horizontal=True)
        config=None
        if source=='직접 설정':
            base=st.text_input('Base URL',value=provider.DEFAULT_BASE_URL,key='llm_base_url')
            model=st.text_input('모델명',value=provider.DEFAULT_MODEL,key='llm_model')
            key=st.text_input('API 키',value='',type='password',key='llm_api_key',help='저장하지 않으면 현재 세션에서만 사용합니다.')
            st.caption('입력한 질문은 설정된 AI 서비스로 전달됩니다. 연결 정보를 저장하면 이 컴퓨터의 앱에서 자동으로 사용합니다.')
            if key and base.strip().startswith('http://'):
                st.caption('현재 연결 주소는 HTTP이므로 전송 구간이 암호화되지 않습니다.')
            if key:
                try:config=provider.connection(base,model,key)
                except ValueError as exc:st.info(str(exc))
            if st.button('이 컴퓨터에 연결 정보 저장',key='llm_save_local',disabled=config is None):
                try:
                    provider.save_local_connection(config)
                    st.session_state['llm_auto_pending']=True
                    st.rerun()
                except OSError:st.error('연결 정보를 저장하지 못했습니다. 로컬 설정 폴더의 쓰기 권한을 확인하세요.')
        elif automatic:
            config=automatic
            st.caption('서버 환경변수 또는 이 컴퓨터에 저장한 연결 정보를 자동으로 사용합니다. 키는 표시하지 않습니다.')
            if provider.local_connection() and st.button('저장된 연결 정보 삭제',key='llm_delete_local'):
                try:
                    provider.delete_local_connection()
                    st.session_state['llm_clear_pending']=True
                    st.session_state['llm_direct_pending']=True
                    st.rerun()
                except OSError:st.error('저장된 연결 정보를 삭제하지 못했습니다.')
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
        if st.checkbox('OpenAI 연결만 별도로 확인',key='llm_test_openai'):
            st.caption('OpenAI에 짧은 연결 확인 요청을 보냅니다. 대화의 연결 설정과 저장된 키는 이 확인과 별개입니다.')
            probe_key=st.text_input('OpenAI 테스트용 API 키',type='password',key='llm_openai_probe_key')
            probe_model=st.text_input('OpenAI 테스트 모델',value=provider.OPENAI_MODEL,key='llm_openai_probe_model')
            if st.button('OpenAI 연결 확인',key='llm_openai_probe',disabled=not probe_key.strip()):
                try:
                    with st.spinner('OpenAI 연결 확인 중…'):
                        provider.probe(provider.connection(provider.OPENAI_BASE_URL,probe_model,probe_key))
                    st.success('OpenAI 연결과 구조화 응답을 확인했습니다.')
                except ValueError as exc:st.error(str(exc))
    return config
