from io import BytesIO

import pytest
from pypdf import PdfWriter
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.report_attachment import ReportInputError, ReportRow, _rows, calculation_question, page_range, read_report, selected_rows
from clicomap.assistant.sector_portfolio_question import PUBLIC_CONFIRM


def test_header_units_and_distinct_page_options_reach_the_model():
    assert list(_rows('총사업비 예산 (백만원)\n100\n운영비 9,500만원'))==['총사업비 예산 100백만원','운영비 9,500만원']
    rows=[ReportRow(1,'사업명: 산업 방지시설과 도로 먼지 저감'),ReportRow(1,'사업지역: 울산 남구'),
          ReportRow(1,'사업 기간: 2027년 1월부터 1년간'),ReportRow(1,'총사업비 예산: 1억원'),
          ReportRow(2,'총사업비 예산: 9,500만원')]
    intent='국내 공개자료로 산업 방지시설과 도로 먼지 저감을 비교해줘. 직접 PM10 감축량을 최대화하고 싶어.'
    resources={'regions':[dict(code='31140',name='울산광역시 남구')]}
    question=calculation_question(intent,[row for row in rows if row.page==1])
    assert question.index('총사업비')<question.index('산업 방지시설') and '9,500만원' not in question
    draft=respond(None,question,resources,today='2026-12-03')
    assert draft['clarification']['choices']==[PUBLIC_CONFIRM]
    result=respond(draft,PUBLIC_CONFIRM,resources,today='2026-12-03')['result']
    assert result['document']['request']['budget_krw'][0]==100_000_000
    assert result['document']['request']['goal']=='PM10'
    conflicting=respond(None,calculation_question(intent,rows),resources,today='2026-12-03')
    assert not conflicting['result'] and '서로 다른 값' in conflicting['messages'][-1]['content']


def test_missing_text_encrypted_or_invalid_pdfs_have_distinct_messages():
    with pytest.raises(ReportInputError,match='PDF 사업보고서'):
        read_report(b'not a PDF')
    with pytest.raises(ReportInputError,match='텍스트'):
        file=BytesIO()
        writer=PdfWriter()
        writer.add_blank_page(width=72,height=72)
        writer.write(file)
        read_report(file.getvalue())
    with pytest.raises(ReportInputError,match='암호'):
        file=BytesIO()
        writer.encrypt('example')
        writer.write(file)
        read_report(file.getvalue())


def test_budget_table_with_header_units_and_inclusive_months():
    lines='사업지역       울산 남구\n사업명       산업 방지시설과 도로 먼지 저감\n사업 기간       2027.01 ~ 2027.12\n총사업비 (백만원)       100'
    assert list(_rows(lines))==['사업지역 울산 남구','사업명 산업 방지시설과 도로 먼지 저감',
                                '사업 기간 2027.01 ~ 2027.12','총사업비 100백만원']
    rows=[*(ReportRow(1,row) for row in _rows(lines)),ReportRow(2,'총사업비 95백만원')]
    intent='국내 공개자료로 두 정책을 비교하고 직접 PM10 감축량을 최대화하고 싶어.'
    resources={'regions':[dict(code='31140',name='울산광역시 남구')]}
    for budget_page,budget in ((1,100_000_000),(2,95_000_000)):
        picked=[row for row in rows if not row.text.startswith('총사업비') or row.page==budget_page]
        pending=respond(None,calculation_question(intent,picked),resources,today='2026-12-03')
        assert pending['clarification']['choices']==[PUBLIC_CONFIRM]
        stored=respond(pending,PUBLIC_CONFIRM,resources,today='2026-12-03')['result']['document']['request']
        assert (sum(stored['budget_krw']),stored['start'],stored['months'])==(budget,'2027-01',12)
    conflict=respond(None,calculation_question(intent,rows),resources,today='2026-12-03')
    assert not conflict['result'] and '예산에 서로 다른 값' in conflict['messages'][-1]['content']
def test_report_preview_requires_selection_and_a_validated_question():
    with pytest.raises(ReportInputError,match='하나 이상'):
        calculation_question('평가 질문',[])
    with pytest.raises(ReportInputError,match='질문'):
        calculation_question('',[ReportRow(1,'총예산 1억원')])


def test_report_page_range_preserves_the_original_pdf_page(monkeypatch):
    from pypdf import PageObject

    document=BytesIO()
    writer=PdfWriter()
    for _ in range(84):
        writer.add_blank_page(width=72,height=72)
    writer.write(document)
    data=document.getvalue()
    with pytest.raises(ReportInputError,match='80쪽'):
        read_report(data)
    with pytest.raises(ReportInputError,match='1~84'):
        read_report(data,pages=page_range('85'))
    with pytest.raises(ReportInputError,match='범위'):
        page_range('58-57')
    monkeypatch.setattr(PageObject,'extract_text',lambda *_args,**_kwargs:'사업 예산: 1억원')
    row,=read_report(data,pages=page_range('83'))
    assert row.page==83
    assert selected_rows(calculation_question('예산 상한 알려줘',[row]))==(row,)


def test_public_report_layout_distinguishes_years_and_a_monitoring_project():
    text=('m 사업기간     : 2025년 1월 ~ 12월\n'
          'm 예 산 액 : 21,600 천원(국비 12,000, 도비3,840, 군비 5,760), 자부담(10%)\n'
          'm 사업내용 : 소규모 사업장의 노후 방지시설 사물인터넷 (IoT) 측정기기 부착\n'
          '연도     사업비(천원)                     사업장명\n'
          '  2024    95,562(13개소)사업장 목록')
    found=list(_rows(text))
    assert found[:3]==['2024년 추진현황 · 사업비 95,562천원 · 13개소','사업기간: 2025년 1월 ~ 2025년 12월','예산액: 21,600천원']
    rows=[ReportRow(57,row) for row in found if row.startswith(('사업기간:','예산액:','사업내용:'))]
    for wording in ('경남 합천군 사업의 IoT 측정기기 부착이 직접 PM10을 얼마나 줄였어?',
                    '사업보고서에 있는 정책의 비용과 기대 감축효과를 비교해줘.'):
        state=respond(None,calculation_question(wording,rows),{'regions':[]},today='2026-12-03')
        assert state['result'] is None and '보고서 57쪽' in state['messages'][-1]['content']
        assert '배출가스 유량' in state['messages'][-1]['content']


def test_annual_table_keeps_calendar_columns_and_reported_payment_separate():
    overview=('○ 사업기간 : 2025. 1. ~ 12.\n'
              '○ 사업비 : 590,400천원 (국 328,000 시 131,200 구 131,200)\n'
              '○ 지원내용\n- 사물인터넷(IoT) 측정기기 설치 비용 지원\n'
              '○ 준공심사 사업장 보조금 지급(132개소, 583,794천원)')
    header='구  분   계    기투자    소계    2022    2023    2024    2025    2026    임기후'
    half_years=(' '*header.index('2022')+'하반기').ljust(header.index('2026'))+'상반기'
    financial=('□ 연도별 집행액\n(단위:백만원)\n 임기내\n'
               f'{header}\n{half_years}\n'
               '계  계획  37026   21023    16003   6000   4740   1663.2   3600   -   -\n'
               '    집행  32256   21283    10973   5704   5269.4   1708.5   714   -   -\n'
               '국비  계획  18532   10522   8010   3000   2370   840   1800   -   -')
    from clicomap.assistant.report_attachment import report_readout

    totals=list(_rows(financial))
    assert totals==[
        f'{year} 연도별 집행액 표 · {role} {value}백만원'
        for role,values in [('계획액',['6000','4740','1663.2','3600']),('집행액',['5704','5269.4','1708.5','714'])]
        for year,value in zip(('2022년 하반기','2023년','2024년','2025년'),values)
    ]
    assert not list(_rows(financial.replace('(단위:백만원)','')))
    assert not list(_rows(financial.replace('1663.2   3600','3600')))
    rows=[*(ReportRow(1,row) for row in _rows(overview)),*(ReportRow(3,row) for row in totals)]
    assert rows[0]==ReportRow(1,'사업기간: 2025년 1월 ~ 2025년 12월')
    assert list(_rows('사업기간: 2025. 11. ~ 2026. 2.'))==['사업기간: 2025년 11월 ~ 2026년 2월']
    assert not list(_rows('사업기간: 2025. 11. ~ 2.'))
    for intent in ('이 사업 개요의 연간 사업비와 실제 지급액을 각각 알려줘.',
                   '사업보고서에 있는 정책의 비용과 기대 감축효과를 비교해줘.'):
        answer=report_readout(calculation_question(intent,rows))
        assert all(term in answer for term in ('590,400천원 (보고서 1쪽)','132개소, 583,794천원'))
        assert '3600백만원' not in answer and '714백만원' not in answer
    assert '배출가스 유량' in answer
    assert report_readout(calculation_question('사업비와 지급액을 가정해서 다시 계산해줘.',rows)) is None


def test_amendment_table_identifies_the_increment_without_changing_its_unit():
    text=('□ 재원투자계획 (단위: 천원)\n구 분       2024년    2025년\n'
          '(기준보조율) 최종예산(A) 계 기정액(C) 금회요구액(D) 2026년(E)\n'
          '                       (B=C+D)\n'
          '계    540,000   674,400    576,000    98,400   0\n'
          '사업기간 : 2025. 8. ∼ 2025. 12.')
    found=list(_rows(text))
    assert found==[
        '2024년 재원투자계획 · 최종예산 540,000천원',
        '2025년 재원투자계획 · 추경 반영 합계 674,400천원',
        '2025년 재원투자계획 · 기정액 576,000천원',
        '2025년 재원투자계획 · 금회 추경 요구액 98,400천원',
        '2026년 재원투자계획 · 계획액 0천원',
        '사업기간: 2025년 8월 ~ 2025년 12월',
    ]
    assert list(_rows(text.replace('674,400','674,000')))==found[-1:]


def test_fiscal_sheet_math_is_verified_and_connected_to_support_capacity(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    text=('단위: 기후변화대책강구             (단위:천원)\n'
          '부서ㆍ정책ㆍ세부사업ㆍ편성목       예산액   전년도   비교증감\n'
          '가정용 저녹스 보일러 지원사업   12,000   16,000   △4,000\n'
          '○저녹스 보일러 지원사업\n'
          '600,000원*20대             12,000\n'
          '○차량 지원사업\n'
          '2,000,000원*4대            9,000')
    rows=[ReportRow(8,row) for row in _rows(text)]
    assert [row.text for row in rows]==['가정용 저녹스 보일러 지원사업 · 세부사업 예산 12,000천원',
        '저녹스 보일러 지원사업 · 대당 지원금 600,000원','저녹스 보일러 지원사업 · 예산상 사업량 20대']
    question=calculation_question('경남 합천군에서 같은 조건으로 가정용 LNG 보일러를 지원하면 최대 몇 가구를 지원할 수 있어?',rows[:2])
    data=resources()
    data['regions'].append(dict(code='48890',name='경상남도 합천군'))
    def select_source(_instructions,payload,_schema,**_kwargs):
        candidates=payload['source_inputs']
        assert {row['key'] for row in candidates}=={'budget_million','unit_support_krw'}
        assert all(row['quote'].endswith('(보고서 8쪽)') and row['quote'] in question for row in candidates)
        return dict(input_ids=[row['id'] for row in candidates])

    monkeypatch.setattr(provider,'request_json',select_source)
    config=provider.Connection('https://provider.invalid','test','test')
    pending=respond(None,question,data,today='2026-12-03',use_llm=True,config=config)
    assert pending['interpreter']=='compatible_llm'
    assert pending['extraction']['ai_updates']=={'budget_million':12,'unit_support_krw':600_000}
    assert pending['clarification']['choices']==[DESIGN_UNIT]
    result=respond(pending,DESIGN_UNIT,data,today='2026-12-03')['result']
    assert result['document']['conditional_quantity_upper']==20
    assert {(row['key'],row['value'],row['page'],row['same']) for row in evidence(result)}=={
        ('budget','12,000,000원',8,True),('unit_support','600,000원/대',8,True)}


def test_capacity_blocks_other_program_budget_and_recovers_without_discarding_the_rate():
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    rows=[ReportRow(8,'가정용 저녹스 보일러 지원사업 · 세부사업 예산 12,000천원'),
          ReportRow(8,'저녹스 보일러 지원사업 · 대당 지원금 600,000원'),
          ReportRow(8,'소규모사업장 방지시설 설치 지원사업 · 세부사업 예산 115,000천원')]
    intent='서울 강남구에서 가정용 LNG 보일러를 지원하면 최대 몇 가구까지 가능해?'
    for selected in (rows,rows[1:]):
        state=respond(None,calculation_question(intent,selected),resources(),today='2026-12-03')
        assert not state['result'] and state['fields']['unit_support_krw']==600_000
        assert '다른 사업에 속합니다' in state['clarification']['prompt'] and '8쪽' in state['clarification']['prompt']
        assert 'budget_million' not in state['fields'] and '115,000천원' not in state['question']
        state=respond(state,'보일러만 검토해줘.',resources(),today='2026-12-03')
        assert not state['result'] and 'budget_million' not in state['fields']
        state=respond(state,'보일러 지원 예산은 1,200만원이에요.',resources(),today='2026-12-03')
        assert state['clarification']['choices']==[DESIGN_UNIT]
        finished=respond(state,DESIGN_UNIT,resources(),today='2026-12-03')['result']
        assert finished['document']['conditional_quantity_upper']==20
        assert all('115,000천원' not in row['text'] for row in evidence(finished))
        assert any(row['key']=='unit_support' and row['same'] for row in evidence(finished))


def test_capacity_report_followup_offers_only_changed_roles_and_keeps_both_original_values(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    rows=[ReportRow(8,'가정용 저녹스 보일러 지원사업 · 세부사업 예산 12,000천원'),
          ReportRow(8,'저녹스 보일러 지원사업 · 대당 지원금 600,000원')]
    data=resources()
    draft=respond(None,calculation_question('서울 강남구 가정용 LNG 보일러를 더 지원하면 최대 몇 가구를 지원할 수 있어?',rows),
                  data,today='2026-12-03')
    initial=respond(draft,DESIGN_UNIT,data,today='2026-12-03')
    wording='예산을 1500만원으로 늘리고 대당 60만원은 유지해줘.'

    def choose(_instructions,payload,_schema,**_kwargs):
        source,=payload['source_inputs']
        assert source['key']=='budget_million' and source['quote']=='예산을 1500만원으로 늘리고'
        return dict(input_ids=[source['id']])

    monkeypatch.setattr(provider,'request_json',choose)
    changed=respond(initial,wording,data,today='2026-12-03',use_llm=True,
                    config=provider.Connection('https://provider.invalid','test','test'))
    assert changed['interpreter']=='compatible_llm' and changed['extraction']['ai_updates']=={'budget_million':15}
    assert changed['result']['document']['conditional_quantity_upper']==25
    assert {(row['key'],row['value'],row['same']) for row in evidence(changed['result'])}=={
        ('budget','15,000,000원',False),('unit_support','600,000원/대',True)}
    assert initial['result']['document']['conditional_quantity_upper']==20
    for question in ('현재 계산의 예산의 출처를 알려줘.', '공공지원 합계 예산의 입력 원문을 보여줘.'):
        viewed=respond(changed,question,data,today='2026-12-03')
        assert viewed['extraction']['read_only'] and viewed['result']==changed['result']
        reply=viewed['messages'][-1]['content']
        for part in ('15,000,000원','12,000천원','예산을 1500만원으로 늘리고','보고서 8쪽'):
            assert part in reply


def test_selected_report_pages_remain_visible_but_do_not_replace_revised_inputs():
    rows=[ReportRow(1,'사업지역: 울산 남구'),ReportRow(2,'사업 기간: 2027년 1월부터 1년간'),
          ReportRow(3,'총사업비 예산: 1억원')]
    intent='국내 공개자료로 산업 방지시설과 도로 먼지 저감을 비교해줘. 직접 PM10 감축량을 최대화하고 싶어.'
    question=calculation_question(intent,rows)
    assert list(selected_rows(question+'\n예산: 9,500만원 (보고서 40쪽)'))==rows
    resources={'regions':[dict(code='31140',name='울산광역시 남구')]}
    draft=respond(None,question,resources,today='2026-12-03')
    original=respond(draft,PUBLIC_CONFIRM,resources,today='2026-12-03')
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                            'render(st.session_state["report_state"])',default_timeout=45)
    app.session_state['report_state']=original
    app.run()
    assert not app.exception
    panel=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    for text in ('100,000,000원 · 보고서 3쪽과 일치','울산광역시 남구 · 보고서 1쪽과 일치','2027-01 · 보고서 2쪽과 일치',
                 '78,645,443 + 10 × 1,956,750','10 × 41.09048','98,212,943원','410.905 kg','공개자료 기반 대용 추정'):
        assert text in panel

    changed=respond(original,'같은 조건에서 예산을 9,500만원으로 바꿔줘.',resources,today='2026-12-03')
    assert sum(changed['result']['document']['request']['budget_krw'])==95_000_000
    app.session_state['report_state']=changed
    app.run()
    assert not app.exception
    panel=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '95,000,000원 · 보고서 3쪽과 달라진 현재 값' in panel
    looked=respond(changed,'예산의 출처를 알려줘.',resources,today='2026-12-03')
    assert looked['result']==changed['result'] and looked['extraction']['read_only']
    assert '95,000,000원' in looked['messages'][-1]['content'] and '보고서 3쪽' in looked['messages'][-1]['content']
