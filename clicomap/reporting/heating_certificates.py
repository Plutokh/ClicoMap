"""Report the selected test condition, assumptions and legitimate missing outputs."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint


def display(v):
    return '미산출' if v is None else f'{v:,.6g}' if type(v) in (int,float) else str(v)


def summary(doc):
    r=doc['result']; c=doc['condition_snapshot']; hp=doc['heatpump_snapshot']
    saving=r['assumed_energy_cost_saving_krw']
    cost='부대전력 또는 요금이 없어 에너지비 차이는 미산출입니다.' if saving is None else f"확인한 가격·부대전력 가정의 에너지비 차이(기준−대안)는 {display(saving)}원입니다."
    return (f"{c['label']} 시험조건의 {hp['model']} COP {display(hp['heating_cop'][c['id']])}를 적용하면 "
        f"유효열 {display(r['useful_heat_kwh'])}kWh에 본체 전력 {display(r['heatpump_main_kwh'])}kWh가 필요합니다. "
        f"기준 보일러의 HHV효율 보고값을 적용한 LNG는 {display(r['gas_nm3'])}Nm³입니다. {cost} "
        '현장 계절성·저온 부하 충족·실제 설치비·전체 순편익·PM2.5·건강편익은 미확정입니다.')


def result_rows(doc):
    r=doc['result']
    return [dict(항목=label,값=display(r[key]),단위=unit,구분=status) for key,label,unit,status in [
        ('reported_test_capacity_w','선택 시험조건 능력 보고값','W','공단 세부 열; 정격/실측 구분은 원문 참조'),
        ('reported_test_effective_power_w','선택 시험조건 유효소비전력 보고값','W','공단 세부 열 보고값'),
        ('gas_nm3','기준 LNG','Nm³','HHV효율 보고값의 현장 전용 가정'),
        ('heatpump_main_kwh','대안 본체전력','kWh','해당 시험 COP의 현장 전용 가정'),
        ('heatpump_total_kwh','대안 전체전력','kWh','부대전력 입력 시 산출'),
        ('additional_power_kwh','순 추가전력','kWh','양쪽 부대전력 입력 시 산출'),
        ('assumed_energy_cost_saving_krw','에너지비 차이 (기준−대안)','원','입력 가격·부대전력 시나리오'),
        ('assumed_additional_power_nox_kg','추가전력 NOx','kg','선택 발전소 연간 원단위 대용'),
        ('assumed_net_nox_reduction_kg','순 NOx 감축','kg','보일러 계수·전력 대용 모두 필요'),
        ('pm25_reduction_kg','순 PM2.5 감축','kg','미확보'),
        ('health_benefit_krw','건강편익','원','미확보'),
        ('full_net_benefit_krw','전체 순편익','원','실제 설치·증분운영비 미확보')]]


def _table(rows):
    if not rows:return ''
    keys=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(row[k]))+'</td>' for k in keys)+'</tr>' for row in rows)+'</table></div>'


def html_report(doc):
    source=doc['source_snapshot']['sources']
    p=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;color:#16384a;max-width:1100px;margin:32px auto;padding:0 24px}.note{background:#fff1d9;border-left:4px solid #c88300;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdbe4;padding:10px;text-align:left;vertical-align:top}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">인증목록의 제품 보고 시험값을 명시한 조건에 전용한 시나리오입니다. 지역의 실측 연간COP·절감액·정책 효과가 아닙니다. 조건별 능력·소비전력 보고값은 확보했으며, 원시험성적서·현장 최대부하 충족은 미확정입니다.</p>',
        '<p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
        '<h2>선택 조건의 능력·유효소비전력 보고값</h2><pre>'+escape(dumps(doc.get('condition_performance_snapshot')))+'</pre>',
        '<p>정격/실측 구분 미확정 또는 표시COP와 산술비 대조가 일치하지 않는 경우 원문 값을 보존합니다. 산술비로 표시COP를 덮어쓰지 않았으며, 이 값은 현장 설계부하·설비 대수의 충족 판정이 아닙니다.</p>',
        '<h2>선택한 제품·시험조건</h2><p>열량이 같아도 공급수 온도·압력·시간이 다르면 같은 열서비스가 아닙니다. 규정의 - 표시는 미지정으로 보존하며 조건 사이를 보간하지 않습니다.</p>',
        '<pre>'+escape(dumps(dict(heatpump=doc['heatpump_snapshot'],boiler=doc['boiler_snapshot'],condition=doc['condition_snapshot'],
            heat_value=doc['heat_value_snapshot'],grid=doc['grid_snapshot'])))+'</pre>',
        '<h2>사용자 조건과 가정</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>계산 방법</h2><p>'+escape(doc['method'])+'</p><p>추가전력=본체전력+대안 부대전력−기준 부대전력. 에너지비 차이=기준 LNG비+기준 전력비−대안 전체전력비. 미입력 부대전력을0으로 채우지 않습니다. 음의 차이는 비용 증가 또는 감축 악화로 보존합니다.</p>',
        '<p>조건부 추가전력 NOx=추가전력 kWh÷1000×선택 원단위 kg/MWh. 조건부 순 NOx=가정 기준보일러 NOx−추가전력 NOx. 발전소 연간 원단위의 반올림 정밀도는 측정 신뢰구간이 아닙니다.</p>',
        '<h2>자료 범위와 한계</h2><pre>'+escape(dumps(doc['coverage']))+'</pre><ul>']
    p.extend('<li>'+escape(x)+'</li>' for x in doc['limitations'])
    p.append('</ul><h2>출처와 보존 해시</h2>')
    for s in source:
        url=s.get('url') or s.get('source_page')
        if url and urlsplit(url).scheme in ('https','http'):
            p.append('<p><a href="'+escape(url,quote=True)+'">'+escape(s.get('title',s['id']))+'</a> · '+escape(s.get('locator',''))+'<br>SHA256 '+escape(s['sha256'])+'</p>')
    p.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 입력·근거·결과·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(p)


def csv_report(doc):
    out=io.StringIO(newline=''); writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json']); writer.writerow(['document',0,dumps(doc)])
    for i,row in enumerate(result_rows(doc)):writer.writerow(['metric',i,dumps(row)])
    return '\ufeff'+out.getvalue()
