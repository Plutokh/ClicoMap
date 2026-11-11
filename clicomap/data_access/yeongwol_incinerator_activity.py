"""Match national facility reports to the contract site without inferring filter effects."""
from datetime import date
from functools import lru_cache
import json
from math import isfinite
from pathlib import Path


DATA = Path(__file__).resolve().parents[1]/'data/static/yeongwol_incinerator_activity.json'
OUTSOURCING_LABELS = {'annual_outsourcing': '생활폐기물 연간 위탁처리', 'outsourcing': '소각폐기물 하반기 위탁처리'}


def compare_activity(rows, address, completion_date):
    completion = date.fromisoformat(completion_date)
    short_address = ' '.join(address.split()[1:]) if address.startswith('영월군 ') else address
    seen = set()
    aligned = []
    matched_pre = set()
    matched_post = set()
    for row in sorted(rows, key=lambda item: item['year']):
        year = row['year']
        tonnes, hours, cost, capacity = (row[key] for key in ('treated_tonnes', 'reported_hours_per_day',
                                                            'maintenance_million_krw', 'rated_tonnes_per_day'))
        if (type(year) is not int or year in seen or
                not all(type(x) in (int, float) and 0 <= x < 1e12 and isfinite(x) for x in (tonnes, hours, cost, capacity)) or
                hours > 24 or capacity == 0 or (tonnes > 0 and hours == 0)):
            raise ValueError('시설 통계의 연도, 활동량 및 비용을 확인해 주세요.')
        seen.add(year)
        date.fromisoformat(row['permit_date_reported'])
        address_match = row['address'] == short_address
        phase = '공사 이전' if year < completion.year else '공사 연도' if year == completion.year else '공사 이후'
        if address_match and tonnes > 0 and hours > 0:
            if year < completion.year:
                matched_pre.add(row['permit_date_reported'])
            elif year > completion.year:
                matched_post.add(row['permit_date_reported'])
        aligned.append(dict(**row, address_match=address_match, phase=phase,
                            facility_cost_per_tonne_krw=cost*1e6/tonnes if address_match and tonnes else None))
    return {'rows': aligned, 'comparable_active_years': bool(matched_pre & matched_post)}


def _cash_ledger(payments, contract_total):
    cumulative = 0
    months = {}
    previous = None
    for payment in payments:
        day = date.fromisoformat(payment['day'])
        components = [payment[key] for key in ('advance_krw', 'progress_krw', 'final_krw')]
        if (previous is not None and day < previous) or not all(type(x) is int and x >= 0 for x in components):
            raise ValueError('공개 장부의 지급일과 금액을 확인해 주세요.')
        previous = day
        paid = sum(components)
        cumulative += paid
        if cumulative != payment['cumulative_krw'] or cumulative + payment['balance_krw'] != contract_total:
            raise ValueError('회차 지급과 누계가 맞지 않습니다.')
        key = day.isoformat()[:7]
        months[key] = months.get(key, 0) + paid
    return {'paid_krw': cumulative, 'payments_by_month': months}


def reconcile_outsourcing(contract):
    total = contract['original_krw']
    if 'amendments' in contract:
        last_day = None
        for change in contract['amendments']:
            day = date.fromisoformat(change['day'])
            total += change['delta_krw']
            if total != change['total_krw'] or last_day and day <= last_day:
                raise ValueError('위탁처리 변경계약의 회차와 금액을 확인해 주세요.')
            last_day = day
    else:
        total += contract['amendment_krw']
    if total != contract['amended_krw']:
        raise ValueError('위탁처리 변경 계약금액을 확인해 주세요.')
    return _cash_ledger(contract['payments'], contract['amended_krw'])


def project_cashflow(contracts, registers):
    by_id = {item['id']: item for item in registers}
    if len(by_id) != len(registers) or by_id.keys() != {row['id'] for row in contracts}:
        raise ValueError('사업·정비 계약과 회차별 지급 자료의 계약번호를 확인해 주세요.')
    by_scope = {}
    for contract in contracts:
        ledger = _cash_ledger(by_id[contract['id']]['payments'], contract['contracted_krw'])
        if ledger['paid_krw'] != contract['paid_krw']:
            raise ValueError('사업·정비의 과거 계약 지급총액과 최신 장부를 확인해 주세요.')
        months = by_scope.setdefault(contract['scope'], {})
        for month, amount in ledger['payments_by_month'].items():
            months[month] = months.get(month, 0) + amount
    return {scope: dict(sorted(months.items())) for scope, months in by_scope.items()}


@lru_cache(maxsize=1)
def load():
    data = json.loads(DATA.read_text(encoding='utf-8'))
    for key in OUTSOURCING_LABELS:
        reconcile_outsourcing(data[key])
    return data
