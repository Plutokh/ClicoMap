"""Replayable report with observed totals and forecast finance kept separate."""
import csv
from html import escape
import io
from urllib.parse import urlsplit
from clicomap.planning.documents import dumps,fingerprint

def _cell(v):
    if v is None:return '미산출'
    if isinstance(v,float):
        return f'{v:,.8f}'.rstrip('0').rstrip('.') if abs(v)>=1e-8 or v==0 else f'{v:.6g}'
    if type(v) is int and abs(v)>=10000:return f'{v:,}'
    return escape(str(v))

def _table(rows,cols):
    return '<table><tr>'+''.join('<th>'+escape(v)+'</th>' for k,v in cols)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+_cell(r.get(k))+'</td>' for k,v in cols)+'</tr>' for r in rows)+'</table>'

def html_report(doc,sources):
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>용인지사 같은 현장 근거</title><style>body{font:16px/1.7 system-ui;max-width:1250px;margin:30px auto;padding:0 24px;color:#173045}table{display:block;overflow:auto;border-collapse:collapse;margin:20px 0}td,th{border:1px solid #c8d4dc;padding:9px;text-align:left}th{background:#edf3f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}.note{padding:16px;background:#fff3da}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p class="note">사업장 연간 보고량, 호기군별 설치보고액, 허가조건 예상감축을 구분했습니다. 연간 보고 차이는 정책 인과효과가 아닙니다. 실제 전체 운영비·원/kg·실현NPV·PM2.5·건강편익은 미산출입니다.</p>',
        '<h2>연간 공개 실적</h2><p>용인·동백 열원을 포함한 지사 보고입니다. 원문 먼지PM은 PM2.5로 전용하지 않았습니다. 에너지 총량의2021년 단위 전환과 사이트 소수3자리 내림을 보존했습니다.</p>',
        _table(doc['trend']['series'],[('year','연도'),('nox_t','NOx t'),('sox_t','SOx t'),('pm_unresolved_t','원문 먼지PM t'),
            ('pm25_t','PM2.5 t'),('energy_display_tj','총에너지 TJ (원문 표시)'),('nox_kg_per_total_energy_tj','기술통계 NOx kg/TJ')]),
        '<h2>선택 연도 보고 차이</h2><p>'+_cell(doc['trend']['before_year'])+'→'+_cell(doc['trend']['after_year'])+'년. 양수는 보고량 감소, 음수는 증가. 가동량·열수요·증기설비 사용중지·기상 등이 통제되지 않았습니다.</p>',
        _table(doc['trend']['rows'],[('pollutant','물질'),('before_t','이전 t'),('after_t','이후 t'),('reported_difference_t','보고 차이 t'),('reported_reduction_fraction','보고 변화비'),('causal_reduction_kg','인과감축 kg')]),
        '<h2>구분한 투자2건과 조건부 연간화</h2><p>동일 사업의 의무5/12 중복 등록을 제거했습니다. 보고 총투자비는 지급원장이 아닙니다. 아래 원/kg의 분모는89일 허가조건 예상량이며 연간 보고 차이가 아닙니다.</p>',
        _table(doc['project_rows'],[('project','사업'),('reported_capex_krw','보고 설치비 원'),('reported_forecast_t_year','허가 예상 t/년'),
            ('assumed_annualized_capex_krw','가정 설치비 연간화 원/년'),('assumed_incremental_om_krw_year','가정 증분O&M 원/년'),
            ('forecast_capex_only_krw_per_kg','예상분모 설치비만 원/kg'),('forecast_scenario_cost_krw_per_kg','예상분모 시나리오 원/kg'),('missing','미확정')]),
        '<pre>'+escape(dumps(doc['totals']))+'</pre><h2>효율·후단 질량 경계</h2>',
        _table(doc['controls'],[('label','호기군'),('before','이전 효율'),('after','이후 효율'),('efficiency_point_change','방지 전 기준 차이'),
            ('relative_baseline_outlet_reduction','기존 후단 대비 비율'),('observed_reduction_kg','실측감축 kg')]),
        '<p>실제 호기별 기준 질량은 미확보입니다. 선택 입력이 있으면 사용자 질량 가정으로만 계산합니다.</p><pre>'+escape(dumps(doc['custom_control']))+'</pre>',
        '<h2>운영비 공개계약 검토</h2><p>단가계약의 낙찰표시액을 연간 운영비로 대입하지 않았습니다.</p>',
        _table(doc['contract_review']['contracts'],[('title','공고'),('notice_no','공고번호'),('award_amount_raw','낙찰표시 원문'),('amount_basis','단위·경계'),('annual_cost_krw','연간비용 원'),('actual_paid_krw','실제정산 원')]),
        '<h2>입력·식·미확보</h2><pre>'+escape(dumps(doc['inputs']))+'</pre><ul>']
    parts.extend('<li>'+escape(x)+'</li>' for x in doc['formulas']+doc['limitations']+doc['contract_review']['limitations'])
    parts.append('</ul><h2>확보 원문·SHA256</h2>')
    for s in sources.values():
        if urlsplit(s['url']).scheme in ['http','https']:
            parts.append('<p><a href="'+escape(s['url'],quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 입력·결과·근거 스냅샷·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)

def csv_report(doc):
    s=io.StringIO(newline='');w=csv.writer(s);w.writerow(['section','index','value_json']);w.writerow(['document',0,dumps(doc)])
    for name,rows in [('annual',doc['trend']['series']),('difference',doc['trend']['rows']),('projects',doc['project_rows']),('controls',doc['controls'])]:
        for i,r in enumerate(rows):w.writerow([name,i,dumps(r)])
    return '\ufeff'+s.getvalue()
