"""Validated cash availability for archived policy dispatch."""
from datetime import date


SHARED_ACCOUNT = 'shared'


def planned_accounts(request):
    reserves = request.get('funding', {}).get('reserves_krw', {})
    return {SHARED_ACCOUNT: request['budget_krw'] - sum(reserves.values()), **reserves}


def validate_releases(releases, accounts, *, start=None, end=None):
    if not isinstance(releases, list) or not 1 <= len(releases) <= 48:
        raise ValueError('지급 일정은 한 건부터 48건까지 지정해 주세요.')
    totals = dict.fromkeys(accounts, 0)
    seen = set()
    for row in releases:
        if not isinstance(row, dict) or set(row) != {'date', 'account', 'amount_krw'}:
            raise ValueError('지급 건마다 날짜·재원·원 단위 금액을 알려주세요.')
        when, account, amount = row['date'], row['account'], row['amount_krw']
        try:
            if date.fromisoformat(when).isoformat() != when:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('지급 날짜를 실제 달력의 연·월·일로 지정해 주세요.') from None
        if (start and when < start) or (end and when > end):
            raise ValueError('지급일은 대응을 비교하는 기간 안에 지정해 주세요.')
        if not isinstance(account, str) or account not in accounts:
            raise ValueError('공통 재원 또는 이미 배정한 조치별 전용 재원을 지정해 주세요.')
        if type(amount) is not int or not 0 < amount <= 10**14:
            raise ValueError('각 지급액은 0원보다 큰 정수 원 단위여야 합니다.')
        if (when, account) in seen:
            raise ValueError('같은 날짜의 같은 재원은 지급액을 하나로 합쳐 알려주세요.')
        seen.add((when, account))
        totals[account] += amount
    if sum(totals.values()) != sum(accounts.values()):
        raise ValueError('지급액의 합이 총예산과 다릅니다. 총예산 또는 지급액을 확인해 주세요.')
    if totals != accounts:
        raise ValueError('지급 일정의 재원별 합계가 배정한 공통·전용 금액과 다릅니다. 각 지급액의 재원을 확인해 주세요.')
    return sorted(releases, key=lambda row: (row['date'], row['account']))


def immediate_releases(start, accounts):
    return [dict(date=start, account=account, amount_krw=amount)
            for account, amount in sorted(accounts.items()) if amount]


def shared_releases(releases):
    totals = {}
    for row in releases:
        totals[row['date']] = totals.get(row['date'], 0) + row['amount_krw']
    return [dict(date=when, account=SHARED_ACCOUNT, amount_krw=amount) for when, amount in sorted(totals.items())]
