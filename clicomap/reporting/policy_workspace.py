"""Offline, escaped HTML and spreadsheet-safe CSV for reviewed policy pathways."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint

LABELS = {
    'baseline_kg': '기준선 배출 (kg)', 'policy_kg': '정책 후 배출 (kg)', 'reduction_kg': '배출 감소 (kg)',
    'baseline_fuel_gj': '기준선 연료 (GJ)', 'grid_generation_kwh': '추가 발전량 (kWh)',
    'baseline_onsite_kg': '기준선 현장 배출 (kg)', 'policy_onsite_kg': '정책 후 현장 배출 (kg)',
    'additional_grid_kg': '추가 발전 배출 (kg)', 'onsite_reduction_kg': '현장 배출 감소 (kg)',
    'net_accounted_reduction_kg': '현장 감소 − 추가 발전 배출 (kg; 소재지 상이)',
    'baseline_auxiliary_kg': '기준선 보조엔진 배출 (kg)', 'policy_auxiliary_kg': '정책 후 보조엔진 배출 (kg)',
    'baseline_mean_ug_m3': '기준선 기간 평균 (µg/m³)', 'policy_mean_ug_m3': '정책 후 기간 평균 (µg/m³)',
    'baseline_end_ug_m3': '기준선 종료 농도 (µg/m³)', 'policy_end_ug_m3': '정책 후 종료 농도 (µg/m³)',
    'mean_reduction_ug_m3': '기간 평균 농도 감소 (µg/m³)',
    'exposure_reduction_ug_h_m3': '농도×체류시간 감소 (µg·h/m³)',
    'pv_cost_krw': '지출 현재가치 (원)', 'pv_receipts_krw': '수입·절감 현재가치 (원)',
    'net_present_cashflow_krw': '순현금흐름 현재가치 (원)',
}
CONTEXT = {'region':'평가 지역·시설·실', 'period':'평가기간', 'pollutant':'오염물질', 'boundary':'사업 대상·기준선·정책 후 조건'}


def _table(headers, rows):
    return '<table><thead><tr>'+''.join('<th>'+escape(str(h))+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+escape('미입력' if v is None else str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'


def html_report(doc):
    research = doc['research']
    body = ['<h1>ClicoMap 정책 자료·모델 검토 보고서</h1>', '<p><strong>조건부 검토 · 실측 정책효과 미검증</strong></p>',
            '<p>'+escape(research['question'])+'</p>',
            _table(['평가 항목', '내용'], [(label,doc['context'][k]) for k,label in CONTEXT.items()]),
            '<h2>요약</h2>']
    effect = doc['conditional_effect']
    if effect:
        body += ['<p>'+escape(effect['pathway_name'])+'에 '+escape(effect['name'])+'를 적용했습니다. '
                 '사용자가 입력한 관측 주장·대용값·가정에 따른 조건부 결과입니다. 음수 감소량은 증가를 뜻합니다.</p>',
                 _table(['계산 결과', '값'], [(LABELS[k], f"{effect['values'][k]:,.6g}") for k in LABELS if k in effect['values']]),
                 '<h2>물리식과 평가 경계</h2>', '<p>'+escape(effect['formula'])+'</p>',
                 '<p>'+escape(effect['structure'])+'</p>', '<p>'+escape(effect['boundary'])+'</p>',
                 '<h2>입력값과 근거 구분</h2>', _table(['변수', '단위', '값', '구분', '출처·가정'],
                  [(r['label'], r['unit'], r['value'], r['evidence'], r['source']) for r in effect['inputs']])]
    else:
        body += ['<p>정량 효과 미산출. 모델 미지원 또는 필수 자료·단위 확인이 부족합니다. 아래 자료 요건을 먼저 확보하세요.</p>']
    finance = doc['finance']
    body += ['<h2>사업비·투자 검토</h2>']
    if finance:
        body += ['<p>'+escape(finance['perspective'])+' 관점, '+str(finance['price_and_discount_year'])+
                 '년 불변가격, 실질 할인율 '+f"{finance['real_discount_rate']:.2%}"+'. '+escape(finance['timing'])+'</p>',
                 _table(['항목', '원'], [(LABELS[k], f'{finance[k]:,.2f}') for k in
                         ('pv_cost_krw', 'pv_receipts_krw', 'net_present_cashflow_krw')]),
                 _table(['t', '지출 원', '수입·절감 원', '할인 순현금흐름 원', '구분', '근거'],
                         [(r['year'], r['cost_krw'], r['receipts_krw'], r['present_net_krw'], r['evidence'], r['source'])
                          for r in finance['rows']]), '<p>'+escape(finance['limitation'])+'</p>']
    else:
        body += ['<p>비용 미산출. 지출·절감·교체·잔존가치·기준연도·할인율을 확인해야 합니다.</p>']
    body += ['<ul>'+''.join('<li>'+escape(v)+'</li>' for v in doc['costs_to_review'])+'</ul>',
             '<h2>미확보 자료와 확인사항</h2>',
             '<ul>'+''.join('<li>'+escape(v)+'</li>' for v in doc['issues'])+'</ul>',
             _table(['정책', '필요 자료', '사용자 분류 (미검증)', '출처·가정'],
                    [(r['pathway'], r['requirement'], r['status'], r['reference']) for r in doc['local_data']]),
             '<h2>선택 정책별 모델·한계·자료 요건</h2>']
    for row in research['pathways']:
        body += ['<h3>'+escape(row['name'])+'</h3>', '<p>'+escape(row['model_extension'])+'</p>',
                 '<p>'+escape(row['caveat'])+'</p>',
                 '<ul>'+''.join('<li>'+escape(v)+'</li>' for v in row['required_local_data'])+'</ul>']
        for ref in row['source_refs']:
            url = ref['url']
            if urlsplit(url).scheme in ('https', 'http'):
                body += ['<p><a href="'+escape(url, quote=True)+'">공식 정책·기술 근거</a>'+escape(str(ref.get('pdf_pages', '')))+'</p>']
    body += ['<h2>실제 확보한 방법론 원문</h2><p>아래는 계산 방법 근거이며, 국내 대상 사업장·실내·항만의 관측값이나 사업 단가가 아닙니다.</p>']
    for ref in doc['method_sources']:
        url = ref['url']
        if urlsplit(url).scheme in ('http', 'https'):
            body += ['<p><a href="'+escape(url, quote=True)+'">'+escape(ref['name'])+'</a> · SHA256 '+escape(ref['sha256'])+'</p>']
    body += ['<h2>해석과 재현</h2><p>'+escape(doc['limitation'])+'</p><p>'+escape(doc['package_rule'])+'</p>',
             '<p>자료 검토표의 확보 표시는 사용자 주장입니다. 검증된 관측 효과로 승격하지 않습니다. '
             '해외 배출한계·제거율·2018 USD 비용을 국내 기본값으로 넣지 않았습니다. '
             '함께 선택한 정책들의 효과·비용을 합산하거나 순위를 매기지 않습니다.</p>',
             '<p>보고서 지문: '+fingerprint(doc)+'</p>',
             '<details><summary>입력·결과·근거 버전 JSON</summary><pre>'+escape(dumps(doc))+'</pre></details>']
    return '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>정책 검토 보고서</title><style>body{font-family:system-ui,sans-serif;max-width:1000px;margin:32px auto;padding:0 20px;line-height:1.65;color:#173045}table{border-collapse:collapse;width:100%;display:block;overflow:auto;margin:16px 0}td,th{padding:8px;border:1px solid #ccd8df;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e8f1f4}pre{white-space:pre-wrap;overflow-wrap:anywhere}h2{margin-top:32px}a{color:#096c89}@media print{details{display:none}body{margin:0}}</style>'+''.join(body)+'</html>'


def csv_report(doc):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    def write(*cells):
        # Spreadsheet formula injection protection, including leading whitespace.
        writer.writerow([("'"+v if v.lstrip().startswith(('=', '+', '-', '@')) else v)
                         if isinstance(v, str) else v for v in cells])
    write('구분', '정책/변수', '항목/단위', '값/상태', '출처/설명')
    for k,label in CONTEXT.items(): write('평가 경계', label, '', doc['context'][k], '')
    for row in doc['research']['pathways']:
        write('정책', row['name'], '모델 연결', row['model_extension'], row['caveat'])
        for ref in row['source_refs']: write('정책 근거', row['name'], 'URL', ref['url'], str(ref.get('pdf_pages','')))
    for r in doc['local_data']: write('필요 자료', r['pathway'], r['requirement'], r['status'], r['reference'])
    for issue in doc['issues']: write('확인 필요', '', '', issue, '')
    effect = doc['conditional_effect']
    if effect:
        for r in effect['inputs']: write(r['evidence'], r['label'], r['unit'], r['value'], r['source'])
        for k in LABELS:
            if k in effect['values']: write('조건부 결과', effect['pathway_name'], LABELS[k], effect['values'][k], effect['endpoint'])
        for k in ('formula','structure','boundary'): write('물리모델', effect['name'], k, effect[k], '')
    else: write('미산출', '정량 효과', '', '', '필수 자료·확인 또는 지원 모델 부족')
    finance = doc['finance']
    if finance:
        write('비용 관점', finance['perspective'], '가격·할인 기준연도', finance['price_and_discount_year'], finance['timing'])
        write('비용 조건', '', '실질 할인율', finance['real_discount_rate'], finance['limitation'])
        for r in finance['rows']:
            write('현금흐름', r['year'], '지출 KRW', r['cost_krw'], r['source'])
            write(r['evidence'], r['year'], '수입·절감 KRW', r['receipts_krw'], r['source'])
        for k in ('pv_cost_krw','pv_receipts_krw','net_present_cashflow_krw'): write('조건부 비용', '', LABELS[k], finance[k], '')
    else: write('미산출', '비용', '', '', '현금흐름·할인율·기준연도 미입력 또는 미확인')
    for ref in doc['method_sources']: write('확보한 방법론', ref['name'], ref['sha256'], ref['url'], ref['role'])
    write('해석 한계', '', '', doc['limitation'], doc['package_rule'])
    write('재현 지문', '', '', fingerprint(doc), '')
    return ('\ufeff'+stream.getvalue()).encode('utf-8')
