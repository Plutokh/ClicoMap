from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.report_attachment import ReportInputError, ReportRow, _rows, calculation_question, page_range, read_report, selected_rows
from clicomap.assistant.sector_portfolio_question import PUBLIC_CONFIRM


REPORT_FIXTURE = Path(__file__).with_name('fixtures') / 'policy_attachment_intake.pdf'


def test_pdf_table_extracts_operational_units_and_preserves_page():
    rows = read_report(REPORT_FIXTURE.read_bytes(), pages=(2, 2))
    assert rows == tuple(ReportRow(2, value) for value in (
        '기존 사용량 800L', '변경 후 사용량 1,000L',
        '기존 VOC 함유량 350g/L', '변경 후 VOC 함유량 120g/L',
        '기존 배출분율 75%', '변경 후 배출분율 75%',
    ))
    assert list(_rows('배출 계수 ( g / kWh )\n 8\n가동률 (%) 60 90')) == ['배출 계수 8g/kWh']


def test_compound_transport_units_reach_both_pollutants_with_page_evidence(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.reporting.calculation_record import build

    layout = (
        '전환 대수 (대)\n300\n'
        '대당 연간 실제 대체 주행거리 (km / 년)\n12,000\n'
        '기존 이륜차 PM2.5 배출계수 (g/km) 0.00276\n'
        '기존 이륜차 NOx 배출계수 (g / km)\n0.03'
    )
    rows = [ReportRow(2,line) for line in _rows(layout)]
    assert [row.text for row in rows] == [
        '전환 대수 300대','대당 연간 실제 대체 주행거리 12,000km/년',
        '기존 이륜차 PM2.5 배출계수 0.00276g/km','기존 이륜차 NOx 배출계수 0.03g/km',
    ]
    question = calculation_question(
        '부산 사상구 배달 오토바이를 전기 이륜차로 전환할 때 PM2.5와 NOx 배기관 감축량을 계산해줘.',rows)
    candidates = {}

    def accept(_instructions,payload,_schema,**_options):
        candidates.update({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    state = respond(None,question,{'regions':[dict(code='26530',name='부산광역시 사상구')]},
                    use_llm=True,config=object(),today='2026-11-12')
    assert state['route']=='delivery_moto'
    assert candidates | {'per_vehicle_km':12_000,'factor_pm25':.00276,'factor_nox':.03} == candidates
    assert {row.page for row in selected_rows(question)} == {2}
    result = state['result']
    assert [row['value'] for row in result['metrics']]==pytest.approx([9.936,108])
    assert '12,000' in build(result)[1][0].expression


@pytest.mark.parametrize('check_ai', (False, True))
def test_report_widget_connects_only_selected_pdf_rows_to_ai(monkeypatch, check_ai):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.planning.municipal_context import unavailable
    from portfolio_support import resources

    data = resources()
    data['regions'].append(dict(code='48890', name='경상남도 합천군'))
    connection = provider.Connection('https://provider.invalid', 'test', 'test')
    calls = []

    def select(_instructions, payload, _schema, *, config, **_options):
        calls.append(payload)
        assert config == connection
        assert '운영비' not in payload['question'] and 'VOC' not in payload['question']
        assert {row['key']: row['value'] for row in payload['source_inputs']} == {
            'budget_million': 12, 'unit_support_krw': 600_000,
        }
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    upload = BytesIO(REPORT_FIXTURE.read_bytes())
    upload.name = REPORT_FIXTURE.name
    monkeypatch.setattr(ui, '_resources', lambda: (data, []))
    monkeypatch.setattr(ui, '_policy_context', lambda region: unavailable(region, '테스트 환경'))
    monkeypatch.setattr(provider, 'default_connection', lambda: connection)
    monkeypatch.setattr(provider, 'request_json', select)
    monkeypatch.setattr('streamlit.file_uploader', lambda *args, **kwargs: upload)
    app = AppTest.from_string(
        'from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=45,
    ).run()
    app.text_input(key='cw_report_page_range').set_value('1')
    app.button(key='cw_report_read').click().run()
    assert not app.exception
    picker = next(item for item in app.multiselect if item.label == '계산에 적용할 보고서 조건')
    assert len(picker.options) == 4
    picker.set_value([0, 1, 2]).run()
    next(item for item in app.text_area if item.label == '평가할 내용').set_value(
        '합천군에서 가정용 LNG 보일러 지원을 하면, 예산상 최대 몇 가구까지 지원할 수 있나요?',
    ).run()
    if check_ai:
        consent = next(item for item in app.checkbox if item.label == 'AI로 선택한 조건 확인')
        consent.check().run()
    app.button(key='cw_report_apply').click().run()
    assert not app.exception and len(calls) == int(check_ai)
    state = app.session_state['cw_state']
    assert state['clarification']['choices'] == [DESIGN_UNIT]
    assert [item['report_name'] for item in app.session_state['cw_transcript'] if 'report_name' in item] == [upload.name]
    if check_ai:
        assert state['extraction']['ai_updates'] == {'budget_million': 12, 'unit_support_krw': 600_000}
    next(button for button in app.button if button.label == DESIGN_UNIT).click().run()
    assert not app.exception
    assert app.session_state['cw_state']['result']['document']['conditional_quantity_upper'] == 20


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
    from clicomap.assistant.structured_retry import checklist

    budget = next(row for row in checklist(pending,data['regions']) if row[0].key=='budget_krw')
    assert budget[1:]==(12_000_000,'첨부 PDF · 8쪽')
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


def test_wrapped_boiler_plan_keeps_yearly_counts_distinct_from_budget_and_grant():
    from clicomap.assistant.report_attachment import report_readout

    output = ' ' * 11
    plan = ('<표 32> 건물 부문 연차별 이행계획\n'
            f'{output}2025      2026      2027~2028\n'
            f' 가정용{output}                        매년\n'
            f' 저녹스{output}10대       12대       매년\n'
            f' 보일러{output}보급       보급           14대\n'
            ' 보급')
    finance = ('<표 34> 건물 부문 재정투자 계획\n'
               '(단위: 백만원)\n'
               ' 구분        총 예산소요       계\n'
               f'{output}2025      2026\n'
               f' 가정용 저녹스{output}6        6         12\n'
               ' 보일러 보급')
    picks = [ReportRow(page, row) for page, table in ((80, plan), (81, finance))
             for row in _rows(table) if '년 연간' in row]
    assert [item.text.rsplit(' · ', 1)[1] for item in picks] == [
        '2025년 연간 지원 계획 10대', '2026년 연간 지원 계획 12대',
        '2027~2028년 연간 지원 계획 14대', '2025~2026년 연간 사업비 6백만원']
    wording = '보고서에서 2026년 보일러 대당 지원금과 몇 대 지원할 예정인지 알려줘.'
    answer = report_readout(calculation_question(wording, picks))
    assert '2026년 12대 (보고서 80쪽)' in answer
    assert '6,000,000원 ÷ 12대 = 약 500,000원' in answer
    assert '실제 지급 단가는 공고' in answer
    assert '500,000원' not in report_readout(calculation_question(wording, picks[:-1]))


def test_pdf_plan_column_and_year_scope_reach_the_existing_calculation(monkeypatch):
    from pypdf import PageObject

    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    table = ('사업명: 가정용 친환경 보일러 지원\n'
             '2025년 지원 계획 (대)\n10\n'
             '2024년 지원 예정: 7대\n'
             '2024~2026년 총 지원 계획: 30대\n'
             '2024년 실제 설치 대수: 6대\n'
             '사업 예산: 600만원')
    monkeypatch.setattr(PageObject, 'extract_text', lambda *args, **kwargs: table)
    rows = read_report(REPORT_FIXTURE.read_bytes(), pages=(2, 2))
    assert [row.text for row in rows] == [
        '사업명: 가정용 친환경 보일러 지원', '2025년 지원 계획 10대',
        '2024년 지원 예정: 7대', '2024~2026년 총 지원 계획: 30대',
        '2024년 실제 설치 대수: 6대', '사업 예산: 600만원',
    ]

    def approve(_instructions, payload, _schema, **_options):
        assert {row['key']: row['value'] for row in payload['source_inputs']} == {
            'boiler_quantity': 10, 'budget_million': 6,
        }
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', approve)
    config = provider.Connection('https://provider.invalid', 'test', 'test')
    data = resources()
    question = '서울 강남구 2025년 가정용 LNG 보일러 대당 지원금이 60만원이면 예산상 최대 몇 대 지원할 수 있나요?'
    draft = respond(None, calculation_question(question, rows), data, today='2026-12-06', use_llm=True, config=config)
    assert draft['clarification']['choices'] == [DESIGN_UNIT]
    assert draft['extraction']['ai_updates']['boiler_quantity'] == 10
    initial = respond(draft, DESIGN_UNIT, data, today='2026-12-06')
    updated = respond(initial, '예산만 480만원으로 바꿔줘요.', data, today='2026-12-06')['result']
    assert updated['document']['conditional_quantity_upper'] == 8
    assert updated['document']['requested_plan']['quantity'] == 10
    assert [(row['page'], row['text']) for row in evidence(updated) if row['key'] == 'plan_quantity'] == [
        (2, '2025년 지원 계획 10대'),
    ]


def test_pdf_multi_year_totals_and_other_year_plans_do_not_fill_annual_quantity():
    from clicomap.assistant.capacity_intake import extract
    from clicomap.assistant.report_attachment import report_readout
    from portfolio_support import resources

    rows = (ReportRow(8, '2024년 보일러 지원 계획: 7대'),
            ReportRow(9, '2024~2026년 보일러 총 지원 계획: 30대'),
            ReportRow(9, '사업 예산: 600만원'))
    question = '서울 강남구 2025년 가정용 LNG 보일러 대당 지원금이 60만원이면 예산상 최대 몇 대 지원할 수 있나요?'
    stated = calculation_question(question, rows)
    draft = respond(None, stated, resources(), today='2026-12-06')
    assert 'boiler_quantity' not in draft['fields']

    factual = calculation_question('보고서에서 2025년 보일러를 몇 대 지원할 계획인가요?', rows)
    assert report_readout(factual) == '2025년 지원 계획 대수를 확인하려면 그 해의 계획이 적힌 행을 선택해 주세요.'
    current = (*rows, ReportRow(10, '2025년 보일러 지원 계획: 10대'), ReportRow(11, '2025년 보일러 지원 계획: 11대'))
    draft = respond(None, calculation_question(question, current), resources(), today='2026-12-06')
    assert not draft['result'] and draft['pending_recheck']['keys'] == ['boiler_quantity']
    fields, roles = extract(calculation_question('지원 계획 10대에서 12대를 검토하면 몇 대까지 가능해요?', current))
    assert roles['role_rechecks'] == ['boiler_quantity'] and 'boiler_quantity' not in fields


@pytest.mark.parametrize('wording', ('보일러 지원 계획: 총 10대', '보일러 10대를 지원할 예정'))
def test_pdf_prose_plan_uses_the_same_quantity_roles_as_typed_input(wording):
    from clicomap.assistant.report_attachment import support_plan_candidate

    rows = [ReportRow(5, line) for line in _rows(wording)]
    question = calculation_question('보고서에 있는 보일러 지원 계획은 몇 대인가요?', rows)
    assert support_plan_candidate(question)['value'] == 10


def test_program_year_limits_report_budget_and_rate_before_ai_binding(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.assistant.extraction_grounding import grounded_numeric
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    published_earlier = [ReportRow(3, '2024년 사업 예산: 720만원'), ReportRow(3, '2024년 대당 지원금: 80만원')]
    current_year = [ReportRow(4, '2025년 사업 예산: 600만원'), ReportRow(4, '2025년 대당 지원금: 60만원')]
    question = '서울 강남구 가정용 LNG 보일러를 2025년에 예산상 최대 몇 대 지원할 수 있나요?'
    data = resources()

    def approve(_instructions, payload, _schema, **_options):
        assert '720만원' not in payload['question'] and '80만원' not in payload['question']
        assert {row['key']: row['value'] for row in payload['source_inputs']} == {
            'budget_million': 6, 'unit_support_krw': 600_000,
        }
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', approve)
    config = provider.Connection('https://provider.invalid', 'test', 'test')
    authored = calculation_question(question, [*published_earlier, *current_year])
    draft = respond(None, authored, data, today='2026-12-06', use_llm=True, config=config)
    assert draft['clarification']['choices'] == [DESIGN_UNIT]
    assert draft['extraction']['message'] == authored
    assert not grounded_numeric('budget_million', 7.2, '2024년 사업 예산: 720만원 (보고서 3쪽)', authored)
    assert grounded_numeric('budget_million', 6, '2025년 사업 예산: 600만원 (보고서 4쪽)', authored)
    result = respond(draft, DESIGN_UNIT, data, today='2026-12-06')['result']
    assert result['document']['conditional_quantity_upper'] == 10
    assert {(row['key'], row['page'], row['same']) for row in evidence(result)} == {
        ('budget', 4, True), ('unit_support', 4, True),
    }

    unavailable = respond(None, calculation_question(question, published_earlier), data, today='2026-12-06')
    assert 'unit_support_krw' not in unavailable['fields'] and 'budget_million' not in unavailable['fields']
    assert unavailable['result'] is None


@pytest.mark.parametrize('manual_budget', (False, True))
def test_report_year_change_reuses_selected_rows_and_keeps_manual_budget(monkeypatch, manual_budget):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.assistant.interpretation import create
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    rows = [ReportRow(3, value) for value in (
        '2024년 사업 예산: 720만원','2024년 대당 지원금: 80만원','2024년 보일러 지원 계획: 7대')]
    rows += [ReportRow(4, value) for value in (
        '2025년 사업 예산: 600만원','2025년 대당 지원금: 60만원','2025년 보일러 지원 계획: 10대')]
    wording = '서울 강남구 2025년 가정용 LNG 보일러는 예산상 최대 몇 대 지원할 수 있나요?'
    data = resources()
    initial = respond(respond(None,calculation_question(wording,rows),data,today='2026-12-06'),DESIGN_UNIT,data,today='2026-12-06')
    if manual_budget:
        initial = respond(initial,'예산은 480만원으로 바꿔줘.',data,today='2026-12-06')
    assert initial['result']['document']['conditional_quantity_upper'] == (8 if manual_budget else 10)

    def approve(_instructions, payload, _schema, **_options):
        source, = payload['source_inputs']
        assert (source['key'],source['value'],source['quote'])==('year',2024,'2024년')
        return {'input_ids': [source['id']]}

    monkeypatch.setattr(provider,'request_json',approve)
    question = '2024년 자료 기준으로 바꿔줘.'
    updated = respond(initial,question,data,today='2026-12-06',use_llm=True,config=provider.Connection('https://provider.invalid','test','test'))
    result = updated['result']
    assert result['document']['conditional_quantity_upper'] == (6 if manual_budget else 9)
    assert result['document']['requested_plan']['quantity'] == 7
    assert updated['fields']['unit_support_krw'] == 800_000
    assert updated['messages'][-2]['content'] == question
    proof = evidence(result)
    assert {(row['key'],row['page'],row['same']) for row in proof} == {
        ('budget',3,not manual_budget),('unit_support',3,True),('plan_quantity',3,True),
    }
    assert create(result,calculation_source(updated,result)['extraction'])['input_fields']['year']==2024
    reversed_year = respond(updated,'2025년 자료 기준으로 다시 바꿔줘.',data,today='2026-12-06')
    assert reversed_year['result']['document']['conditional_quantity_upper'] == (8 if manual_budget else 10)


def test_missing_report_year_asks_only_for_absent_rate_then_recalculates():
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from portfolio_support import resources

    rows = [ReportRow(3, value) for value in ('2024년 사업 예산: 720만원','2024년 보일러 지원 계획: 7대')]
    rows += [ReportRow(4, value) for value in (
        '2025년 사업 예산: 600만원','2025년 대당 지원금: 60만원','2025년 보일러 지원 계획: 10대')]
    data=resources()
    wording='서울 강남구 2025년 가정용 LNG 보일러는 예산상 최대 몇 대 지원할 수 있나요?'
    initial=respond(respond(None,calculation_question(wording,rows),data,today='2026-12-06'),DESIGN_UNIT,data,today='2026-12-06')
    pending=respond(initial,'2024년 자료 기준으로 바꿔줘.',data,today='2026-12-06')
    assert pending['result'] is None and pending['pending_recheck']['keys']==['unit_support_krw']
    assert pending['fields']['budget_million']==7.2 and pending['fields']['boiler_quantity']==7
    assert 'unit_support_krw' not in pending['fields']
    answer=respond(pending,'80만원이에요.',data,today='2026-12-06')
    assert answer['result']['document']['conditional_quantity_upper']==9
    assert answer['result']['document']['requested_plan']['quantity']==7


def test_selected_boiler_plan_reaches_capacity_and_survives_budget_edits(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    data = resources()
    data['regions'].append(dict(code='42720', name='강원특별자치도 홍천군'))
    chosen = [ReportRow(80,'가정용 저녹스 보일러 보급 · 2025~2034년 연간 지원 계획 10대'),
              ReportRow(81,'가정용 저녹스 보일러 보급 · 2025~2029년 연간 사업비 6백만원')]
    calls = []

    def verify(_instructions, payload, _schema, **_kwargs):
        candidates = payload['source_inputs']
        calls.append({row['key'] for row in candidates})
        return dict(input_ids=[row['id'] for row in candidates])

    monkeypatch.setattr(provider,'request_json',verify)
    config = provider.Connection('https://provider.invalid','test','test')
    question = '홍천군 2025년 가정용 LNG 보일러를 대당 지원금 60만원으로 보면 예산상 최대 몇 대 지원할 수 있어?'
    state = respond(None,calculation_question(question, chosen),data,today='2026-12-06',use_llm=True,config=config)
    assert state['fields']['year'] == 2025 and state['fields']['boiler_quantity'] == 10
    assert {'budget_million','boiler_quantity'} <= calls[0]
    state = respond(state,DESIGN_UNIT,data,today='2026-12-06')
    assert state['result']['document']['requested_plan']['quantity'] == 10
    revised = respond(state,'예산은 480만원으로 바꿔줘.',data,today='2026-12-06')
    result = revised['result']
    assert result['document']['conditional_quantity_upper'] == 8
    assert result['document']['requested_plan']['quantity'] == 10
    assert result['document']['requested_plan']['fund_gaps'][0]['gap_krw'] == 1_200_000
    assert {(row['key'], row['page'], row['same']) for row in evidence(result)} == {
        ('budget',81,False),('plan_quantity',80,True)}
    def render_summary(result):
        from clicomap.dashboard.compact_review_board import capacity
        from clicomap.planning.municipal_context import unavailable
        from clicomap.reporting.municipal_brief import create

        capacity(create(result,unavailable('42720','화면 구성 확인')),summary_only=True)

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(render_summary,args=(result,),default_timeout=45).run()
    assert not app.exception
    assert [(metric.label,metric.value) for metric in app.metric] == [
        ('계획 지원 대수','10대'),('대당 지원금','600,000원'),('예산상 지원 물량 상한','8대')]
    changed_plan = respond(revised,'지원 계획 물량은 12대로 바꿔줘.',data,today='2026-12-06')
    assert changed_plan['result']['document']['requested_plan']['quantity'] == 12
    assert changed_plan['result']['document']['conditional_quantity_upper'] == 8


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
    from clicomap.assistant.structured_retry import checklist

    budget = next(row for row in checklist(changed,data['regions']) if row[0].key=='budget_krw')
    assert budget[1:]==(15_000_000,'사용자 입력')
    assert {(row['key'],row['value'],row['same']) for row in evidence(changed['result'])}=={
        ('budget','15,000,000원',False),('unit_support','600,000원/대',True)}
    assert initial['result']['document']['conditional_quantity_upper']==20
    for question in ('현재 계산의 예산의 출처를 알려줘.', '공공지원 합계 예산의 입력 원문을 보여줘.'):
        viewed=respond(changed,question,data,today='2026-12-03')
        assert viewed['extraction']['read_only'] and viewed['result']==changed['result']
        reply=viewed['messages'][-1]['content']
        for part in ('15,000,000원','12,000천원','예산을 1500만원으로 늘리고','보고서 8쪽'):
            assert part in reply


def test_pdf_followup_saves_verified_budget_and_rate_with_attachment(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.capacity_intake import DESIGN_UNIT
    from clicomap.assistant.extraction_grounding import grounded_numeric
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore, new_id
    from clicomap.planning.municipal_context import unavailable
    from clicomap.reporting.report_input_record import evidence
    from portfolio_support import resources

    data=resources()
    data['regions'].append(dict(code='48890',name='경상남도 합천군'))
    config=provider.Connection('https://provider.invalid','test','test')
    question=calculation_question(
        '경상남도 합천군에서 가정용 LNG 보일러 지원을 같은 조건으로 설계하면 예산으로 최대 몇 가구를 지원할 수 있어? 재정 상한만 봐줘.',
        [ReportRow(8,'가정용 저녹스 보일러 지원사업 · 세부사업 예산 12,000천원'),
         ReportRow(8,'저녹스 보일러 지원사업 · 대당 지원금 600,000원')])
    wording='대당 지원금 50만원, 총예산 1500만원으로 바꿔줘.'
    filename='hapcheon-budget-2024.pdf'
    owner,thread=new_id(),new_id()
    store=HistoryStore()

    def select(_instructions,payload,_schema,**_kwargs):
        rows=payload['source_inputs']
        assert {row['key']:row['value'] for row in rows}=={'budget_million':15,'unit_support_krw':500_000}
        return dict(input_ids=[row['id'] for row in rows])

    monkeypatch.setattr(provider,'request_json',select)
    monkeypatch.setattr(ui,'_policy_context',lambda region:unavailable(region,'테스트 환경'))
    app=AppTest.from_string(
        'import streamlit as st\nfrom clicomap.dashboard.conversation_workspace import _send, _chat_feed\n'
        'data, config, question, confirmation, edit, filename = st.session_state["setup"]\n'
        'if st.button("문서로 평가"): _send(question, data, None, False, report_name=filename)\n'
        'if st.button("확정"): _send(confirmation, data, None, False)\n'
        'if st.button("변경"): _send(edit, data, config, True)\n'
        '_chat_feed(st.session_state["cw_state"])', default_timeout=45)
    app.session_state['setup']=data,config,question,DESIGN_UNIT,wording,filename
    app.session_state['cw_state']=ui.new_state()
    app.session_state['cw_transcript']=[]
    app.session_state['cw_history_store']=store
    app.session_state['cw_history_owner']=owner
    app.session_state['cw_thread_id']=thread
    app.run()
    app.button[0].click().run()
    assert not app.exception
    assert [message.name for message in app.get('chat_message')]==['user','assistant']
    assert any('cw-message-purpose">조건 확인' in node.proto.body for node in app.get('html'))
    assert not any('cw-message-label' in node.proto.body for node in app.get('html'))
    app.button[1].click().run()
    assert not app.exception
    original=store.load(owner,thread)
    assert original['state']['result']['document']['conditional_quantity_upper']==20
    app.button[2].click().run()
    assert not app.exception
    updated=store.load(owner,thread)
    result=updated['state']['result']
    assert result['document']['conditional_quantity_upper']==30
    assert result['document']['request']['unit_support_krw']==500_000
    trace=next(reversed(updated['reviews'].values()))['interpretation']
    assert trace['interpreter']=='compatible_llm' and trace['ai_updates']=={'budget_million':15,'unit_support_krw':500_000}
    assert {(row['key'],row['same']) for row in evidence(result)}=={('budget',False),('unit_support',False)}
    assert [msg['report_name'] for msg in updated['transcript'] if 'report_name' in msg]==[filename]
    assert updated['transcript'][1]['is_clarification'] is True
    assert 'is_clarification' not in updated['transcript'][-1]
    assert any('첨부 PDF · '+filename in node.proto.body for node in app.get('html'))
    assert not grounded_numeric('unit_support_krw',15_000_000,'총예산 1500만원으로 바꿔줘.',wording)
    assert not grounded_numeric('unit_support_krw',50,'대당 지원금 50만원',wording)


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
