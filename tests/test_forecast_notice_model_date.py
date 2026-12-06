import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_notice_model_date_view import export
from portfolio_support import ADVANCE_OPENING, resources


def test_date_followup_compares_matched_archive_signals_and_real_cash_status(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    frozen = deepcopy(first['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('The evidence comparison must reuse the saved archive')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)

    def ask(state, text):
        value = respond(state, text, data, today='2026-11-10', use_llm=True, config=object())
        assert value['result'] == frozen
        return value

    notices = ask(first, '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                         '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    changed = ask(notices, '4월 4일 도로 살수 예보별 근거 보기')
    doc = frozen['document']
    status, value, _ = resolve(doc, changed['forecast_context']['replay_choice'])
    assert status == 'advance'
    review = value['model_review']
    key = (review['focus'], review['focus_action'])
    assert key == ('2026-04-04', 'water')
    proof = review['date_evidence'][key]
    items = {item['model']: item for item in proof['models']}
    assert len(items) == 4 and proof['field'] == 'upper'
    assert {item['ledger']['as_of'] for item in items.values()} == {'2026-04-03'}
    for model, item in items.items():
        row = next(row for row in doc['daily'] if row['model'] == model and row['date'] == key[0] and row['horizon'] == 1)
        assert row['observed'] == proof['observed'] and row['upper'] == item['signal']
    assert items['timestral_pm']['ledger']['status'] == 'notice_cancelled'
    assert items['timestral_pm']['ledger']['refund_credit_day'] == '2026-04-07'
    assert items['persistence']['ledger']['status'] == 'decision_refund'
    assert items['persistence']['ledger']['decision_available_krw'] == 2_000_000
    assert items['persistence']['ledger']['decision_pending_refund_krw'] == 5_000_000
    assert items['persistence']['recheck'] is None and items['timestral_pm']['recheck'] is None
    downloaded = list(csv.DictReader(StringIO(export(key, proof).decode('utf-8-sig'))))
    assert len(downloaded) == 4 and {row['마지막 사용 관측일'] for row in downloaded} == {'2026-04-03'}
    assert any(row['예약·시행 판정'] == '공지 후 예약 취소' and row['환급 예정일'] == '2026-04-07' for row in downloaded)
    next_date = ask(changed, '3월 31일 근거 보기')
    _, details, _ = resolve(doc, next_date['forecast_context']['replay_choice'])
    assert details['model_review']['focus'] == '2026-03-31'
    assert details['model_review']['focus_action'] is None
