"""Human-readable heating decisions from one fully replayed source record."""
import csv
from html import escape
import io
import json

from clicomap.planning.documents import dumps
from clicomap.planning.joint_heating import validate,validate_sizing
from clicomap.reporting.joint_stationary import DIRECTIONS

STATUS=dict(pass_='충족',fail='미충족',unknown='필수 입력 확인 필요',
    not_guaranteed='입력 범위 전체의 충족을 보장하지 못함',no_heat_demand='열수요0·설치 추천 없음')
STATUS['pass']=STATUS.pop('pass_')
DIRECTION={**DIRECTIONS,'incomparable_heat_service':'같은 전체 열수요 충족을 먼저 확인'}
CHECKS={'heat_service':'전체 열수요','energy_cost':'에너지비 상한','objective':'비교 기준'}


def _display(value,required):
    """Explain absent evidence in presentation, preserving nulls in replay JSON."""
    return required if value is None else value


def _quantity(point,bounds):
    if bounds is None:return '같은 서비스·필수 경계 확인 필요'
    span=f'{bounds[0]:,.6f} ~ {bounds[1]:,.6f}'
    return '범위 '+span if point is None else f'{point:,.6f} (범위 {span})'


def _assessment(doc):
    heat=doc['native_heating'];result=heat['result']
    metrics=[dict(항목='입력 열수요',값=result['demand_kwh'],단위='kWh',근거='입력 구간의 부하×시간 합계'),
        dict(항목='대안 미공급열',값=_display(result['policy_unserved_kwh'],'해당 시험점의 용량 확인 필요'),단위='kWh',근거='같은 전체 열수요를 충족해야 비교 가능'),
        dict(항목='히트펌프 공급열',값=_display(result['hp_heat_kwh'],'해당 시험점의 용량 확인 필요'),단위='kWh',근거='시험점 용량과 대수·부하의 최솟값'),
        dict(항목='보조열원 공급열',값=_display(result['backup_heat_kwh'],'해당 시험점의 용량 확인 필요'),단위='kWh',근거='남는 부하와 명시한 보조용량의 최솟값'),
        dict(항목='같은 서비스의 LNG 대체',값=_display(doc['flows']['gas_displaced_nm3'],'같은 전체 열수요 충족 확인 필요'),단위='Nm³',근거='기준−LNG 보조, 같은 보일러 효율·연료 가정'),
        dict(항목='선택 경계 전력 증감',값=_display(doc['flows']['selected_boundary_electric_change_kwh'],'시험점의 전력·양쪽 부대전력 확인 필요'),단위='kWh',근거='전환 후−전환 전, 선택한 부대전력 포함 범위')]
    emissions=[dict(물질=r['pollutant'],발전원=r['scenario_label'],순감축_kg=_quantity(r['reduction_kg'],r['reduction_bounds_kg']),
        방향=DIRECTION[r['direction']],현장근거=r['onsite_factor_source'],상류근거=r['grid_factor_source'],
        확인할자료='; '.join(r['missing'])) for r in doc['species_ledger']]
    segments=[dict(구간=r['label'],시간_h=r['hours'],부하_kW=r['load_kw'],시험조건=r['condition_snapshot']['label'],
        히트펌프_공급열_kWh=r['hp_heat_kwh'],보조_공급열_kWh=r['backup_heat_kwh'],미공급열_kWh=r['policy_unserved_kwh'],
        근거구분=r['evidence'],부하근거=r['note']) for r in heat['rows']]
    c=doc['costs']
    costs=[dict(항목='기준 에너지비',값=_display(c['selected_boundary_reference_energy_cost_krw'],'기준 가스·전력의 사용량·단가 확인 필요'),단위='원',근거=c['basis']),
        dict(항목='대안 에너지비',값=_display(c['selected_boundary_policy_energy_cost_krw'],'대안 가스·전력의 사용량·단가 확인 필요'),단위='원',근거=c['basis']),
        dict(항목='같은 열서비스 에너지비 차이',값=_display(c['selected_boundary_energy_saving_krw'],'같은 열서비스·양쪽 에너지비 확인 필요; 아래 단가비도 참고'),단위='원',근거='같은 전체 열수요·선택 경계에서만 계산'),
        dict(항목='정책비 계산 횟수',값=1,단위='회',근거='물질·발전원 시나리오 수만큼 비용을 곱하지 않음')]
    condition=c['energy_price_condition']
    if condition['mode']=='tariff_ratio_threshold':
        costs.append(dict(항목='에너지비가 같아지는 전기/가스 단가비',값=condition['electric_to_gas_price_ratio_limit'],
            단위='Nm³/kWh',근거=condition['condition']))
    elif condition['mode']=='nonnegative_energy_saving':
        costs.append(dict(항목='에너지 사용량의 비용 방향',값='비음수 변동단가에서 증가 없음',단위='선택 경계',근거=condition['condition']))
    inputs=[dict(항목='히트펌프',값=heat['heatpump_snapshot']['model']),
        dict(항목='대수',값=doc['request']['heating']['units']),
        dict(항목='보일러 HHV 효율',값=heat['boiler_snapshot']['hhv_efficiency']),
        dict(항목='HHV 발열량 MJ/Nm³',값=heat['heat_value_snapshot']['gross']),
        dict(항목='전력 경계',값='열원 본체만 (부대전력 제외)' if doc['request']['electric_boundary']=='thermal_units_only' else '입력한 부대전력 포함'),
        dict(항목='경계 근거',값=doc['request']['boundary_note'])]
    return dict(metrics=metrics,emissions=emissions,segments=segments,costs=costs,inputs=inputs)


def exports(doc):
    sizing=doc.get('kind')=='joint_heating_sizing'
    (validate_sizing if sizing else validate)(doc)
    selected=doc['selected_assessment'] if sizing else doc
    tables=_assessment(selected) if selected is not None else dict(metrics=[],emissions=[],segments=[],costs=[],inputs=[])
    candidates=[]
    if sizing:
        for row in doc['candidates']:
            checks=' · '.join(CHECKS.get(k,k)+': '+STATUS[v] for k,v in sorted(row['checks'].items()))
            candidates.append(dict(대수=row['units'],판정=STATUS[row['status']],미공급열_kWh=row['unserved_heat_kwh'],
                대안가스_Nm3=row['policy_gas_nm3'],대안전력_kWh=row['policy_electric_kwh'],
                대안_에너지비_원=_display(row['policy_energy_cost_krw'],'사용량・단가 확인 필요'),
                NOx_최소순감축_kg=_display(row['worst_reduction_lower_kg']['NOx'],'같은 서비스·계수·전력 경계 확인 필요'),
                SOx_최소순감축_kg=_display(row['worst_reduction_lower_kg']['SOx'],'같은 서비스·계수·전력 경계 확인 필요'),조건별판정=checks))
        if doc['selected_units'] is not None:
            criterion='같은 열수요의 최소 대수' if doc['search']['objective']=='minimum_units' else '선택 경계의 최소 에너지비'
            summary=f"입력한 후보 범위에서 {criterion}: {doc['selected_units']}대. 동률 최적 대수: "+', '.join(map(str,doc['optimal_unit_counts']))+'대.'
        elif not doc['ranking_complete']:
            summary='미확인 후보 또는 열수요0이 있어 전체 최적 대수를 확정하지 않았습니다. 확인 가능한 후보 중 결과와 필요한 입력을 함께 확인하세요.'
        else:summary='입력한 후보·같은 열수요·제약을 모두 충족하는 대수가 확인되지 않았습니다. 가정 범위에서 보장하지 못하는 경우와 물리적 열부족을 구분하세요.'
        conditions=[*doc['conditions'],*(selected['conditions'] if selected else [])]
    else:
        summary='같은 전체 열수요를 충족하는 조건부 공동 평가입니다.' if doc['flows']['same_full_service'] is True else '같은 전체 열수요를 충족하는지 먼저 확인해야 합니다. 미공급열은 감축·비용 편익이 아닙니다.'
        conditions=doc['conditions']
    esc=lambda value:escape('필수 입력·경계 확인 필요' if value is None else str(value),quote=True)
    def table(rows):
        if not rows:return '<p>해당 결과를 확정할 수 없습니다.</p>'
        keys=sorted(rows[0])
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r.get(k))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    payload=dumps(doc)
    transitions=[dict(기준대수=t['from_units'],대안대수=t['to_units'],가스감소_Nm3=t['gas_saved_nm3'],
        전력증가_kWh=t['electricity_added_kwh'],에너지비동률_전기가스단가비=t['energy_price_condition']['electric_to_gas_price_ratio_limit'],
        조건=t['energy_price_condition'].get('condition','전력·가스의 관계를 추가 확인하세요.')) for t in doc.get('engineering_transitions',[])]
    sections=[('대수 후보 비교',candidates),('대수·에너지의 절충관계',transitions),('열수지와 활동량',tables['metrics']),('물질별 공동 평가',tables['emissions']),
              ('구간별 운전·열수요',tables['segments']),('선택 경계 에너지비',tables['costs']),('사용한 조건',tables['inputs'])]
    html=('<!doctype html><html lang="ko"><meta charset="utf-8"><title>난방 용량·공동 배출 평가</title>'
        '<style>body{font:15px/1.7 system-ui;color:#173338;max-width:1400px;margin:32px auto;padding:0 22px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #dbe5e5;padding:8px;text-align:left}th{background:#edf5f4}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'
        '<h1>난방 용량·공동 배출 평가</h1><p>'+esc(summary)+'</p>'+
        ''.join('<h2>'+esc(title)+'</h2>'+table(rows) for title,rows in sections if rows)+
        '<h2>자료·가정과 해석 범위</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in conditions)+'</ul>'+
        '<p>실제 설치·전체 운영비·농도·건강·정책 인과효과를 확정한 결과가 아닙니다. 전체 전력·사업비는 제외 항목을 추가 확인하세요.</p>'+
        '<details><summary>모든 입력·원래 계산·재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>')
    buffer=io.StringIO(newline='');writer=csv.writer(buffer)
    writer.writerow(['구분','행','항목','값'])
    for title,rows in sections:
        for i,row in enumerate(rows,1):
            for key,value in row.items():
                writer.writerow([json.dumps({'text':title},ensure_ascii=False),i,
                    json.dumps({'text':key},ensure_ascii=False),json.dumps({'text':value},ensure_ascii=False) if isinstance(value,str) else value])
    return dict(html=html,csv=buffer.getvalue().encode('utf-8-sig'),json=payload,summary=summary,candidates=candidates,transitions=transitions,**tables)
