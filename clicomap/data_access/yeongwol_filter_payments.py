"""Reconcile public payments for the Yeongwol incinerator's baghouse work."""
from datetime import date
from functools import lru_cache
import json
from pathlib import Path


DATA = Path(__file__).resolve().parents[1]/'data/static/yeongwol_filter_payments.json'
LABELS = {'investment': '교체 사업', 'maintenance': '여과포·청소 정비'}


def reconcile(rows):
    totals = dict.fromkeys(LABELS, 0)
    seen = set()
    annual = {}
    for row in rows:
        key = row['id']
        amounts = [row[name] for name in ('contracted_krw', 'advance_krw', 'progress_krw', 'final_krw', 'paid_krw', 'balance_krw')]
        contracted, advance, progress, final, paid, balance = amounts
        if key in seen or not all(type(n) is int and n >= 0 for n in amounts):
            raise ValueError('계약 중복 또는 금액 형식을 확인해 주세요.')
        if advance + progress + final != paid or paid + balance != contracted:
            raise ValueError('지급총액이 선금·기성금·준공금 또는 계약잔액과 일치하지 않습니다.')
        signed = date.fromisoformat(row['signed'])
        if not signed <= date.fromisoformat(row['contract_start']) <= date.fromisoformat(row['completed']):
            raise ValueError('공개 계약의 날짜를 확인해 주세요.')
        if date.fromisoformat(row['payment_date_listed']) < signed:
            raise ValueError('지급 기재일과 계약일의 순서를 확인해 주세요.')
        seen.add(key)
        scope = row['scope']
        totals[scope] += paid
        bucket = annual.setdefault(signed.year, {})
        bucket[scope] = bucket.get(scope, 0) + paid
    return {'totals': totals, 'by_contract_year': dict(sorted(annual.items()))}


@lru_cache(maxsize=1)
def load():
    case = json.loads(DATA.read_text(encoding='utf-8'))
    reconcile(case['records'])
    return case
