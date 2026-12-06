"""Build a replayable answer from published incinerator records."""
import re

from clicomap.data_access import yangpyeong_stack_history as yangpyeong
from clicomap.data_access import yeongwol_filter_payments as payments
from clicomap.data_access import yeongwol_incinerator_activity as yeongwol
from clicomap.planning.documents import fingerprint
from . import cheongju_incinerator_evidence as cheongju
from . import yangpyeong_incinerator_cost as finance


KIND = 'incinerator_reference'
CASES = {'영월': 'yeongwol_filter_payments_2021_2024', '양평': 'yangpyeong_stack_history', '청주': 'cheongju_incinerator_days'}
DEFAULT_YEARS = (2023, 2024)
PAYMENT_TABLE = '영월 요청 월의 실제 지급일과 금액'
CAPITAL_TABLE = '양평 소각시설 증설 회계 원장'


def _source(title, url):
    return dict(title=title, url=url)


def _requested_payments(months):
    activity = yeongwol.load()
    dates, totals, metrics = [], [], []
    sources = []
    for scope, label in yeongwol.OUTSOURCING_LABELS.items():
        contract = activity[scope]
        source = contract['source']['url']
        ledger = yeongwol.reconcile_outsourcing(contract)['payments_by_month']
        sources.append(_source(f'영월군 {label} 지급 장부', source))
        for month in months:
            amount = ledger.get(month)
            totals.append(dict(구분=label, 지급월=month, 확인_지급액_원=amount))
            for payment in contract['payments']:
                if not payment['day'].startswith(month+'-'):
                    continue
                parts = (payment['advance_krw'], payment['progress_krw'], payment['final_krw'])
                dates.append(dict(구분=label, 계약번호=contract['contract_id'], 지급월=month,
                                  실제_지급일=payment['day'], 선급금_원=parts[0], 기성금_원=parts[1],
                                  준공금_원=parts[2], 회차_지급액_원=sum(parts)))
            if len(months) <= 2:
                metrics.append(_metric(f'{month} {label}', amount, '원',
                                       '실제 지급일이 속한 달의 장부 합계' if amount is not None else '연결된 장부에 지급 기록 없음',
                                       source))
        if len(months) > 2:
            known = [ledger[month] for month in months if month in ledger]
            metrics.append(_metric(label+' 기간 확인 지급 합계', sum(known) if known else None, '원',
                                   f'요청 {len(months)}개월 중 지급 확인 {len(known)}개월', source))
    return metrics, {'영월 요청 월별 장부 지급액': totals, PAYMENT_TABLE: dates}, sources


def _metric(label, value, unit, basis, source=''):
    return dict(label=label, value=value, unit=unit, basis=basis, source=source)


def _yeongwol(years):
    case = payments.load()
    activity = yeongwol.load()
    completion = next(row['completed'] for row in case['records'] if row['id'] == '202300112230')
    report = yeongwol.compare_activity(activity['rows'], case['site_address'], completion)
    flows = yeongwol.project_cashflow(case['records'], activity['verified_projects'])
    outsourcing = {key: yeongwol.reconcile_outsourcing(activity[key])['payments_by_month']
                   for key in yeongwol.OUTSOURCING_LABELS}
    sources, metrics, rows = [], [], []
    for row in report['rows']:
        year = row['year']
        if year not in years:
            continue
        source = row['source']['url']
        address = '교체 계약 주소와 일치' if row['address_match'] else '과거 원표 주소·허가일 대조 필요'
        sources.append(_source(f'{year}년 영월 공공소각 통계', source))
        metrics.append(_metric(f'영월 {year}년 소각량', row['treated_tonnes'], '톤', address, source))
        metrics.append(_metric(f'영월 {year}년 시설 유지관리비', row['maintenance_million_krw'], '백만원', '전국 폐기물 통계', source))
    ledgers = (*flows.items(), *outsourcing.items())
    for scope, ledger in ledgers:
        label = payments.LABELS.get(scope) or yeongwol.OUTSOURCING_LABELS[scope]
        selected = [dict(구분=label, 계약번호='', 지급월=month, 지급액_원=amount)
                    for month, amount in ledger.items() if int(month[:4]) in years]
        if selected:
            source = ''
            if scope in outsourcing:
                contract = activity[scope]
                source = contract['source']['url']
                for row in selected:
                    row['계약번호'] = contract['contract_id']
                sources.append(_source(f'영월군 {label} 변경계약·지급 장부', source))
            else:
                matching_ids = {record['id'] for record in case['records'] if record['scope'] == scope}
                sources.extend(_source(f'영월군 계약 {record["id"]} 지급 장부', record['source']['url'])
                               for record in activity['verified_projects'] if record['id'] in matching_ids and
                               any(int(item['day'][:4]) in years for item in record['payments']))
            rows.extend(selected)
            metrics.append(_metric(f'영월 {label} 확인 지급액', sum(row['지급액_원'] for row in selected),
                                   '원', '선택 연도 실제 지급월 합계', source))
    limit = '영월 교체 효과를 계산하려면 같은 주소·허가일의 가동 전후 배출구 농도·유량과 처리량이 필요합니다. 실제 위탁 반입량과 처리처 배출은 추가 자료가 필요합니다.'
    available = {row['year'] for row in report['rows']}
    available.update(int(month[:4]) for _, ledger in ledgers for month in ledger)
    return metrics, {'영월 월별 확인 지급': rows}, sources, limit, available


def _yangpyeong(years):
    stack, _ = yangpyeong.load()
    disposal, _ = yangpyeong.load_sludge()
    measures = tuple(yangpyeong.MEASURES)[:3]
    series = {name: {row['year']: row['mean'] for row in yangpyeong.series(stack, name)} for name in measures}
    sources, metrics, stack_rows, disposal_rows, settlement_rows = [], [], [], [], []
    settlements = {row['year']: row for row in yangpyeong.settlement_rows(years)}
    for year in years:
        if year in yangpyeong.INCINERATED_TONNES:
            report = yangpyeong.WASTE_REPORTS.get(year)
            source = yangpyeong.WASTE_SOURCE.format(report[0]) if report else yangpyeong.INCINERATOR_SOURCE
            sources.append(_source(f'{year}년 양평 소각시설 공표 자료', source))
            metrics.append(_metric(f'양평 {year}년 소각량', yangpyeong.INCINERATED_TONNES[year], '톤', '소각로 전체 실적', source))
            if year in yangpyeong.INCINERATOR_MAINTENANCE_MILLION_KRW:
                metrics.append(_metric(f'양평 {year}년 시설 유지관리비', yangpyeong.INCINERATOR_MAINTENANCE_MILLION_KRW[year], '백만원', '전국 폐기물 통계', source))
        if year in series[measures[0]]:
            stack_rows.extend(dict(연도=year, 물질=name, 공표_평균=series[name][year], 단위=yangpyeong.MEASURES[name][1]) for name in measures)
            start, end = f'{year}-01', f'{year}-12'
            totals = yangpyeong.sludge_totals(disposal, start, end)
            metrics.append(_metric(f'양평 {year}년 하수처리장 처분비', totals['cost_krw'], '원', '하수처리장 1곳 월별 실적 합계', yangpyeong.SLUDGE_SOURCE))
            disposal_rows.extend(dict(월=row['month'], 처분량_톤=float(row['disposed_t']), 처분비_원=int(row['reported_cost_krw']))
                                 for row in disposal if start <= row['month'] <= end)
        if year == 2026:
            sources.append(_source('양평군 2026년 1차 추경 예산서', yangpyeong.BUDGET_SOURCE))
            metrics.append(_metric('양평 2026년 소각시설 운영 예산', yangpyeong.OPERATING_TOTAL[1], '원', '1차 추경 편성액', yangpyeong.BUDGET_SOURCE))
        if year in settlements:
            row = settlements[year]
            sources.append(_source(f"양평군 {year}년 결산서 · PDF {row['pdf_page']}쪽·{row['expansion_pdf_page']}쪽", row['source']))
            metrics.append(_metric(f'양평 {year}년 소각시설 운영 지출액', row['spent_krw'], '원', '양평군 결산의 실제 지출', row['source']))
            settlement_rows.append(dict(회계연도=year, 운영_예산현액_원=row['budget_krw'], 운영_실제지출_원=row['spent_krw'],
                                        운영_집행잔액_원=row['balance_krw'], 증설_예산현액_원=row['expansion_budget_krw'],
                                        증설_지출_원=row['expansion_spent_krw'],
                                        증설_다음연도_이월액_원=row['expansion_carryover_krw'],
                                        운영_지출_원_톤=row['operating_cost_per_tonne_krw'] or '소각량 추가 확인',
                                        운영_원표_PDF쪽=row['pdf_page'], 증설_원표_PDF쪽=row['expansion_pdf_page'], 출처=row['source']))
    if stack_rows:
        sources.extend((_source('양평 굴뚝 1번 연간 공표 관측', yangpyeong.SOURCE),
                        _source('양평 하수처리장 월별 처분 자료', yangpyeong.SLUDGE_SOURCE),
                        _source('양평군 계절관리제 이행 발표', yangpyeong.POLICY_SOURCE)))
    limit = '양평의 정책 감축량은 같은 시각의 농도·유량·가동 기록을 맞춰야 계산할 수 있습니다. PM2.5는 입경별 자료가 필요합니다. 운영 지출액·전국 통계 유지관리비·하수처리장 처분비는 각각의 집계입니다.'
    available = set(yangpyeong.INCINERATED_TONNES) | set(series[measures[0]]) | set(yangpyeong.SETTLEMENTS) | {2026}
    return metrics, {'양평 배출구 1번 연간 공표 평균': stack_rows, '양평 하수처리장 월별 처분': disposal_rows,
                     '양평군 소각시설 운영·증설 결산': settlement_rows}, sources, limit, available


def _focus(sites, years, focus, tables, sources, sentences):
    if focus == 'contracts' and '영월' in sites:
        records = [r for r in payments.load()['records'] if int(r['signed'][:4]) in years]
        by_id = {r['id']: r['source']['url'] for r in yeongwol.load()['verified_projects']}
        rows = [dict(구분=payments.LABELS[r['scope']], 항목=r['label'], 계약일=r['signed'],
                     계약금_원=r['contracted_krw'], 계약기간_누적지급_원=r['paid_krw'], 출처=by_id[r['id']]) for r in records]
        if not rows:
            return ['선택한 연도의 교체·정비 계약을 확인하지 못했습니다.']
        tables['영월 교체·정비 계약금과 지급액'] = rows
        sources.extend(_source(row['항목'], row['출처']) for row in rows)
        return [f"{label} 확인 계약금 {sum(row['계약금_원'] for row in rows if row['구분'] == label):,}원, "
                f"해당 계약 누적 지급액 {sum(row['계약기간_누적지급_원'] for row in rows if row['구분'] == label):,}원입니다."
                for label in dict.fromkeys(row['구분'] for row in rows)]
    if focus == 'operating' and '양평' in sites:
        records = tables.get('양평군 소각시설 운영·증설 결산', [])
        if records:
            return [f"양평 소각시설 운영 결산은 {row['회계연도']}년 실제 지출 {row['운영_실제지출_원']:,}원입니다. 증설 공사비와 별도입니다." for row in records]
        return ['선택한 연도의 양평 소각시설 운영 결산을 확인하지 못했습니다.']
    if focus == 'observations' and '양평' in sites:
        return ['양평 자료는 같은 배출구에서 공표한 연간 평균끼리 비교합니다. 이 기록으로 정비일 전후의 일별 차이는 확인할 수 없습니다.']
    if focus == 'monthly_nox' and '양평' in sites:
        observed = [row for row in tables['양평 배출구 1번 연간 공표 평균'] if row['물질'] == '질소산화물(NOx)']
        by_year = {row['연도']: row['공표_평균'] for row in observed}
        tables['양평 질소산화물 연간 공표값'] = [
            dict(연도=year, NOx_연평균_ppm=by_year.get(year), 월별_자료='공표 파일에 월별 값 없음', 출처=yangpyeong.SOURCE)
            for year in years]
        available = ' · '.join(f"{row['연도']}년 {row['공표_평균']:g} ppm" for row in observed)
        return ['양평 소각시설 배출구 1번의 공개 파일에는 연간 평균만 있습니다. 월별 자료와 월별 결측 여부는 이 파일에서 확인할 수 없습니다.',
                f'확인한 연평균은 {available}입니다.' if available else '선택한 연도의 연평균도 연결된 파일에서 확인되지 않습니다.']
    if focus == 'sources':
        return ['조회 연도는 자료의 대상 기간입니다. 결산 원표 쪽수와 공표 항목은 아래 표에서 확인할 수 있습니다. 수집일을 별도로 확인할 수 없는 원문에는 날짜를 덧붙이지 않았습니다.']
    return sentences


def _finance_result(years, question, settings):
    if not isinstance(settings, dict) or set(settings) != {'scope', 'places'}:
        raise ValueError('운영비 조회 범위와 표시 자릿수를 확인해 주세요.')
    scope, places = settings['scope'], settings['places']
    if scope not in finance.SCOPES or type(places) is not int or not 0 <= places <= finance.MAX_PLACES:
        raise ValueError('운영비 조회 범위와 표시 자릿수를 확인해 주세요.')
    rows = finance.account_rows(years, scope, places)
    inputs = [_metric('시설', '양평군 하수찌꺼기 소각시설', '', '요청 시설'),
              _metric('조회 연도', ', '.join(map(str, years)), '년', '공표 자료의 집계 기간'),
              _metric('비용 범위', finance.SCOPES[scope], '', '요청 집계 항목'),
              _metric('톤당 비용 소수 자릿수', places, '자리', '나눗셈 후 반올림')]
    metrics, sources = [], []
    for row in rows:
        year = row['연도']
        if row['소각량_톤'] is not None:
            inputs.append(_metric(f'{year}년 소각량', row['소각량_톤'], '톤', '해당 연도 시설 소각량', row['소각량_출처']))
            if report_row := yangpyeong.WASTE_REPORTS.get(year):
                source_label = f'{year}년 전국 폐기물 통계 · 공공소각 {report_row[1]}행'
            else:
                source_label = f'{year}년 양평군 시설 소각 실적'
            sources.append(_source(source_label, row['소각량_출처']))
        for label, amount_key, ratio_key, source_key in finance.accounts(scope):
            amount, ratio, source = row[amount_key], row[ratio_key], row[source_key]
            if label == '통계 유지관리비' and amount is not None:
                inputs.append(_metric(f'{year}년 원표 유지관리비', row['유지관리비_백만원'], '백만원', '전국 폐기물 통계의 유지관리비', source))
            if label == '결산 운영 지출' and amount is not None:
                locator = f"양평군 결산서 PDF {row['운영_결산_PDF쪽']}쪽 · 하수찌꺼기 소각시설 운영"
                inputs.append(_metric(f'{year}년 원표 지출액', amount, '원', locator, source))
                sources.append(_source(f'{year}년 {locator}', source))
            metrics.append(_metric(f'{year}년 {label}', amount, '원', '공표 금액' if amount is not None else '자료 미확보', source))
            metrics.append(_metric(f'{year}년 톤당 {label}', ratio, '원/톤',
                                   '같은 연도 소각량으로 나눈 뒤 반올림' if ratio is not None else '같은 연도 자료 미확보', source))
    limits = []
    if scope == 'both':
        limits.append('전국 통계의 유지관리비와 결산서의 운영 사업 지출은 집계 항목이 다릅니다. 두 금액의 차액은 절감액이나 집행잔액으로 해석할 수 없습니다.')
    if scope != 'maintenance':
        limits.append('결산서는 하수찌꺼기 소각시설 운영 행의 지출액을 사용했습니다. 별도 증설 행과 그 이월액은 운영 지출에 포함하지 않습니다.')
    summary = '양평군 하수찌꺼기 소각시설. ' + finance.describe(rows[-3:], scope, places)
    if len(rows) > 3:
        summary += ' 나머지 연도는 상세 표에서 확인할 수 있습니다.'
    if limits:
        summary += ' ' + limits[0]
    method = '전국 통계 유지관리비(백만원) × 1,000,000 = 원. 결산 지출은 원표의 원 단위를 유지합니다. 각 금액을 동일 연도 소각량으로 나눈 뒤 표시 자릿수에서 반올림합니다.'
    result = dict(kind=KIND, title='양평 소각시설 · 운영비 출처와 톤당 비용', summary=summary, metrics=metrics,
                  inputs=inputs, rows=[], tables={finance.TABLE: rows}, limitations=limits,
                  document=dict(case_ids=[CASES['양평']], source_snapshot={'sources': sources}, method=method),
                  adapter_request=dict(fields=dict(sites=['양평'], years=list(years), finance=settings), question=question))
    result['seal'] = fingerprint(result)
    return result


def build(sites, years, question, *, daily=None, annual=None, focus=None, compare_maintenance=False, payment_months=None,
          finance_settings=None):
    if not sites or len(sites) != len(set(sites)) or set(sites) - CASES.keys():
        raise ValueError('공개 자료에서 조회할 소각시설을 확인해 주세요.')
    if not years or years != sorted(set(years)) or any(type(year) is not int or not 1900 <= year <= 2099 for year in years):
        raise ValueError('조회할 연도를 확인해 주세요.')
    if finance_settings is not None:
        if sites != ['양평'] or any((daily, annual, focus, compare_maintenance, payment_months)):
            raise ValueError('양평군 소각시설의 운영비 조회 범위를 확인해 주세요.')
        return _finance_result(years, question, finance_settings)
    if compare_maintenance and not {'영월', '양평'} <= set(sites):
        raise ValueError('유지관리비를 비교할 두 소각시설을 확인해 주세요.')
    if payment_months is not None and (sites != ['영월'] or not payment_months
            or payment_months != sorted(set(payment_months)) or any(
                not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', month) or int(month[:4]) not in years for month in payment_months)):
        raise ValueError('위탁 지급액을 조회할 월을 확인해 주세요.')
    metrics, tables, sources, limits, sentences = [], {}, [], [], []
    for site in sites:
        if site == '청주':
            _, detail, summary = cheongju.review(daily)
            tables.update({title: rows for title, rows in detail.items() if rows})
            if sensitivity := detail.get(cheongju.SENSITIVITY_TABLE):
                measure = cheongju.data.MEASURES[daily['measure']][0]
                for row in sensitivity:
                    if row['평균_변화'] is not None:
                        metrics.append(_metric(f"{row['호기']} {measure} 평균 변화", row['평균_변화'], row['단위'],
                                               '처리량 0톤 제외 후 평균 − 원값 포함 평균', cheongju.data.SOURCE))
                limits.append('0톤 날짜를 포함한 평균은 공표 원값을 사용한 민감도 비교입니다. 0으로 기록된 농도가 정상 가동 중 관측됐는지는 별도 운영·측정 기록으로 확인해야 합니다.')
            if annual is None or not annual['priority']:
                sentences.extend(summary)
            if annual is not None:
                annual_rows, annual_table, annual_summary = cheongju.annual_review(annual)
                if annual_table:
                    tables[cheongju.ANNUAL_TABLE] = annual_table
                for row in annual_rows:
                    sources.append(_source(f"{row['year']}년 전국 폐기물 통계 · 공공소각 {row['row']}행", row['source']))
                if annual['priority']:
                    sentences.extend(annual_summary)
                    if len(daily['furnaces']) == 1:
                        sentences.append('연간 비용은 시설 전체 집계로, 호기별 비용은 확인하지 못했습니다.')
                    if re.search(r'굴뚝|농도|NOx|SOx|질소산화물|황산화물|염화수소|일산화탄소|먼지', question, re.I):
                        sentences.extend(summary)
                if any(not row['comparable'] for row in annual_rows):
                    limits.append(cheongju.PERMIT_LIMIT)
                limits.append(cheongju.ANNUAL_LIMIT)
            sources.append(_source('청주도시공사 소각장 일일대기질 원자료 · 2024년 12월~2025년 3월', cheongju.data.SOURCE))
            limits.append(cheongju.LIMIT)
            continue
        selected, detail, used, limit, available = (_yeongwol if site == '영월' else _yangpyeong)(years)
        metrics.extend(selected)
        tables.update({title: rows for title, rows in detail.items() if rows})
        sources.extend(used)
        limits.append(limit)
        if selected:
            first = selected[0]
            amount = f"{first['value']:,.1f}" if isinstance(first['value'], float) else f"{first['value']:,}"
            sentences.append(f"{first['label']}은 {amount}{first['unit']}입니다.")
        else:
            sentences.append(f"{site}의 요청 연도에 연결된 공표 실적을 찾지 못했습니다.")
        unlinked = sorted(set(years) - available)
        if selected and unlinked:
            sentences.append(f"{site}의 {', '.join(map(str, unlinked))}년 실적은 추가 자료가 필요합니다.")
        if site == '양평' and 2025 in years:
            sentences.append('양평의 2025년 굴뚝·하수처리장·운영 지출 기록은 확보했고, 전국 폐기물 통계의 소각량과 유지관리비는 2024년까지 확인했습니다.')
        if site == '영월' and 2025 in years:
            sentences.append('영월의 2025년 자료에는 위탁 계약 지급 기록이 있으며, 소각로 연간 처리량은 2024년까지 확인했습니다.')
    if '영월' in sites and 2024 in years:
        for key, label in yeongwol.OUTSOURCING_LABELS.items():
            ledger = yeongwol.reconcile_outsourcing(yeongwol.load()[key])
            amount = sum(value for month, value in ledger['payments_by_month'].items() if month.startswith('2024-'))
            total = ledger['paid_krw']
            scope = f' 해당 계약의 전 기간 지급액은 {total:,}원입니다.' if amount != total else ''
            sentences.append(f'영월의 2024년 {label} 실제 지급은 {amount:,}원입니다.{scope}')
    if '양평' in sites and {2023, 2024} <= set(years):
        rows = [row for row in tables['양평 배출구 1번 연간 공표 평균'] if row['물질'] == '총부유먼지(TSP)' and row['연도'] in (2023, 2024)]
        change = yangpyeong.change_pct(rows[0]['공표_평균'], rows[1]['공표_평균'])
        mass = yangpyeong.INCINERATED_TONNES
        growth = yangpyeong.change_pct(mass[2023], mass[2024])
        sentences.append(f'2024년 소각량은 {mass[2024]:,.1f}톤으로 전년보다 {growth:.1f}% 늘었습니다.')
        sentences.append(f'양평의 2023년 대비 2024년 굴뚝 총부유먼지 공표 평균 변화는 {change:+.1f}%입니다.')
    settlements = tables.get('양평군 소각시설 운영·증설 결산')
    if settlements and re.search(r'비용|예산|지출|결산|사업비|운영비|경제성', question):
        expenses = ' · '.join(f"{row['회계연도']}년 {row['운영_실제지출_원']:,}원" for row in settlements)
        sentences.append(f'양평 소각시설 운영 실제 지출은 {expenses}입니다.')
    if settlements and re.search(r'증설|투자|사업비', question):
        limits.append('증설 지출란은 공란이며 예산현액 전액을 다음 해로 넘겨 결산상 해당 연도 지출을 0원으로 확인했습니다. 이월액은 연도별 새 지출에 포함하지 않습니다.')
    if compare_maintenance:
        values = {row['label']: row['value'] for row in metrics}
        comparison = []
        for year in years:
            for site in ('영월', '양평'):
                tonnes = values.get(f'{site} {year}년 소각량')
                maintenance = values.get(f'{site} {year}년 시설 유지관리비')
                won = maintenance * 1_000_000 if maintenance is not None else None
                paid = values.get(f'{site} {year}년 소각시설 운영 지출액')
                per_tonne = round(won / tonnes) if won is not None and tonnes else None
                comparison.append(dict(연도=year, 시설=site, 소각량_톤=tonnes, 공표_유지관리비_원=won,
                                       결산_운영지출_원=paid, 공표_유지관리비_원_톤=per_tonne))
                if tonnes == 0:
                    sentences.append(f'{site}의 {year}년 공표 소각량은 0톤이라 톤당 유지관리비를 산출할 수 없습니다.')
        tables['영월·양평 동일 항목의 유지관리비 비교'] = comparison
        sentences.append('두 시설의 전국 통계 유지관리비를 같은 열에 놓았습니다. 같은 범위의 결산 운영 지출을 확인한 시설은 양평이며, 영월 위탁 지급은 별도입니다.')
    if sites != ['청주'] and not payment_months and re.search(r'(?<!\d)(?:1[0-2]|0?[1-9])\s*월', question):
        limits.append('영월·양평 자료는 연간 실적으로 요약했습니다. 월별 지급액과 처분 실적은 아래 표에서 확인할 수 있습니다.' if daily
                      else '요약은 연간 실적입니다. 월별 지급액과 처분 실적은 아래 표에서 해당 월을 확인할 수 있습니다.')
    label = '·'.join(sites)
    inputs = [_metric('시설', label, '', '질문에서 지정한 공개 사례'),
              _metric('조회 연도', ', '.join(map(str, years)), '년', '공표 자료의 집계 기간')]
    limits.append('지역 대기농도나 건강편익을 평가하려면 배출 변화와 함께 지역 관측·기상·노출 자료가 필요합니다.')
    document = dict(case_ids=[CASES[site] for site in sites], source_snapshot={'sources': sources},
                    method='연도별 공표값과 실제 지급 내역을 조회하고, 확인된 지급과 처분 자료를 선택 기간에 합산합니다.')
    fields = dict(sites=list(sites), years=list(years))
    if compare_maintenance:
        fields['compare_maintenance'] = True
    if daily is not None:
        fields['daily'] = daily
        if annual is not None:
            fields['annual'] = annual
            inputs.append(_metric('청주 연간 자료', ', '.join(map(str, annual['years'])), '년',
                                  '요청 연도' if annual['priority'] else '비교를 위한 별도 연간 자료'))
            document['cheongju_annual_extract_sha256'] = cheongju.annual_data.HASH
        requested_pollutants = question
        if daily.get('keep_dust_unit'):
            sentences.append('굴뚝 먼지는 공표된 원자료 단위 mg/m³로 표시했습니다.')
            requested_pollutants = cheongju.KEEP_DUST_UNIT.sub('', question)
        if re.search(r'초미세먼지|미세먼지|PM\s*2\s*\.?\s*5|PM\s*10|암모니아|NH\s*3', requested_pollutants, re.I):
            sentences.insert(0, '청주 원자료에는 PM2.5·PM10 입경별 농도와 암모니아 측정값이 없습니다. 확인된 굴뚝 항목을 아래에 제시합니다.')
        if re.search(r'배출\s*(?:총량|량)|감축\s*량|(?<![a-z])kg(?![a-z])|킬로그램', question, re.I):
            sentences.insert(0, '배출량과 감축량을 계산하려면 날짜별 굴뚝 농도와 같은 시간의 배출가스 유량·가동시간이 필요합니다.')
        if re.search(r'비용|운영비|사업비|지출|경제성', question) and (annual is None or not annual['priority']):
            sentences.insert(0, '이 기간의 일별 운영비나 가동 조정에 든 실제 지출은 확인되지 않았습니다.')
        if annual and annual['priority'] and re.search(r'지출|집행|결산|사업비', question):
            sentences.append('운영 결산이나 개별 공사비는 별도 지급 장부를 확인해야 합니다.')
        daily_label = '청주 일별 자료 기간' if annual is not None else '청주 조회 기간'
        inputs.extend((_metric(daily_label, f"{daily['start']}~{daily['end']}", '', '참고로 표시한 날짜 범위' if annual and annual['priority'] else '요청한 날짜 범위'),
                       _metric('청주 소각로', '·'.join(daily['furnaces']), '', '공표 자료의 호기 구분')))
        document['cheongju_extract_sha256'] = cheongju.data.HASH
        document['cheongju_source_hashes'] = cheongju.data.RAW_HASHES
        daily_method = '청주는 날짜와 소각로로 기록을 맞추고 처리량이 양수이며 농도 5종 중 값이 있는 날을 비교합니다.'
        if daily.get('zero_sensitivity'):
            daily_method += ' 같은 날짜의 원값을 포함한 평균과 처리량 0톤인 날짜를 제외한 평균을 함께 구합니다.'
        document['method'] = daily_method if sites == ['청주'] else document['method'] + ' ' + daily_method
        if annual is not None:
            document['method'] += ' 연간 톤당 유지관리비는 공표된 같은 연도의 연간 유지관리비를 시설 처리량으로 나눕니다.'
    title = label+' 소각시설 · 공개 실적과 감축 근거'
    if sites == ['청주'] and annual is not None and annual['priority']:
        title = '청주 소각시설 · 연간 처리량과 유지관리비'
    if focus is not None:
        if focus not in ('contracts', 'operating', 'observations', 'sources', 'monthly_nox', 'capital_settlements'):
            raise ValueError('조회할 소각시설 자료 항목을 확인해 주세요.')
        fields['focus'] = focus
        sentences = _focus(sites, years, focus, tables, sources, sentences)
        if focus == 'monthly_nox' and '양평' in sites:
            metrics = [_metric(f"양평 {row['연도']}년 질소산화물 연평균", row['NOx_연평균_ppm'], 'ppm',
                               '배출구 1번 연간 공표 평균', yangpyeong.SOURCE) for row in tables['양평 질소산화물 연간 공표값']]
            inputs.append(_metric('요청 관측 단위', '월별', '', '사용자가 요청한 집계 단위'))
            document['method'] = '배출구 1번의 연간 질소산화물 공표값을 조회합니다. 월별 값은 추정하지 않습니다.'
        if focus == 'capital_settlements':
            capital = [dict(회계연도=row['회계연도'], 예산현액_원=row['증설_예산현액_원'],
                            실제지출_원=row['증설_지출_원'], 다음연도_이월액_원=row['증설_다음연도_이월액_원'],
                            원표_PDF쪽=row['증설_원표_PDF쪽'], 출처=row['출처'])
                       for row in settlements or []]
            tables[CAPITAL_TABLE] = capital
            metrics = [_metric(f"{row['회계연도']}년 증설 실제 지출", row['실제지출_원'], '원',
                               '양평군 결산서 · 증설', row['출처']) for row in capital]
            sentences = [f"{row['회계연도']}년 예산현액 {row['예산현액_원']:,}원 · 실제 지출 {row['실제지출_원']:,}원 · "
                         f"다음 해 이월 {row['다음연도_이월액_원']:,}원." for row in capital]
            if not sentences:
                sentences = ['요청한 연도에 연결된 증설 결산 자료를 확인하지 못했습니다.']
            limits = ['이월된 같은 재원은 여러 해 결산에 반복 표시될 수 있습니다. 사업 집행액은 각 해의 실제 지출로 확인합니다.']
            document['method'] = '증설 결산의 예산현액·실제 지출·다음 해 이월을 회계연도별로 대조합니다.'
            title = '양평 소각시설 · 증설 결산'
    if payment_months:
        fields['payment_months'] = payment_months
        metrics, payment_tables, payment_sources = _requested_payments(payment_months)
        tables = {**payment_tables, **tables}
        known_urls = {source['url'] for source in payment_sources}
        document['source_snapshot']['sources'] = payment_sources + [source for source in sources if source['url'] not in known_urls]
        document['method'] = '두 위탁 계약의 선급·기성·준공 지급을 실제 지급일이 속한 월별로 합산합니다.'
        displayed_months = ', '.join(payment_months) if len(payment_months) <= 2 else (
            f'{payment_months[0]}~{payment_months[-1]} 중 {len(payment_months)}개월')
        inputs.append(_metric('실제 지급월', displayed_months, '', '요청 기간'))
        dates = payment_tables[PAYMENT_TABLE]
        sentences = []
        if len(payment_months) > 2:
            sentences.append(f'실제 지급월 {displayed_months}을 비교했습니다.')
            for item in metrics:
                amount = item['value']
                payment = f'{amount:,}원' if amount is not None else '장부에서 미확인'
                sentences.append(f"{item['label']} · {payment}({item['basis']}).")
        else:
            for row in payment_tables['영월 요청 월별 장부 지급액']:
                label, month, amount = (row[key] for key in ('구분', '지급월', '확인_지급액_원'))
                days = list(dict.fromkeys(item['실제_지급일'] for item in dates if item['구분'] == label and item['지급월'] == month))
                payment = f'{amount:,}원(지급일 {", ".join(days)})' if amount is not None else '연결 장부에 지급 기록 없음'
                sentences.append(f'{month} {label} · {payment}.')
        limits = ['두 계약은 별도로 표시합니다. 지급일은 서비스 제공일이나 위탁 처리일과 다를 수 있습니다.']
        title = '영월 소각시설 · 실제 지급일 기준 위탁처리비'
    result = dict(kind=KIND, title=title,
                  summary=' '.join(sentences if sites == ['청주'] or focus == 'monthly_nox' else [*sentences, *limits]), metrics=metrics, inputs=inputs,
                  rows=[], tables=tables, limitations=limits, document=document,
                  adapter_request=dict(fields=fields, question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    fields = request['fields']
    if build(fields['sites'], fields['years'], request['question'], daily=fields.get('daily'), annual=fields.get('annual'),
             focus=fields.get('focus'), compare_maintenance=fields.get('compare_maintenance', False),
             payment_months=fields.get('payment_months'), finance_settings=fields.get('finance')) != result:
        raise ValueError('소각시설 공개 실적과 계산 기록이 일치하지 않습니다.')
