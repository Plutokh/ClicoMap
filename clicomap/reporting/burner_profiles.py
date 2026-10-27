"""Human-readable audit report with complete typed replay in HTML/CSV."""
import csv
from html import escape
import io
from urllib.parse import urlsplit
from clicomap.planning.documents import dumps,fingerprint


def _cell(v):
    if v is None:return '미산출'
    if isinstance(v,float):return f'{v:,.6g}'
    return escape(str(v))


def _table(rows,columns):
    return '<table><tr>'+''.join('<th>'+escape(v)+'</th>' for _,v in columns)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+_cell(r.get(k))+'</td>' for k,_ in columns)+'</tr>' for r in rows)+'</table>'


def html_report(doc,sources):
    s=doc['service'];c=doc['cost_context']
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>보일러 유형별 측정계수 비교</title><style>body{font:16px/1.7 system-ui;max-width:1250px;margin:30px auto;padding:0 24px;color:#173045}table{display:block;overflow:auto;border-collapse:collapse;margin:20px 0}td,th{border:1px solid #c8d4dc;padding:9px;text-align:left;vertical-align:top}th{background:#edf3f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}.note{padding:16px;background:#fff3da}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p class="note">국내 측정군을 가구 신축대안에 전용한 조건부 비교입니다. 현장 인과효과·실제 투자 수익이 아닙니다. PM2.5 결과는 여과성 범위의 잠정 대용 비교이며 응축성·2차 생성·완전한 총PM2.5는 미산출입니다.</p>',
        '<h2>원문 기준선과 같은 서비스</h2><p>원문 대안은 콘덴싱 보일러 효율92.3%를 적용했습니다. 일반형으로 바꿀 때 연료를 고정하지 않고 같은 유효난방서비스를 가정해 효율비로 보정합니다.</p>',
        '<p>원문 가스 '+_cell(s['reference_gas_mj'])+' MJ · 원문 효율 '+_cell(s['reference_efficiency'])+' · 가정 유효열 '+_cell(s['assumed_useful_heating_mj'])+' MJ</p>',
        '<p>가구 지열 '+_cell(s['household_geo_kwh'])+' kWh − 대안 냉방 '+_cell(s['household_baseline_cooling_kwh'])+' kWh − 가스보일러 보조전력 = 증감 '+_cell(s['additional_electric_kwh'])+' kWh</p>',
        '<p>전체 설비 계량408,620kWh를 가구부하로 쓰지 않습니다. 가스보일러 보조전력 미입력은0이 아닙니다.</p>',
        '<pre>'+escape(dumps(doc['inputs']))+'</pre>',
        '<h2>유형별 연료·과거 요금 성분</h2>',
        _table(doc['activities'],[('profile','유형'),('thermal_efficiency','가정 효율'),('gas_mj','가스 MJ'),
            ('gas_nm3','가스 Nm³'),('historical_gas_charge_krw','과거 요금 가스비 원/년'),('missing','미확정')]),
        '<h2>후단 질량·상류 증감</h2><p>양수는 조건부 순대체, 음수는 증가입니다. LNB·SCR·입자필터의 적용 여부를 물질별로 구분하고 측정 후단계수에 추가 효율을 곱하지 않았습니다.</p>',
        _table(doc['rows'],[('boiler_profile','보일러 유형'),('grid','발전원 대용'),('pollutant','물질'),
            ('apcd','측정 방지상태'),('onsite_outlet_replaced_kg','후단대체 kg'),
            ('upstream_change_kg','상류 증감 kg'),('conditional_net_replaced_kg','조건부 순대체 kg'),('missing','미확정')]),
        '<h2>같은 사례의 비용 근거</h2><p>지열 시공비 보고 '+_cell(c['reported_geo_capex_krw'])+'원 · 콘덴싱 신축대안 추정 '+_cell(c['source_hypothetical_baseline_capex_krw'])+'원.</p><p>'+escape(c['status'])+'</p>',
        '<p>가스비 성분 외 실제 전체 O&M·실현NPV·원/kg·건강편익·사회적BCR은 미산출입니다.</p>',
        '<h2>식·근거 불일치·미확보</h2><ul>']
    parts.extend('<li>'+escape(x)+'</li>' for x in doc['formulas']+doc['limitations'])
    parts.append('</ul><h2>응축성 먼지 추가 원문 검토</h2><p>별도2023연구는 원문을 확보했으나 질량 계수 채택을 보류했습니다.</p><ul>')
    parts.extend('<li>'+escape(x)+'</li>' for x in doc['particle_audit']['reasons'])
    parts.append('</ul><h2>원문·SHA256</h2>')
    for source in sources.values():
        url=source.get('url',source.get('request_url',''))
        if urlsplit(url).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(url,quote=True)+'">'+escape(source.get('title',source['id']))+'</a> · '+escape(source['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>입력・결과・원문 스냅샷・버전 JSON</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    stream=io.StringIO(newline='');w=csv.writer(stream)
    w.writerow(['section','index','value_json']);w.writerow(['document',0,dumps(doc)])
    for section in ('activities','rows'):
        for i,r in enumerate(doc[section]):w.writerow([section,i,dumps(r)])
    return '\ufeff'+stream.getvalue()
