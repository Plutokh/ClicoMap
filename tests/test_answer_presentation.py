from copy import deepcopy

from clicomap.dashboard.answer_presentation import sections,result_sections,message_sections,wants_methods


def result():
    return dict(kind='forecast_review',summary='원본 유지',document=dict(region_name='부산 강서구',start='2026-03-01',end='2026-03-31',
        display_intent='decision',focus=dict(reference='timestral_pm',subset='absolute'),
        focus_scores=[dict(model='timestral_pm',n=7,dates=7)],
        decision=dict(event='absolute',threshold=40.,operator='ge',rule='upper'),
        decision_selected=dict(fn=2,events=7,fp=5,issued=10,onset_misses=1,onset_n=3)))


def test_default_answer_has_key_counts_and_separate_notes_without_model_name():
    r=result();original=deepcopy(r);body,notes=result_sections(r,'미탐은 얼마나 있어?')
    assert '**2건 / 실제 해당 7건**' in body and '**5건 / 전체 경보 10건**' in body
    assert 'Timestral' not in body and notes and '확률' in notes[0] and r==original


def test_known_note_is_separate_and_required_clarification_stays_in_body():
    body,notes=sections('경보10건입니다. 상한·하한을 고농도 확률로 사용하지 않으며 실제 공식 발령·정책 시행을 재현한 결과가 아닙니다.')
    assert body=='경보10건입니다.' and len(notes)==1
    question='농도값의 초과/이상/미만/이하 방향을 함께 알려주세요.'
    assert sections(question)==(question,[])
    assert wants_methods('어떤 모델로 계산했어?') and wants_methods('Timestral과 회귀를 비교해줘')
    assert not wants_methods('예산 안에서 효과가 큰 정책은?')


def test_multiple_calendar_ranges_do_not_render_as_strikethrough():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string('from clicomap.dashboard.answer_presentation import render\n'
                              'render("평가할 연수(1~3년),1~36개월 또는 실제 시작·종료일을 알려주세요.")').run()
    assert app.markdown[0].value=='평가할 연수(1–3년),1–36개월 또는 실제 시작·종료일을 알려주세요.'


def test_policy_answer_keeps_recommendation_and_missing_evidence_in_main_text():
    text='보일러 지원이 우선 검토안입니다. NOx 순감축 2t입니다. NH3는 효과 근거가 부족합니다. 명시한 경우 중 최소 계산값이며 현장 효과·실행 적합성은 검증 전입니다.'
    body,notes=sections(text)
    assert '보일러 지원' in body and '2t' in body and 'NH3는 효과 근거가 부족합니다.' in body
    assert len(notes)==1 and '가장 작은 계산값' in notes[0]


def test_explicit_method_question_preserves_authored_method_answer():
    r=result();r['summary']='Timestral PM의 상한으로 비교한 결과입니다.'
    body,_=result_sections(r,'어떤 모델로 계산했어?')
    assert body==r['summary']


def test_ai_failure_note_does_not_restore_technical_summary_or_hide_connection_issue():
    r=result();r['summary']='Timestral PM의 원본 결과입니다.'
    prefix='AI 응답 대기시간을 초과했습니다. 로컬에서 확인한 조건으로 검토합니다.'
    body,notes=message_sections(prefix+' '+r['summary'],question='미탐은?',result=r)
    assert 'Timestral' not in body and '2건 / 실제 해당 7건' in body
    assert notes[0]==prefix
    assert message_sections('다른 조건을 먼저 확인하세요.',result=r)==('다른 조건을 먼저 확인하세요.',[])
