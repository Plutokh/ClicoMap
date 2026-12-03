"""Present distinct published accounts for the same Yangpyeong sludge incinerator."""

from decimal import Decimal, ROUND_HALF_UP

from clicomap.data_access import yangpyeong_stack_history as history


TABLE = '양평 소각시설 · 운영비 원문과 단위 환산'
SCOPES = {'both': '통계 유지관리비와 결산 운영 지출', 'operating': '결산 운영 지출 · 증설 제외',
          'maintenance': '전국 폐기물 통계 유지관리비'}
MILLION_WON = 1_000_000
MAX_PLACES = 6


def operating_years_with_throughput():
    return sorted(year for year in history.SETTLEMENTS if history.INCINERATED_TONNES.get(year))


def cost_per_tonne(amount, tonnes, places):
    if amount is None or not tonnes:
        return None
    exact = Decimal(amount) / Decimal(str(tonnes))
    return float(exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def account_rows(years, scope, places):
    settlements = {row['year']: row for row in history.settlement_rows(years)}
    rows = []
    for year in years:
        report, row = history.WASTE_REPORTS.get(year, (None, None))
        statistics = history.WASTE_SOURCE.format(report) if report else history.INCINERATOR_SOURCE
        tonnes = history.INCINERATED_TONNES.get(year)
        item = {'연도': year, '소각량_톤': tonnes, '소각량_출처': statistics if tonnes is not None else ''}
        if scope in ('both', 'maintenance'):
            millions = history.INCINERATOR_MAINTENANCE_MILLION_KRW.get(year)
            won = millions * MILLION_WON if millions is not None else None
            item.update(유지관리비_백만원=millions, 유지관리비_원=won,
                        유지관리비_원_톤=cost_per_tonne(won, tonnes, places),
                        전국통계_공공소각_행=row, 유지관리비_출처=statistics if millions is not None else '')
        if scope in ('both', 'operating'):
            settlement = settlements.get(year, {})
            spent = settlement.get('spent_krw')
            item.update(운영_실제지출_원=spent, 운영_지출_원_톤=cost_per_tonne(spent, tonnes, places),
                        운영_결산_PDF쪽=settlement.get('pdf_page'), 운영_결산_출처=settlement.get('source', ''))
        rows.append(item)
    return rows


def accounts(scope):
    if scope in ('both', 'maintenance'):
        yield '통계 유지관리비', '유지관리비_원', '유지관리비_원_톤', '유지관리비_출처'
    if scope in ('both', 'operating'):
        yield '결산 운영 지출', '운영_실제지출_원', '운영_지출_원_톤', '운영_결산_출처'


def describe(rows, scope, places):
    sentences = []
    for row in rows:
        parts = []
        for label, amount_key, ratio_key, _ in accounts(scope):
            amount, ratio = row[amount_key], row[ratio_key]
            if amount is None:
                parts.append(f'{label} 자료 미확보')
                continue
            unit_cost = f'{ratio:,.{places}f}원/톤' if ratio is not None else '같은 해 소각량 추가 확인'
            parts.append(f'{label} {amount:,}원 ({unit_cost})')
        sentences.append(f"{row['연도']}년 {' · '.join(parts)}.")
    return ' '.join(sentences)
