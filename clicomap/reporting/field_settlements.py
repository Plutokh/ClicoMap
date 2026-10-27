"""Inspect reported completion amounts and visibly separate assumed allocations."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint


def _cell(v):
    if v is None:
        return '미산출'
    if type(v) is float:
        return f'{v:,.6f}'.rstrip('0').rstrip('.')
    if type(v) is int and abs(v) >= 10000:
        return f'{v:,}'
    return escape(str(v))


def _table(rows, cols):
    return '<div class="scroll"><table><thead><tr>' + ''.join('<th>'+escape(label)+'</th>' for key,label in cols) + '</tr></thead><tbody>' + ''.join(
        '<tr>' + ''.join('<td>'+_cell(r.get(key))+'</td>' for key,label in cols) + '</tr>' for r in rows) + '</tbody></table></div>'


def html_report(doc):
    c = doc['selected_contract']; cost = doc['cost']; comparison = doc['comparison']
    parts = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;max-width:1280px;margin:32px auto;padding:0 24px;color:#163042}h1{line-height:1.3}.note{background:#fff3da;padding:18px;border-left:4px solid #ce8700}.scroll{overflow:auto;margin:18px 0}table{border-collapse:collapse;width:100%}th,td{border:1px solid #cfdae2;padding:9px;vertical-align:top;min-width:88px}th{background:#edf4f7;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}.numbers{display:flex;gap:24px;flex-wrap:wrap}.numbers div{padding:16px;background:#edf4f7}.numbers strong{font-size:23px;display:block}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p class="note">준공금액은 계약 완료 기준의 공식 보고액입니다. 지급일자별 현금 지급액·연간 운영비·기술별 증분비용은 미확보입니다. 배출 보고 차이는 정책의 인과감축량이 아닙니다.</p>',
        '<div class="numbers"><div>계약금액<strong>'+_cell(c['contract_amount_krw'])+'원</strong></div><div>준공금액<strong>'+_cell(c['completion_amount_krw'])+'원</strong></div><div>계약일~준공일<strong>'+escape(c['contract_start'])+' ~ '+escape(c['contract_end'])+'</strong></div></div>',
        '<h2>측정용역 비용의 연결 범위</h2><p>'+escape(c['title'])+' · '+escape(c['provider'])+'</p>',
        '<p>낙찰 단가 표시 '+escape(c['unit_award_display_raw'])+'원과 위 계약·준공금액은 별개 단계입니다. 금액들을 합산하지 않았습니다. 부가세 기준은 미확보입니다.</p>',
        '<p>연결 방식: '+escape(c['match_type'])+'. 원문 '+escape(c['source_id'])+' / '+escape(c['sheet'])+' / '+escape(c['cell_range'])+'.</p>',
        '<p>'+escape(c['scope'])+'</p><h2>기간·귀속·기준안 가정에 따른 비용</h2>',
        '<p>아래 결과는 명시한 가정에 따른 시나리오입니다. 가정을 입력하지 않으면 연간·증분 비용을 산출하지 않습니다. 실제 측정횟수·계절성과 연간 반복 여부는 확인되지 않았습니다.</p>',
        _table([cost],[('reported_completion_krw','공개 준공금액 원'),('assumed_service_days','가정 수행일수'),('reference_year_days','환산 기준연도 일수'),
            ('assumed_gross_annual_cost_krw','가정 연간비용 원'),('assumed_attributed_annual_cost_krw','가정 귀속 연간비용 원'),
            ('assumed_counterfactual_annual_cost_krw','가정 기준안 연간비용 원'),('assumed_incremental_annual_cost_krw','가정 연간증분 원'),('actual_incremental_annual_om_krw','실제 연간증분 원')]),
        '<pre>'+escape(dumps(cost['assumptions']))+'</pre>',
        _table(cost['assumed_calendar_allocation'],[('year','연도'),('days','기간 일수'),('assumed_period_cost_krw','가정 기간배분 원'),('assumed_attributed_period_cost_krw','가정 귀속배분 원'),('status','구분')]),
        '<h2>2018~2024년 지사 공개 실적</h2><p>2023년부터 먼지 명칭은 TSP이고 합계행은 없습니다. PM2.5는 전 기간 미확보입니다. 2023년부터 직접 표시된 TJ를 사용했고, 주석 안의 예전 숨은 값·환산코드를 적용하지 않았습니다.</p>',
        _table(comparison['series'],[('year','연도'),('nox_t','NOx t'),('sox_t','SOx t'),('dust_t','원문 먼지 t'),('dust_label','원문 입경'),('total_air_reported_t','원문 합계 t'),('pm25_t','PM2.5 t'),('energy_display_tj','원문 총에너지 TJ'),('nox_kg_per_total_energy_tj','기술통계 NOx kg/TJ')]),
        '<h2>'+str(comparison['before_year'])+'~'+str(comparison['after_year'])+'년 보고 차이</h2>',
        _table(comparison['differences'],[('pollutant','물질'),('before_t','이전 t'),('after_t','이후 t'),('before_basis','이전 경계'),('after_basis','이후 경계'),('reported_difference_t','보고 차이 t'),('status','해석'),('causal_reduction_kg','인과감축 kg')]),
        '<h2>설치·정비 계약 후보와 제외 사유</h2><p>본사 추가분 공고의 버너24대와 품목1식은 서로 다른 단위입니다. 용인2기에 균등 배분하지 않았습니다. 환경정보 투자 보고액과 본사 준공금액도 합산하지 않았습니다.</p>',
        _table(doc['contract_records'],[('title','계약'),('site_scope','현장 범위'),('contract_amount_krw','계약금액 원'),('completion_amount_krw','준공금액 원'),('burner_count','공고 버너 대수'),('yongin_allocated_installation_krw','용인 배분 설치비 원'),('exclusion','연간 증분비용 제외 사유')]),
        '<h2>계산식·미확보</h2><ul>']
    parts.extend('<li>'+escape(x)+'</li>' for x in doc['formulas']+doc['limitations'])
    parts.append('</ul><p>현재 기간비용 환산은 시간비례 가정입니다. 검증된 비선형 부분부하 연소곡선·정책 인과모형이 아닙니다. 실제 원/kg·실현NPV·PM2.5·건강편익은 미산출입니다.</p><h2>원문·위치·보존 해시</h2>')
    for s in doc['source_snapshot']['sources']:
        url = s['source_page']
        if urlsplit(url).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(url,quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['locator'])+'<br><small>SHA256 '+escape(s['sha256'])+'</small></p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 입력·근거·결과·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    s = io.StringIO(newline=''); w = csv.writer(s)
    w.writerow(['section','index','value_json']); w.writerow(['document',0,dumps(doc)])
    for name, rows in [('annual',doc['comparison']['series']),('difference',doc['comparison']['differences']),
                       ('contracts',doc['contract_records']),('assumed_calendar_allocation',doc['cost']['assumed_calendar_allocation'])]:
        for i,r in enumerate(rows):
            w.writerow([name,i,dumps(r)])
    return '\ufeff'+s.getvalue()
