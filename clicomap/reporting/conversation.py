"""Portable conversation result exports; numerical model replay precedes rendering."""
import csv
from html import escape
import io
import json


def exports(result):
    kind = result.get('kind') if isinstance(result, dict) else None
    # These exporters replay and verify their own document before formatting.
    if kind == 'forecast_review':
        from .forecast_review import exports as review_exports
        return review_exports(result)
    if kind == 'pathway':
        from .policy_pathways import exports as pathway_exports
        return pathway_exports(result)
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result)
    if result['kind']=='capacity':
        from .support_capacity import exports_result
        return exports_result(result)
    if result['kind']=='calendar':
        from .calendar_policy import exports_result
        return exports_result(result)
    if result['kind']=='requirements':
        from .support_requirements import exports_result
        return exports_result(result)
    if result['kind']=='portfolio':
        from .policy_portfolio import exports_result
        return exports_result(result)
    if result['kind']=='regional_iam':
        from .regional_iam_conversation import exports as iam_exports
        return iam_exports(result)
    esc=lambda v:escape('미산출' if v is None else str(v),quote=True)
    def table(rows,keys):
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r.get(k))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    payload=json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+esc(result['title'])+'</title><style>body{max-width:1100px;margin:40px auto;padding:0 24px;font:15px/1.8 system-ui;color:#173338}h1,h2{color:#164e50}table{border-collapse:collapse;width:100%;margin:18px 0}td,th{padding:10px;border:1px solid #dbe5e5;text-align:left}th{background:#eff7f5}pre{white-space:pre-wrap;overflow-wrap:anywhere}li{margin:8px 0}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p><h2>결과</h2>'+table(result['metrics'],['label','value','unit','basis'])+'<h2>사용한 조건과 근거</h2>'+table(result['inputs'],['label','value','unit','basis','source'])+'<h2>해석 범위</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><details><summary>재현 가능한 계산 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    safe=lambda values:[json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v for v in values]
    if result.get('stages'):
        extra=''.join('<h2>'+esc(title)+'</h2>'+table(result['tables'][title],sorted(result['tables'][title][0])) for title in sorted(result['tables']) if result['tables'][title])
        extra+='<h2>물질별 공동 배출 원장과 근거</h2>'+table(result['rows'],sorted(result['rows'][0]))
        extra+='<h2>통합평가 연결 상태</h2>'+table(result['stages'],['stage','status','reason'])
        html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
        from .integrated_policy import export_rows
        writer.writerow(['계산 구분','후보','물질','지표','값','단위','구분','근거'])
        writer.writerows(safe(row) for row in export_rows(result['document']))
    else:
        writer.writerow(['항목','값','단위','구분'])
        for row in result['metrics']:
            writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']]))
        if kind in ('industrial_waste_heat','waste_heat','waste_diversion','maintenance_review','furnace_trial','industrial_capture','vapor_recovery','calendar_count','forecast_reply_audit','policy_evidence_scope','facility_evidence','policy_lineage','policy_scope_review','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','coal_emissions','rice_ammonia','backup_power','market_electrification','laundry_voc','cooking_ventilation','alley_policy','manure_storage','compost_control'):
            from .calculation_record import build as columns

            extra = ''
            for title, rows in result['tables'].items():
                if not rows:
                    continue
                extra += '<h2>'+esc(title)+'</h2>'+table(rows,list(rows[0]))
                writer.writerow([])
                writer.writerow(safe([title]))
                writer.writerow(safe(list(rows[0])))
                writer.writerows(safe(row.values()) for row in rows)
            _, equations, _ = columns(result)
            proof = [{'항목':step.label,'적용 식':step.expression,'검산':step.analysis_value} for step in equations]
            if proof:
                extra += '<h2>계산 기록</h2>'+table(proof,list(proof[0]))
            sources = result['document']['source_snapshot']['sources']
            extra += ''.join('<p><a href="'+esc(source['url'])+'">'+esc(source['title'])+'</a></p>' for source in sources)
            html = html.replace('<h2>해석 범위</h2>',extra+'<h2>해석 범위</h2>',1)
            if kind in ('industrial_waste_heat','waste_heat','waste_diversion','maintenance_review','furnace_trial','industrial_capture','vapor_recovery','policy_lineage','policy_scope_review','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','coal_emissions','rice_ammonia','backup_power','market_electrification','laundry_voc','cooking_ventilation','alley_policy','manure_storage','compost_control'):
                writer.writerow([])
                writer.writerow(safe(['적용 입력','값','단위','구분']))
                writer.writerows(safe([row['label'],row['value'],row['unit'],row['basis']]) for row in result['inputs'])
                writer.writerows(safe(['판단 경계',note]) for note in result['limitations'])
                writer.writerows(safe(['참고 출처',source['title'],source['url']]) for source in sources)
        if kind=='city_boiler_capacity':
            from .city_boiler_capacity import columns

            _, equations, _ = columns(result)
            proof = [{'단계':step.label,'숫자를 대입한 식':step.expression,'검산':step.analysis_value} for step in equations]
            extra = '<h2>숫자를 대입한 식</h2>'+table(proof,list(proof[0]))
            if notice := result['document']['notice']:
                extra += '<p><a href="'+esc(notice['url'])+'">'+esc(notice['title'])+'</a></p>'
            html = html.replace('<h2>해석 범위</h2>',extra+'<h2>해석 범위</h2>',1)
            for row in result['inputs']:
                writer.writerow(safe([row['label'],row['value'],row['unit'],' · '.join(part for part in (row['basis'],row['source']) if part)]))
            for step in equations:
                writer.writerow(safe([step.label,step.expression,'',step.analysis_value]))
        worked_estimate = result['kind'] in ('carbon_replacement','printing_voc','school_exposure','community_air','seasonal_heating','building_hvac','classroom_ventilation','gas_connection','wood_heating','boiler_rollout','kerosene_heatpump','home_retrofit','tourist_shuttle','bus_priority','commute_cycling','parking_demand','transit_evidence','transit_shift','transit_emission','annual_activity','shore_cost_boundary','shore_utilization','road_distance_range','voc_sensitivity','stack_coverage','facility_ranking','traffic_compliance','capss_basis','regional_traffic','industrial_city','local_observations','policy_window','emergency_response','lez_window','freight_electrification','school_bus_transition','bus_lifecycle','delivery_moto','sweeper_transition','forklift_priority','excavator_upgrade','quarry_transport','pump_replacement','coal_transfer')
        if worked_estimate or result['kind'] in ('industry_reference', 'industry_provenance', 'incinerator_reference', 'stack_mass', 'road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'sasang_road_review', 'jeju_dust_review', 'gangneung_fire_review', 'exhaust_balance', 'joint_day_budget', 'maintenance_support', 'transport_cost', 'vehicle_funding', 'coating_oxidizer', 'solvent_balance', 'cooking_program', 'asset_lifecycle', 'cross_endpoint', 'joint_targets', 'shared_stack', 'shared_power', 'firm_allocation', 'annual_budget', 'boundary_traffic', 'shared_asset', 'neighbor_pm', 'forecast_availability', 'shore_load', 'participation_cases', 'transit_demand'):
            extra=''
            table_basis = {'incinerator_reference': '공표 관측·지급 기록', 'industry_reference': '공개자료와 가동조건',
                           'industry_provenance': '사용자 시간과 공개 참고값의 구분',
                           'stack_mass': '질문 입력으로 계산', 'road_treatment': '사용자 입력·가정으로 계산',
                           'road_observation': '공표 관측·등록 기록', 'road_cleaning_study': '공표된 전후 실측과 재계산',
                           'road_hourly_case': '공개 시간별 관측과 전후 비교 계산',
                           'sasang_road_review': '공개 작업 표본과 도시대기 실측',
                           'jeju_dust_review': '공개 황사 목측 날짜와 실제 PM 관측',
                           'gangneung_fire_review': '공개 사건·위성·대기 관측과 시간 선택',
                           'exhaust_balance': '사용자 조건과 별도 공표자료',
                           'joint_day_budget': '사용자 비용 가정으로 계산',
                           'emergency_response': '사용자 비용 가정과 보관 예측 모의 · 공고와 관측은 별도 표시',
                           'lez_window': '같은 지점의 공개 관측과 정책 가정 · 차종 대용값 별도',
                           'freight_electrification': '같은 운행 거리의 직접·발전 배출과 충전 대기 · 공개 표본과 대용계수 구분',
                           'school_bus_transition': '같은 통학거리의 직접 NOx · 구매 총액·공공 보조금과 공고 범위 구분',
                           'bus_lifecycle': '차량군별 직접 PM10 · 정비비·설치비·공공 보조금 회수 구분',
                           'delivery_moto': '배달 이륜차의 구매·구독 분담 · 등록과 실제 사용·직접 배출 구분',
                           'sweeper_transition': '청소차 구간별 배기관 배출 · 전력과 충전 사이 작업 가능성',
                           'forklift_priority': '지게차 실내·야외 우선 비교 · 연료 범위와 실내외 배출 경계',
                           'excavator_upgrade': '굴착기 엔진·연료 변경 · 배기관 감축과 회수기간',
                           'quarry_transport': '채석장 사유지 · 전기차 배기관과 포장 재비산',
                           'pump_replacement': '펌프 교체 · 연료와 정전 조건',
                           'coal_transfer': '저탄장 이송 · 물량과 중단 조건',
                           'maintenance_support': '사용자 비용 조건으로 계산',
                           'transport_cost': '사용자 운행·계약 조건으로 계산',
                           'vehicle_funding': '사용자 입력의 대당 공공지원금과 충전기 시비로 계산',
                           'coating_oxidizer': '사용자 입력·공정 가정으로 계산',
                           'solvent_balance': '사용자 장부·대안 조건의 물질수지',
                           'cooking_program': '공개 공고·연구와 사용자 조건의 결과',
                           'asset_lifecycle': '사용자가 입력한 불변가격·현금흐름의 결과',
                           'cross_endpoint': '사용자 입력에 따른 지표별 비교',
                           'joint_targets': '입력 후보·계수와 실행 제약의 정수 최적화',
                           'shared_stack': '사용자 입력에 따른 공통 배출의 순차 질량수지',
                           'shared_power': '사용자 입력에 따른 공통 수전 부하·예산 제약',
                           'firm_allocation': '사용자 입력에 따른 업체 상한과 보호 배분',
                           'annual_budget': '초기비·운영비와 월별 첫해 감축의 입력 시나리오',
                           'boundary_traffic': '지역 경계의 사용자 입력 시나리오와 별도 검지기 관측',
                           'shared_asset': '장비 운영 조건과 차고지 비교의 입력 시나리오',
                           'shore_load': '접속시간과 전기부하의 사용자 입력 시나리오',
                           'shore_cost_boundary': '광양항 AMP 운영·관리 용역 공고' if 'tender' in result['document'] else '같은 선박·기간의 조건부 운전비 비교',
                           'shore_utilization': '같은 주체·가격 연도의 조건부 이용률 비교',
                           'road_distance_range': '실제 청소 거리와 공차의 입력 시나리오 · 선택한 공개 대용값 별도 표기',
                           'voc_sensitivity': '동일한 도장 공정에서 단일 변수 변경 · 공개 참고값 별도 표기',
                           'stack_coverage': '유효 관측과 미관측 배출률 가정에 따른 조건부 연간 차이',
                           'facility_ranking': '사업장별 연간 배출 근거·경계와 순위 판정',
                           'traffic_compliance': '동일 규제의 준수율별 조건부 감축과 CAPSS 공개 근거',
                           'capss_basis': 'CAPSS 배출 소계와 배출·공표·시행 시점 검토',
                           'regional_traffic': '같은 CAPSS 기준과 기간의 단독·공동 차량 규제 비교',
                           'industrial_city': '구·부문별 공표 소계와 사용자 추가 감축 조건',
                           'participation_cases': '참여 사업장 수의 사용자 입력 시나리오',
                           'transit_demand': '사용자가 제시한 차량통행 건수 비교',
                           'transit_shift': '사용자 입력·이동수단 전환 가정',
                           'transit_emission': '사용자 차량 주행거리와 배기관 계수',
                           'transit_evidence': '성남시 공개 정류장 이벤트의 시간대별 합계',
                           'parking_demand': '공개 주차장 시설 현황·월별 관측과 사용자 입력 계산',
                           'commute_cycling': '대전 공개 운영·강수 자료와 통근 사업의 사용자 입력',
                           'wood_heating': '장작·펠릿·전력 난방 조건과 직접배출·실내 계산 및 도시대기 관측',
                           'gas_connection': '공용 배관비·단열·공실 수요와 조례 상한·확정 지원의 구분',
                           'classroom_ventilation': '교실의 급기 여과와 외기량, 시간별 PM2.5·CO₂, 센서 간격과 전력 배출',
                           'building_hvac': '동일 냉난방열, 시간대별 전력량 요금, 공표 운영시간과 준공 후 검증',
                           'seasonal_heating': '계절별 난방 일정·공급열·연료 및 NOx·고지서 분리',
                           'carbon_replacement': '도장시설 활성탄 교체·VOC 감축 비교',
                           'printing_voc': '인쇄 잉크·세정제 VOC 비교',
                           'school_exposure': '학교 앞 차량 저감·환기와 학생 흡입량',
                           'community_air': '정화장치 CADR·창호·실내외 발생·필터 교체 비용',
                           'boiler_rollout': '노후 보일러 재원과 신청·설치·지급 확인',
                           'kerosene_heatpump': '등유·히트펌프의 같은 난방열, 소비단 전력과 비용',
                           'home_retrofit': '주택 난방부하·보일러 효율·기온 및 공공지원 범위',
                           'tourist_shuttle': '해운대 공개 방문객 관측과 셔틀 운행·설문 적용값',
                           'bus_priority': '창원 공개 조사 경계 및 버스 우선신호 시나리오의 차종별 적용값',
                           'annual_activity': '사용자 처리량·실제 가동일',
                           'neighbor_pm': '실제 PM2.5 관측과 바람 재분석에 따른 공통일 비교',
                           'local_observations': '시군구의 보관 실측 일평균과 유효일 집계',
                           'policy_window': '입력 기준일 전후의 시군구 관측·ERA5 재분석·공개 시설 기록',
                           'forecast_availability': '보관 전망의 달력 날짜와 사용자 제시 발표·입수 시각'}[result['kind']]
            for title,data in result['tables'].items():
                if data:extra+='<h2>'+esc(title)+'</h2>'+table(data,list(data[0]))
                for row in data:writer.writerow(safe([title,json.dumps(row,ensure_ascii=False),'',table_basis]))
            if result['kind']=='policy_window':
                from .policy_window import columns

                _,equations,values = columns(result)
                proof = [{'지표':value.label,'숫자를 대입한 식':equation.expression,'결과':value.expression}
                         for equation,value in zip(equations,values)]
                extra += '<h2>전후 평균의 대입식</h2>'+table(proof,list(proof[0]))
            for row in result['inputs']:writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']+' · '+row['source']]))
            html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
            doc = result['document']
            fields = result.get('adapter_request',{}).get('fields',{})
            if fields.get('finance'):
                from .calculation_record import build as calculation_columns

                _, equations, values = calculation_columns(result)
                proof = [{'단계': step.label, '숫자를 대입한 식': step.expression, '분석 결과': value.expression}
                         for step, value in zip(equations, values)]
                html = html.replace('<h2>해석 범위</h2>', '<h2>비용 대입식</h2>'+table(proof,list(proof[0]))+'<h2>해석 범위</h2>', 1)
            if (worked_estimate or 'cheongju_extract_sha256' in doc or fields.get('payment_months') or fields.get('finance') or fields.get('focus') == 'capital_settlements'
                    or result['kind'] in ('road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'sasang_road_review', 'jeju_dust_review', 'gangneung_fire_review', 'exhaust_balance', 'joint_day_budget', 'maintenance_support', 'transport_cost', 'vehicle_funding', 'coating_oxidizer', 'solvent_balance', 'cooking_program', 'asset_lifecycle', 'cross_endpoint', 'shared_stack', 'shared_power', 'firm_allocation', 'annual_budget', 'boundary_traffic', 'shared_asset', 'forecast_availability', 'industry_provenance', 'shore_load', 'participation_cases', 'transit_demand')):
                method = '<p>'+esc(doc['method'])+'</p>'
                links = ''.join('<li><a href="'+esc(source['url'])+'">'+esc(source['title'])+'</a></li>'
                                for source in doc['source_snapshot']['sources'] if source['url'].startswith('https://'))
                html = html.replace('<h2>해석 범위</h2>', method+'<ul>'+links+'</ul><h2>해석 범위</h2>', 1)
        if result['kind']=='voc' or result['kind']=='shore' and result.get('adapter_request',{}).get('fields',{}).get('shore_mode')=='load_scenario_v1':
            extra=''
            if result['kind']=='voc' and (reference:=result['document']['reference_snapshot'].get('airborne_reference')):
                extra += ('<p><a href="'+esc(reference['url'])+'">'+esc(reference['title'])+'</a> · '+
                          esc(reference['locator'])+' · '+esc(reference['basis'])+'</p>')
            for title,data in result.get('tables',{}).items():
                if data:extra+='<h2>'+esc(title)+'</h2>'+table(data,list(data[0]))
                for row in data:writer.writerow(safe([title,json.dumps(row,ensure_ascii=False,sort_keys=True),'','동일 전력 공급의 부하별 모델 원장']))
            if result['rows']:extra+='<h2>산출 범위와 미확보 항목</h2>'+table(result['rows'],list(result['rows'][0]))
            for row in result['rows']:writer.writerow(safe([row['항목'],row['값'],row.get('단위',''),row['구분']]))
            for row in result['inputs']:writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']+'; '+row['source']]))
            html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
    return dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=payload)
