"""Portable source and scenario report; all presentation uses the frozen result."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint


def display(value):
    return '미산출' if value is None else f'{value:,.6g}' if type(value) in (int,float) else str(value)


def summary(doc):
    a, b, s = doc['reference'], doc['alternative'], doc['savings']
    basis = '같은 운전시간' if doc['request']['basis'] == 'equal_hours' else '같은 열공급량을 효율 가정으로 맞춘'
    cost = '연료단가가 없어 연료비는 미산출입니다.' if s['gas_cost_krw'] is None else f"동일 단가 가정에서 연료비 차이(기준−대안)는 {display(s['gas_cost_krw'])}원입니다."
    return (f"{basis} 비교에서 필요 운전시간은 {display(a['hours'])}→{display(b['hours'])}시간, "
        f"연료 사용량은 {display(a['fuel_nm3'])}→{display(b['fuel_nm3'])}Nm³입니다. {cost} "
        f"시험점/보간 NOx 농도는 {display(a['nox_ppm_4pct_o2'])}→{display(b['nox_ppm_4pct_o2'])}ppm(산소4% 보정)입니다. "
        '농도 차이는 감축 중량이 아니며, NOx kg·PM2.5·건강편익과 전체 순편익은 미산출입니다.')


def comparison_rows(doc):
    cols = [('부하 %','load_percent'), ('연료 유량 Nm³/h','fuel_nm3_h'),
        ('NOx ppm (O2 4%)','nox_ppm_4pct_o2'), ('CO ppm (O2 4%)','co_ppm_4pct_o2'),
        ('필요 운전시간 h','hours'), ('연료 사용량 Nm³','fuel_nm3'),
        ('가정 유효열 kWh','useful_heat_kwh'), ('가정 연료비 원','gas_cost_krw')]
    return [dict(항목=label, 기준=display(doc['reference'][key]), 대안=display(doc['alternative'][key]),
        구분='입력 운전조건' if key=='load_percent' else '검사점/보간 응답' if key in ('fuel_nm3_h','nox_ppm_4pct_o2','co_ppm_4pct_o2') else '사용자 조건·가정에 따른 산출') for label,key in cols]


def _table(rows):
    if not rows:
        return ''
    cols = list(rows[0])
    return '<div class="scroll"><table><tr>' + ''.join('<th>'+escape(str(k))+'</th>' for k in cols) + '</tr>' + ''.join(
        '<tr>'+''.join('<td>'+escape(display(r[k]))+'</td>' for k in cols)+'</tr>' for r in rows) + '</table></div>'


def html_report(doc):
    p = doc['profile_snapshot']
    pieces = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;max-width:1120px;margin:32px auto;padding:0 24px;color:#17384a}h1{line-height:1.3}.note{padding:16px;background:#fff1d9;border-left:4px solid #c88300}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdae2;padding:10px;text-align:left;vertical-align:top}th{background:#edf4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">2015년 LB-800 / 10t/h 보일러의 특허 첨부 검사결과서 사본입니다. 다른 현장의 실측 성능과 구분합니다. 현재 목록의2020년 성적발급일로2015년 시험값을 갱신하지 않았습니다.</p>',
        '<p>'+escape(summary(doc))+'</p><h2>조건 확인과 결과</h2>', _table(comparison_rows(doc)),
        '<p>기준 응답: '+escape(doc['reference']['status'])+' / 대안 응답: '+escape(doc['alternative']['status'])+'</p>',
        '<p>연료 차이(기준−대안): '+escape(display(doc['savings']['fuel_nm3']))+'Nm³. 음수는 증가입니다. 같은 시간 비교에서는 유효열량이 미확보여서 에너지 효율 개선으로 해석할 수 없습니다.</p>',
        '<h2>실제로 확보한 검사사본 측정값</h2>',
        _table([{'실제 부하 %':r['load_percent'],'명목 구간':r['nominal_load_band'],'연료 Nm³/h':r['fuel_nm3_h'],
            'NOx ppm (O2 4%)':r['nox_ppm_4pct_o2'],'CO ppm (O2 4%)':r['co_ppm_4pct_o2']} for r in p['points']]),
        '<p>신청자 제시 NOx28.8ppm·저감효율60%와 측정표 보고 평균30.2ppm을 구분합니다. 신청자60%를 정책 감축률로 사용하지 않았습니다.</p>',
        '<h2>사용자가 확인한 조건·가정</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>계산 방법과 한계</h2><p>'+escape(doc['method'])+'</p><p>같은 열공급량: 대안 연료량 = 기준 연료량 × 기준 효율 ÷ 대안 효율. 대안 시간 = 대안 연료량 ÷ 대안 연료유량. 유효열 kWh = 기준 연료량 × 저위발열량 MJ/Nm³ × 기준 효율 ÷ 3.6. 연료비 차이 = (기준 연료량−대안 연료량)×동일 단가. 효율이 같으면 연료 차이는0입니다.</p><ul>']
    pieces.extend('<li>'+escape(x)+'</li>' for x in doc['limitations'])
    pieces.extend(['</ul><h2>다음으로 확보해야 할 자료</h2>',_table(doc['missing_inputs']), '<h2>출처와 보존 해시</h2>'])
    for s in doc['source_snapshot']['sources']:
        if urlsplit(s['url']).scheme in ('https','http'):
            pieces.append('<p><a href="'+escape(s['url'],quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['locator'])+'<br>'+escape(s['status'])+'<br>SHA256 '+escape(s['sha256'])+'</p>')
    pieces.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 입력·근거·결과·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(pieces)


def csv_report(doc):
    s = io.StringIO(newline=''); w = csv.writer(s, lineterminator='\n')
    w.writerow(['section','index','value_json']); w.writerow(['document',0,dumps(doc)])
    for i,p in enumerate(doc['profile_snapshot']['points']):
        w.writerow(['inspection_point',i,dumps(p)])
    return '\ufeff'+s.getvalue()
