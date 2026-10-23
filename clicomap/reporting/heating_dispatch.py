"""Portable snapshots distinguish unmet heat, partial supply costs and equal-service comparisons."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps, fingerprint


def display(value):
    if value is None:
        return '미산출'
    if type(value) is bool:
        return '예 (입력 가정 내)' if value else '아니오'
    return f'{value:,.6g}' if type(value) in (int,float) else str(value)


def summary(doc):
    x = doc['result']
    supply = ('조건별 능력 역할이 미확정인 구간이 있어 대안 전체 공급·전력은 미산출입니다. '
        f"확인된 시간 {display(x['known_policy_hours'])}/{display(x['hours'])}h의 HP 공급 소계는 {display(x['known_hp_heat_subtotal_kwh'])}kWh입니다.") if not x['complete'] else (
        f"히트펌프 공급 {display(x['hp_heat_kwh'])}kWh, 보조 공급 {display(x['backup_heat_kwh'])}kWh, "
        f"대안 미공급 {display(x['policy_unserved_kwh'])}kWh입니다.")
    if x['same_full_demand_met_assuming_inputs'] is False:
        cost = '기준 또는 대안이 수요를 모두 충족하지 않아 동일서비스 비용 차이는 미산출입니다.'
    elif x['same_service_energy_cost_saving_krw'] is None:
        cost = '부대전력·가격 또는 공급 완전성 근거가 부족해 동일서비스 비용 차이는 미산출입니다.'
    else:
        cost = f"양쪽이 수요를 충족하는 입력 가정에서 에너지비 차이(기준−대안)는 {display(x['same_service_energy_cost_saving_krw'])}원입니다."
    return (f"{display(x['hours'])}시간의 입력 열수요는 {display(x['demand_kwh'])}kWh입니다. {supply} "
        f"기준 미공급은 {display(x['base_unserved_kwh'])}kWh입니다. {cost} 실제 설비 적정성·설치비·운영 지급액·미세먼지·건강편익은 미확정입니다.")


def result_rows(doc):
    metrics = [
        ('demand_kwh','입력 유효열수요','kWh','구간별 일정 부하·시간의 명시한 입력'),
        ('base_served_kwh','기준 공급열','kWh','명시한 기준 용량 제한 가정'),
        ('base_unserved_kwh','기준 미공급열','kWh','공급 부족; 편익으로 사용하지 않음'),
        ('hp_heat_kwh','히트펌프 공급열','kWh','보고 능력의 시험점 전용·등가운전'),
        ('backup_heat_kwh','보조열원 공급열','kWh','명시한 종류·유효출력 용량 가정'),
        ('policy_unserved_kwh','대안 미공급열','kWh','공급 부족; 절감열이 아님'),
        ('hp_main_kwh','히트펌프 본체전력','kWh','보고 능력/전력쌍·동등 듀티'),
        ('backup_electric_kwh','보조열원 본체전력','kWh','명시한 전기저항 효율 가정'),
        ('base_gas_nm3','기준 LNG','Nm³','산출 공급열·HHV효율 전용 가정'),
        ('backup_gas_nm3','보조 LNG','Nm³','보조 공급열·선택 보일러 HHV효율 전용'),
        ('policy_total_kwh','대안 전체전력','kWh','부대·대기전력 입력 시 산출'),
        ('same_full_demand_met_assuming_inputs','양쪽 전체 수요충족','여부','입력 가정 내 판정; 현장 검증 아님'),
        ('base_supply_energy_cost_krw','기준 공급에 든 에너지비','원','입력 단가·부대전력; 부족 시 부분서비스 비용'),
        ('policy_supply_energy_cost_krw','대안 공급에 든 에너지비','원','입력 단가·부대전력; 부족 시 부분서비스 비용'),
        ('same_service_energy_cost_saving_krw','동일서비스 에너지비 차이 (기준−대안)','원','양쪽 전체 수요충족·모든 에너지/가격 입력 필요'),
        ('actual_installation_paid_krw','실제 설치 지급액','원','미확보'),
        ('actual_incremental_om_paid_krw','실제 증분운영 지급액','원','미확보'),
        ('pm25_reduction_kg','순 PM2.5 감축','kg','미확보'),
        ('health_benefit_krw','건강편익','원','미확보'),
        ('full_net_benefit_krw','전체 순편익','원','미확보'),
    ]
    return [dict(항목=label,값=display(doc['result'][key]),단위=unit,구분=status) for key,label,unit,status in metrics]


def segment_rows(doc):
    rows = []
    for row in doc['rows']:
        p = row['performance_snapshot']
        rows.append(dict(구간=row['label'],시간_h=row['hours'],부하_kW=row['load_kw'],
            시험조건=row['condition_snapshot']['label'],
            보고능력_kW=None if p is None else p['reported_capacity_w']/1000,
            보고전력_kW=None if p is None else p['reported_effective_power_w']/1000,
            표시_COP=None if p is None else p['reported_cop'],
            능력전력_산술비=None if p is None else p['derived_capacity_power_ratio'],
            HP공급_kWh=row['hp_heat_kwh'],보조공급_kWh=row['backup_heat_kwh'],
            미공급_kWh=row['policy_unserved_kwh'],기준미공급_kWh=row['base_unserved_kwh'],
            기기당_등가운전_h=row['runtime_h_per_unit'],본체전력_kWh=row['hp_main_kwh'],
            근거구분=row['evidence'],근거=row['note'],확인사항=' · '.join(row['issues'])))
    return rows


def _table(rows):
    if not rows:
        return ''
    columns = list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in columns)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(row[k]))+'</td>' for k in columns)+'</tr>' for row in rows)+'</table></div>'


def html_report(doc):
    parts = ['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;color:#16384a;max-width:1200px;margin:32px auto;padding:0 24px}.note{background:#fff1d9;border-left:4px solid #c88300;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdbe4;padding:10px;text-align:left;vertical-align:top}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">국내 인증목록의 보고 능력·전력쌍과 사용자가 명시한 부하·용량·등가운전 가정의 시나리오입니다. 실제 현장 설계 적정성·계절 성능 검증이 아닙니다. 미공급열을 절감량으로 계산하지 않습니다.</p>',
        '<p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
        '<h2>구간별 공급·부족·에너지</h2>',_table(segment_rows(doc)),
        '<p>능력/전력비는 원문 표시COP와 별도 보존합니다. 이 모드의 에너지는 능력·전력쌍과 등가운전시간으로 계산하며, 원문 COP를 수정하지 않습니다. 미확정 구간을0으로 합산하지 않습니다.</p>',
        '<h2>모델과 적용범위</h2><p>'+escape(doc['method'])+'</p><ul>']
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['limitations'])
    parts.extend(['</ul><h2>새 공개연구의 적용 제외 검토</h2><pre>'+escape(dumps(doc['source_review_snapshot']))+'</pre>',
        '<h2>명시한 사용자 입력</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>선택 제품·시험조건 근거</h2><pre>'+escape(dumps(dict(heatpump=doc['heatpump_snapshot'],
            boiler=doc['boiler_snapshot'],heat_value=doc['heat_value_snapshot'])))+'</pre>',
        '<h2>출처와 보존 해시</h2>'])
    for source in doc['source_snapshot']['sources']:
        url = source.get('url') or source.get('source_page')
        if url and urlsplit(url).scheme in ('https','http'):
            parts.append('<p><a href="'+escape(url,quote=True)+'">'+escape(source.get('title',source['id']))+'</a> · '+escape(source.get('locator',''))+'<br>SHA256 '+escape(source['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 입력·근거·결과·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    out = io.StringIO(newline='')
    writer = csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json'])
    writer.writerow(['document',0,dumps(doc)])
    for section,rows in [('metric',result_rows(doc)),('segment',segment_rows(doc))]:
        for i,row in enumerate(rows):
            writer.writerow([section,i,dumps(row)])
    return '\ufeff'+out.getvalue()
