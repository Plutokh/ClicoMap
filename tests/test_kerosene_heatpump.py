import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build as record_for
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'51110','name':'강원특별자치도 춘천시'}, {'code':'51130','name':'강원특별자치도 원주시'}]
OPEN = '강원 춘천시입니다. 난방용 등유 보일러를 공기열 히트펌프로 바꾸려 합니다. 영하 10도 부근에서도 전기 사용을 포함한 미세먼지 저감이 유지될까요?'
YEARS = '2027년과 2030년 전력 배출계수를 따로 적용하고 싶어요.'
BOILER = '기존 등유 보일러 효율 80%, 저위발열량 기준, 기존 등유 보일러 난방출력 16kW. 보조 등유 보일러 가동, 추가 보조전력 15kWh.'
COLD = '한파 15일, 한파 난방시간 150h, 한파 평균 난방부하 12kW, 한파 출수온도 35℃. 한파 HU091MR 공개 성능표 적용.'
NOX = '황 0.001% 국내 등유 난방시설 NOx 계수 적용.'
GRID = '2027년 소비단 전력 NOx 배출계수 0.40g/kWh, 2030년 소비단 전력 NOx 배출계수 0.25kg/MWh.'
ANNUAL = '한파와 일반 난방이 연간 난방 전체입니다. 일반 난방 난방시간 900h, 일반 난방 평균 난방부하 5kW. 일반 난방 외기온도 7℃, 일반 난방 출수온도 35℃, 일반 난방 HU091MR 공개 성능표 적용.'
COST = '등유 단가 1400원/L, 추가 전력 유효단가 200원/kWh. 가구 난방비도 보여주세요.'
MONTH = '2025년 1월, 월 등유 구매량 480L, 월초 재고 42L, 월말 재고 80L, 난방 외 등유 사용량 12L.'


def walk(*turns, state=None):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS})
    return state


def work(state):
    return state['result']['document']['work']


def test_public_reference_conditions_and_grid_years_stay_separate():
    start = walk(OPEN,YEARS,BOILER,COLD,NOX)
    assert start['fields']['cold_temperature']==-10
    assert 'grid' in work(start)['missing']
    assert work(start)['threshold']>0
    assert work(start)['segments']['cold']['kw']==pytest.approx(8.55)
    assert work(start)['segments']['cold']['cop']==pytest.approx(2.52625)
    state = walk(GRID,state=start)
    result = state['result']
    row = work(state)
    segment = row['segments']['cold']
    assert segment['backup']==pytest.approx(517.5)
    assert segment['heat']==pytest.approx(1800)
    expected_kwh = 1282.5/2.52625+15
    expected_saved = 1282.5/(34.1/3.6*0.8)
    assert row['fuel']['electricity']==pytest.approx(expected_kwh)
    assert row['emissions']['2027']['reduction']==pytest.approx((expected_saved*2.16-expected_kwh*.4)/1000)
    assert row['emissions']['2030']['power']==pytest.approx(expected_kwh*.25/1000)
    assert not state['clarification']
    assert [item['해당 일수'] for item in result['tables']['춘천 관측 · 일평균기온 −10℃ 이하']]==[4,2,2]
    assert [item['결측일'] for item in result['tables']['춘천 관측 · 일평균기온 −10℃ 이하']]==[0,3,3]
    assert method_for(result)=='kerosene_heatpump'
    validate_result(result)
    assert record_for(result)
    requested = walk(COST,'가구 난방비와 전력 공급부문의 NOx를 각각 보여주세요.',state=state)['result']
    assert [item['label'] for item in requested['metrics'][:3]]==[
        '한파 구간 가구 난방 변동비 감소','2027년 전력 공급 NOx 추가 배출','2030년 전력 공급 NOx 추가 배출']


def test_annual_backup_cost_and_species_changes_require_correct_dependencies():
    start = walk(OPEN,BOILER,COLD,NOX,'2027년 소비단 전력 NOx 배출계수 0.40g/kWh.')
    state = walk('한파 15일 동안 기존 보일러를 보조로 가동하면 연간 순배출은 달라지나요?',state=start)
    assert 'annual_confirmed' in work(state)['missing'] and not work(state)['fuel']
    state = walk(ANNUAL,COST,state=state)
    row = work(state)
    assert row['annual']
    assert row['segments']['regular']['electricity']==pytest.approx(4500/4.65)
    assert row['cost']['base']-row['cost']['hybrid']==pytest.approx(row['fuel']['saved']*1400-row['fuel']['electricity']*200)
    assert any('전력 공급 NOx' in item['label'] for item in state['result']['metrics'])
    larger_load = walk('일반 난방 평균 난방부하 11kW.',state=state)
    assert 'regular_backup' in work(larger_load)['missing'] and not work(larger_load)['fuel']
    cold_only = walk('일반 난방 보조 등유 보일러 미가동.',state=larger_load)
    assert work(cold_only)['segments']['regular']['unmet']==1800 and cold_only['fields']['backup']
    state = walk('PM2.5로 바꿔주세요.',state=state)
    assert 'oil_factor' in work(state)['missing'] and 'grid' in work(state)['missing']
    assert 'oil_reference' not in state['fields'] and not work(state)['emissions']


def test_unsafe_comparisons_cold_duration_and_reference_boundary():
    state = walk(OPEN,BOILER,COLD,NOX,GRID)
    shorter = walk('한파를 바꾸기보다 한파 기간 5일로 계산해 주세요.',state=state)
    assert 'cold_hours' in work(shorter)['missing'] and not work(shorter)['fuel']
    assert state['fields']['cold_hours']==150
    unsupported = walk('한파 출수온도 55℃로 적용.',state=state)
    assert '출수 35℃' in unsupported['clarification']['prompt']
    assert unsupported['fields']['cold_water']==35
    no_backup = walk('보조 등유 보일러 미가동.',state=state)
    assert work(no_backup)['segments']['cold']['unmet']==pytest.approx(517.5)
    assert not work(no_backup)['emissions']
    assert '미충족' in no_backup['clarification']['prompt']


def test_monthly_oil_inventory_and_revision_do_not_update_the_heat_load():
    state = walk(OPEN,BOILER,COLD,'월별 등유 구매량만 있을 때 난방용 열량을 확인하려면 무엇을 더 봐야 하나요?',MONTH)
    assert method_for(state['result'])=='kerosene_heatpump_inventory'
    assert work(state)['inventory']['litres']==430
    assert work(state)['inventory']['heat']==pytest.approx(430*34.1/3.6*.8)
    assert '공표' in next(row['basis'] for row in state['result']['inputs'] if row['unit']=='MJ/L')
    assert state['fields']['cold_load']==12
    assert not walk('2025년 2월로 정정해 주세요.',state=state)['result']['metrics']
    assert work(walk('히트펌프 비교로 돌아가자.',state=state))['segments']['cold']['load']==12


def test_checklist_projects_user_and_reference_inputs_to_the_same_intake():
    state = walk(OPEN,YEARS,BOILER)
    rows = checklist(state,REGIONS)
    edited = to_question(rows,dict(cold_water=35,cold_reference='적용',oil_reference='적용'))
    state = walk(edited,state=state)
    rows = checklist(state,REGIONS)
    fields = {spec.key:(value,status) for spec,value,status in rows}
    assert fields['cold_cop'][0]==pytest.approx(2.52625)
    assert '공개' in fields['cold_cop'][1]
    assert '공개' in fields['oil_factor'][1]
    assert 'cold_hours' in work(state)['missing'] and not work(state)['fuel']
    change = to_question(rows,dict(cold_hours=150,cold_load=12,grid_2027=.40,grid_2030=.25))
    updated = walk(change,state=state)
    assert not work(updated)['missing']
    assert '2030' in work(updated)['emissions']


def test_ai_confirmation_runs_before_calculation_and_a_rejection_keeps_existing_inputs(monkeypatch):
    from clicomap.assistant import kerosene_heatpump_question as intake
    from clicomap.assistant.provider import ProviderError

    start = walk(OPEN, BOILER, COLD)

    def reject(question, rows, instructions, config):
        assert all(row['quote'] in question for row in rows)
        raise ProviderError('schema_mismatch')

    def unexpected_build(*args):
        pytest.fail('계산은 AI 입력 확인이 끝난 뒤에만 진행해야 합니다.')

    monkeypatch.setattr(intake, 'select', reject)
    monkeypatch.setattr(intake, 'build', unexpected_build)
    state = respond(start, '한파 난방시간 120h.', {'regions':REGIONS}, use_llm=True, config=object())
    assert state['fields']['cold_hours']==150
    assert state['extraction']['interpreter']=='llm_rejected'
