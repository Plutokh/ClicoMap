"""Deterministic, portable shore-power reports from checked frozen records."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps
from clicomap.planning.shore_power import validate


def display(value):
    if value is None:
        return '미산출'
    return f'{value:,.6g}' if type(value) in (int, float) else str(value)


def summary(doc):
    validate(doc)
    ref, r, x = doc['reference_record'], doc['request'], doc['results']
    text = (f"나라호 {ref['year']}년 발표 기록은 육상전력 {display(ref['shore_kwh'])}kWh, "
            f"전기요금 {display(ref['electricity_krw'])}원입니다. ")
    if r['profile_use'] == 'other_site_proxy':
        text += f"이번 다른 현장은 {display(doc['electricity_kwh'])}kWh·{display(doc['period_hours'])}시간의 사용자 가정입니다. "
    if r['fuel_method'] == 'none':
        return text + '발전기 비교 가정을 선택하지 않아 대체 연료·배출량·비용 차이는 미산출입니다. 설치·전체 운영비·건강편익도 미확보입니다.'
    text += (f"같은 전력공급 가정의 발전기 연료는 {display(x['fuel_l'])}L, "
             f"에너지비 차이(연료비−전기비)는 {display(x['energy_cost_difference_krw'])}원입니다. ")
    text += (f"조건부 현장 NOx 대체량은 {display(x['onsite_nox_kg'])}kg, "
             f"발전 배출을 뺀 순대체량은 {display(x['net_nox_kg'])}kg입니다. ")
    return text + '음수는 비용·배출 증가입니다. PM2.5·건강편익과 전체 순편익은 미산출이며 관측된 정책효과가 아닙니다.'


def comparison_rows(doc):
    validate(doc)
    published = doc['request']['profile_use'] == 'published_case'
    rows = [dict(항목='공급 전력 kWh', 값=display(doc['electricity_kwh']),
                 구분='나라호 연간 발표 집계' if published else '사용자 다른 현장 수요 가정')]
    metrics = [
        ('전기요금 원', 'shore_cost_krw', '나라호 발표 요금' if published else '사용자 전기비 가정'),
        ('대체 발전기 시간 h', 'hours', '조건부 역산; 실제 정박 시간 아님'),
        ('대체 발전기 연료 kg', 'fuel_kg', '동일 전력·연비·밀도 가정'),
        ('대체 발전기 연료 L', 'fuel_l', '동일 전력·연비·밀도 가정'),
        ('대체 발전기 연료비 원', 'fuel_cost_krw', '가정 연료량×명시 단가; 실제 지출 아님'),
        ('에너지비 차이 원 (연료−전기)', 'energy_cost_difference_krw', '동일 가격연도만; 양수 감소·음수 증가'),
        ('현장 NOx 대체 kg', 'onsite_nox_kg', '기술파일·효율 전용 가정'),
        ('전력 공급 NOx kg', 'grid_nox_kg', '사용자 소비단 계수 가정'),
        ('NOx 순대체 kg', 'net_nox_kg', '현장−전력공급; 음수 증가'),
        ('PM2.5 감축 kg', 'pm25_kg', '현장 배출·전력 계수 미확보'),
        ('설치 정산비 원', 'capex_krw', '같은 설비 비용 미확보'),
        ('전체 운영비 원', 'full_opex_krw', '접속·정비·노무 등 미확보'),
        ('NPV 원', 'npv_krw', '수명·전체 현금흐름 미확보'),
        ('감축단가 원/kg', 'cost_per_kg_krw', '전체 대응 비용·감축량 미확보'),
        ('건강편익 원', 'health_benefit_krw', '농도·노출·건강반응 미연결'),
    ]
    rows += [dict(항목=label, 값=display(doc['results'][key]), 구분=status) for label, key, status in metrics]
    return rows


def _table(rows, keys=None):
    if not rows:
        return ''
    keys = list(rows[0]) if keys is None else keys
    return ('<div class="scroll"><table><thead><tr>' + ''.join('<th>' + escape(str(k)) + '</th>' for k in keys)
            + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join('<td>' + escape(display(row[k])) + '</td>' for k in keys)
            + '</tr>' for row in rows) + '</tbody></table></div>')


def html_report(doc):
    validate(doc)
    data = doc['source_snapshot']
    pieces = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>육상전력 근거·비교 보고서</title><style>body{font:16px/1.7 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#17384a}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd8e0;padding:10px;text-align:left}th{background:#edf4f7}.scroll{overflow:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}.note{background:#fff2d9;padding:16px}</style>',
        '<h1>' + escape(doc['title']) + '</h1><p>질문: ' + escape(doc['request']['question']) + '</p>',
        '<p class="note">' + escape(summary(doc)) + '</p>',
        '<h2>확정한 범위와 결과</h2><p>' + escape(doc['request']['site_note']) + '</p>',
        _table(comparison_rows(doc)),
        '<h2>연도별 공개 기록 (현장 시계열 참고)</h2>',
        _table([dict(출처연도=p['year'], 전력_kWh=p['shore_kwh'], 전기요금_원=p['electricity_krw'],
                     경유_연평균_원_L=p['mgo_krw_l']) for p in data['case']['records']]),
        '<p>5개 연간 집계의 변화는 정박일수·운전·요금의 변화가 함께 포함됩니다. 정책 전후 대조군·인과효과·다른 선박의 추세로 해석하지 않습니다.</p>',
        '<h2>계산 방법</h2><p>' + escape(doc['formula']) + '</p>',
        _table(doc['segments'], ['load_fraction', 'energy_share', 'hours', 'electric_kwh',
                                'sfoc_g_shaft_kwh', 'fuel_kg']), '<h2>미확보 항목</h2><ul>']
    pieces += ['<li>' + escape(x) + '</li>' for x in doc['missing_inputs']]
    pieces += ['</ul><h2>가정과 적용 한계</h2><ul>']
    pieces += ['<li>' + escape(x) + '</li>' for x in doc['limitations']]
    pieces += ['</ul><h2>선택한 조건</h2><pre>' + escape(dumps(doc['request'])) + '</pre>',
               '<h2>참고 발전기 곡선의 기준조건</h2><pre>' + escape(dumps(data['engine'])) + '</pre>',
               '<h2>출처와 보존 해시</h2>']
    source_order = ['nara_amp_2024.html', 'nara_amp_2024.pdf', 'hyundai_h1728_2022_mirror.pdf']
    source_ids = [key for key in source_order if key in data['sources']]
    source_ids += sorted(set(data['sources']) - set(source_order))
    for key in source_ids:
        source = data['sources'][key]
        url = source['url']
        title = escape(source.get('title', source['id']))
        parts = urlsplit(url)
        link = '<a href="' + escape(url, quote=True) + '">' + title + '</a>' if parts.scheme in ('http', 'https') and parts.netloc else title
        pieces.append('<p>' + link + '<br>' + escape(source.get('sha256', '')) + '</p>')
    pieces += ['<p>모델 ' + escape(doc['model_version']) + ' · 입력·결과 지문 ' + escape(doc['seal']) + '</p>',
        '<p>해시는 파일 무결성과 저장된 근거에 대한 계산 일관성 검사입니다. 발행기관의 전자서명이나 현장 성능 인증이 아닙니다.</p>',
        '<details><summary>전체 입력·근거·결과·버전 기록</summary><pre>' + escape(dumps(doc)) + '</pre></details></html>']
    return ''.join(pieces)


def csv_report(doc):
    validate(doc)
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    # Untrusted strings occur only within JSON objects, never as formula cells.
    writer.writerow(['section', 'index', 'value_json'])
    writer.writerow(['document', 0, dumps(doc)])
    for i, row in enumerate(comparison_rows(doc)):
        writer.writerow(['metric', i, dumps(row)])
    return '\ufeff' + stream.getvalue()
