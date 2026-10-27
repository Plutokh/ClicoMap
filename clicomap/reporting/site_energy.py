"""Escaped, reproducible domestic energy/cost report exports."""
import csv
from html import escape
import io
import json

from clicomap.planning.documents import dumps, fingerprint


def _cell(value):
    if value is None:
        return '미산출'
    if isinstance(value,float):
        return f'{value:,.6g}'
    if isinstance(value,int) and not isinstance(value,bool):
        return f'{value:,}'
    return escape(str(value))


def _table(rows, columns):
    header = ''.join('<th>'+escape(label)+'</th>' for _,label in columns)
    body = ''.join('<tr>'+''.join('<td>'+_cell(row.get(key))+'</td>' for key,_ in columns)+'</tr>' for row in rows)
    return '<table><thead><tr>'+header+'</tr></thead><tbody>'+body+'</tbody></table>'


def html_report(doc, sources):
    measurement = doc['measurement']
    projection = doc['projection']
    parts = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>국내 현장 운전·비용 검토</title><style>body{font:16px/1.65 system-ui,sans-serif;color:#173045;max-width:1200px;margin:30px auto;padding:0 22px}table{border-collapse:collapse;width:100%;display:block;overflow:auto;margin:20px 0}td,th{padding:9px;border:1px solid #cad6dc;text-align:left;vertical-align:top}th{background:#e9f1f5}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#086882}.notice{background:#fff5dc;padding:16px}</style>',
        '<h1>'+escape(doc['title'])+'</h1>',
        '<p class="notice">실측 집계·시공비 보고·연구자 추정·유지관리 가정을 분리합니다. 실제 정책 인과효과·실현 투자수익 보고서가 아닙니다.</p>',
        '<h2>전체 시스템 실측 집계 (2021)</h2>',
        '<p>'+escape(measurement['scope'])+'</p>',
        '<p>생산열량 '+_cell(measurement['totals']['produced_thermal_kwh'])+' kWh · 시스템 전력 '+_cell(measurement['totals']['system_electric_kwh'])+' kWh · 히트펌프 전력 '+_cell(measurement['totals']['heat_pump_electric_kwh'])+' kWh</p>',
        '<p>합계로 계산한 시스템 COP '+_cell(measurement['annual_system_cop'])+' · 월별 COP 산술평균 '+_cell(measurement['arithmetic_mean_monthly_system_cop'])+' · 히트펌프 단독 COP '+_cell(measurement['annual_heat_pump_cop'])+'</p>',
        '<p>'+escape(measurement['excluded_intervals'])+'</p>',
        _table(measurement['rows'],[('month','월'),('produced_thermal_kwh','생산열 kWh'),
            ('system_electric_kwh','시스템 전력 kWh'),('heat_pump_electric_kwh','히트펌프 전력 kWh'),
            ('auxiliary_electric_kwh','보조 전력 kWh'),('system_cop','합산 COP'),('locator','원문 위치')]),
        '<h2>별도 경계: 가구부하 추정과 비용 시나리오</h2>',
        '<p>'+escape(projection['status'])+' · '+escape(projection['allocation'])+'</p>',
        '<p>'+escape(projection['annual_energy_price_basis'])+' · '+escape(projection['annual_project_om_status'])+'</p>',
        '<p>전체 시스템 실측 전력으로 가구 추정 비용을 재계산하지 않았습니다. 전통 가스보일러+에어컨은 가상 신축 대안입니다.</p>',
        '<p>조건부 비용 현재가치 차액 (전통−지열) '+_cell(projection['cost_benefit_pv_krw'])+' KRW. 양수는 이 계산 범위의 비용 우위, 음수는 비용 증가입니다.</p>',
        '<p>최초 누적차액 비음수 연차 '+_cell(projection['first_nonnegative_cumulative_year'])+' · 남은 분석기간 내 비음수 유지 연차 '+_cell(projection['sustained_nonnegative_within_horizon_year'])+'</p>',
        '<p>입력 '+escape(json.dumps(doc['inputs'],ensure_ascii=False))+'</p>',
        '<p>'+escape(projection['endpoint_convention'])+'</p>',
        _table(projection['comparison'],[('year','연차'),('project_cost_pv_krw','지열 비용 PV KRW'),
            ('baseline_cost_pv_krw','전통 비용 PV KRW'),('benefit_pv_krw','차액 PV KRW'),
            ('cumulative_benefit_pv_krw','누적 차액 PV KRW')]),
        '<h3>설비 수명·교체 사건</h3>',
        '<p>기본 수명은 표4-1/4-3을 사용합니다. 실내 기계실 장비를10년으로 바꾸는 경우는 입력에 기록된 별도 가정입니다. 교체비는 기존 설비비에 연간 비용변화율을 적용한 추정입니다.</p>',
        _table([dict(year=r['year'],items=', '.join(x['item'] for x in r['replacement_items']),replacement_krw=r['replacement_krw'])
                for r in projection['project']['rows'] if r['replacement_items']],
               [('year','지열 교체연차'),('items','교체 대상'),('replacement_krw','교체비 KRW')]),
        '<p>계산에서 빠진 항목: '+escape(' / '.join(projection['omissions']))+'</p>',
        '<h2>추가 확보한 국내 사업 자료</h2>',
        '<p>원문 보고값과 재계산을 함께 보존했습니다. 아래 단순 비율은 유지관리·교체·금융을 반영한 투자수익이 아닙니다. 익명 사업의 실명을 추정하지 않습니다.</p>',
        _table(doc['investment_review'],[('label','사업·묶음'),('status','근거 구분'),('investment_krw','투자 보고 KRW'),
            ('reported_saved_toe_year','보고 절감 toe/년'),('subtracted_saved_toe_year','전후 차감 toe/년'),
            ('formula_energy_saving_krw_year','식 재계산 에너지차액 KRW/년'),
            ('energy_only_simple_ratio_years','투자/에너지차액 년'),('reported_payback_years','보고 회수 년'),('locator','위치')]),
        '<h2>미확보·불일치·모델 한계</h2><ul>',
    ]
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['limitations'])
    parts.extend(['</ul><p>실제 연간 O&M·실현 NPV·순 NOx·순 PM2.5·건강편익·원/kg·사회적 BCR은 미산출입니다.</p>',
                  '<h2>원문</h2>'])
    for source in sources.values():
        parts.append('<p><a href="'+escape(source['url'],quote=True)+'">'+escape(source['title'])+'</a> · SHA256 '+escape(source['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문 '+escape(fingerprint(doc))+'</p><details><summary>재현 입력·결과·버전 JSON</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    """JSON cells preserve types/nulls and make the complete report replayable."""
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['section','index','value_json'])
    writer.writerow(['document','0',dumps(doc)])
    for section,rows in [('measurement',doc['measurement']['rows']),
                         ('household_estimation',doc['household_estimation']['rows']),
                         ('projection',doc['projection']['comparison']),
                         ('investment_review',doc['investment_review'])]:
        for i,row in enumerate(rows):
            writer.writerow([section,str(i),json.dumps(row,ensure_ascii=False,allow_nan=False,sort_keys=True)])
    return '\ufeff'+stream.getvalue()
