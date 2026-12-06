"""Typed, source-labelled inputs for correcting an interrupted question."""

from dataclasses import dataclass, replace
from decimal import Decimal

from .provider import _matches_schema


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    template: str
    kind: str = 'number'
    options: tuple = ()
    step: float | int = 1
    aliases: tuple[str, ...] = ()
    clear_replay: str | None = None
    clear_related: tuple[str, ...] = ()
    unit_variants: tuple[str, ...] = ()

    def schema(self):
        if self.options:
            return {'type': 'string', 'enum': [value for value,_ in self.options]}
        return {'type': self.kind}

    def with_unit(self, unit):
        if unit not in self.unit_variants:
            return self
        label, old_unit = self.label.rsplit('(',1)
        return replace(self,label=f'{label}({unit})',template=self.template.removesuffix(old_unit[:-1])+unit)


def _profile(route, values):
    if route == 'asset_lifecycle' and values.get('fixed_cashflow'):
        from clicomap.planning.asset_lifecycle import INPUTS, receipt_label

        templates = {'initial': '초기 설치비 {0}원', 'annual_om': '연간 운영비 {0}원', 'annual_savings': '연간 지출 절감액 {0}원',
                     'horizon': '평가 기간 {0}년', 'discount': '실질 할인율 {0}%', 'price_year': '불변가격 기준연도 {0}년'}
        labels = {key: INPUTS[key][0] for key in templates}
        if values.get('annual_cash_basis')=='revenue':
            labels['annual_savings'] = '연간 '+receipt_label(values)
            templates['annual_savings'] = labels['annual_savings']+' {0}원'
        rows = [Field(key, f'{labels[key]} ({INPUTS[key][1]})', template,
                      kind='number' if key=='discount' else 'integer', step=.1 if key=='discount' else 1)
                for key, template in templates.items()]
        if values.get('perspective') == 'city':
            has_savings = 'annual_savings' in values
            city_quote = '설치비·운영비·절감액 모두 시비 기준' if has_savings else '설치비·운영비 모두 시비 기준'
            rows.append(Field('city_flows', '지출과 절감의 시비 범위 확인', '{0}',
                              options=((('confirmed' if has_savings else 'costs'), city_quote),)))
        return tuple(rows)
    if route == 'vehicle_funding':
        from clicomap.planning.vehicle_funding import SPECS

        templates = {'years': '평가 기간 {0}년 기준', 'charger_cost': '충전기 공사비 {0}원',
                     'charger_city_share': '충전기 공사비 중 시비 부담액 {0}원'}
        rows = [Field('place', '대상 지역', '지역은 {0}', kind='string')]
        rows.extend(Field(key, f'{label} ({unit})', templates.get(key, label+' {0} '+unit.split('/')[0]), kind='integer')
                    for key, (label, unit, _) in SPECS.items() if key != 'charger_city_share' or values.get('charger_scope') != 'excluded')
        rows.append(Field('charger_scope', '공사비 부담 범위', '{0}', options=(
            ('city','충전기 공사비 전액 시비'), ('excluded','충전기 공사비는 이번 비교에서 제외'))))
        return tuple(rows)
    if route == 'compost_control':
        from clicomap.planning.compost_control import INPUTS
        from .compost_control_intake import REPLAY
        from .compost_control_question import relevant

        aliases = {'mass':('월 처리량','완성 퇴비 생산량'), 'other':('기타 운영비',),
                   'rate':('기준 처리 단가',),'new_rate':('대안 폐수 처리단가','변경 처리 단가')}
        numeric = tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',clear_replay=REPLAY,
                              kind='integer' if key=='life' else 'number',step=1 if key=='life' or unit.startswith('원') else .01,
                              aliases=aliases.get(key,()))
                        for key in relevant(values) for label,unit in (INPUTS[key],))
        if values.get('mode') not in ('performance','wastewater'):
            return numeric
        scope = (
            Field('material','퇴비량의 공정 경계','{0}입니다.',options=(('finished','완성 퇴비 생산량'),('raw','원료 반입량'))),
            Field('basis','퇴비 중량 기준','{0} 기준입니다.',options=(('wet','습중량'),('dry','건조중량'))),
        )
        return (*scope,*numeric)
    if route == 'manure_storage':
        from clicomap.planning.manure_storage import COUNTS, INPUTS
        from .manure_storage_intake import REPLAY
        from .manure_storage_question import relevant

        aliases = {'days_a':('기준 반출 주기','기준 반출'), 'days_b':('대안 반출 주기','대안 간격','대안 반출'),
                   'capacity':('저장용량',), 'inflow':('하루 유입량',)}
        return tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',clear_replay=REPLAY,
                           kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS else .001,
                           aliases=aliases.get(key,()))
                     for key in relevant(values) for label,unit in (INPUTS[key],))
    if route=='alley_policy':
        from clicomap.planning.alley_policy import INPUTS
        from .alley_policy_intake import REPLAY
        from .alley_policy_question import relevant

        aliases={'budget':('예산','첫해 사업비'), 'site_cap':('골목 상한','지원 골목 수'),
                 'print_cost':('인쇄 비용',), 'cook_cost':('조리 비용',), 'wind_cut':('저풍속 기준',)}
        return tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',clear_replay=REPLAY,
                           kind='integer' if unit in ('원','골목') else 'number',step=1 if unit in ('원','골목') else .1,
                           aliases=aliases.get(key,()))
                     for key in relevant(values) for label,unit in (INPUTS[key],))
    if route=='cooking_ventilation':
        from clicomap.planning.cooking_ventilation import INPUTS, INTEGER_UNITS
        from .cooking_ventilation_intake import REPLAY
        from .cooking_ventilation_question import relevant

        aliases={'months_a':('기준 점검 간격','기준 세척 주기'), 'months_b':('대안 점검 간격','대안 세척 주기'),
                 'fresh_pct':('초기 효율',), 'tested_pct':('경과 효율',)}
        return tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',clear_replay=REPLAY,
                           kind='integer' if unit in INTEGER_UNITS else 'number',step=1 if unit in INTEGER_UNITS else .1,
                           aliases=aliases.get(key,()))
                     for key in relevant(values) for label,unit in (INPUTS[key],))
    if route=='laundry_voc':
        from clicomap.planning.laundry_voc import COUNTS, SPECS
        from .laundry_voc_intake import REPLAY

        aliases = {'working_share': ('회수기 가동 비중', '회수기 가동 몫'),
                   'policy_l': ('대안 용제량', '대안 용제 사용량'), 'base_l': ('기존 용제량', '기존 용제 사용량'),
                   'waste': ('연간 폐용제량',), 'incremental_recovery': ('추가 회수율',)}
        groups = {
            'public': (),
            'evidence': ('base_purchase_l','policy_purchase_l','base_content','policy_content'),
            'cost': ('washer_count','washer_grant','dryer_count','dryer_grant','waste','disposal_rate'),
            'operation': ('base_l','policy_l','base_content','policy_content','base_air','policy_air','working_share','incremental_recovery'),
            'material': ('base_l','policy_l','base_content','policy_content','base_air','policy_air'),
        }
        return tuple(Field(key, f'{label}({unit})', f'{label} {{0:g}}{unit}', clear_replay=REPLAY,
                           kind='integer' if key in COUNTS else 'number', step=1 if key in COUNTS else .1,
                           aliases=aliases.get(key,()))
                     for key in groups.get(values.get('mode'), groups['material']) for label, unit in (SPECS[key],))
    if route=='market_electrification':
        from clicomap.planning.market_electrification import SPECS
        from .market_electrification_intake import REPLAY, numeric_template

        aliases = {'days':('개장일','영업일','운영일'), 'earlier_days':('기준 개장일',),
                   'rental':('임차료','배터리 임차료'), 'load':('전력량','하루 전력량'),
                   'wire_quote':('인입 견적','공사비'), 'efficiency':('충전 효율','배터리 효율')}
        integers = ('곳','일','개월','원/곳','원/곳·일','원/월')
        return tuple(Field(key,f'{title}({unit})',numeric_template(key),kind='integer' if unit in integers else 'number',
                           step=1 if unit in integers else .1,aliases=aliases.get(key,()),clear_replay=REPLAY)
                     for key,(title,unit,_) in SPECS.items())
    if route=='cooking_program':
        from clicomap.planning.cooking_program import INPUTS
        from .cooking_program_intake import REPLAY, numeric_template

        integers = ('원','원/곳','원/회','원/곳·년','곳','회/년')
        aliases = {
            'budget':('예산','구비','지원 예산','공공지원 예산','전체 공공 예산'),
            'unit_install':('설치 단가','점포당 설치비'),
            'unit_grant':('곳당 보조금','보조금','점포당 보조금'),
            'unit_district':('점포당 구비','곳당 구비'),
            'filter_y':('연간 필터비','점주 연간 필터비'),
            'filter_each':('회당 필터비','필터 교체비'),
            'filter_times':('연간 필터 교체 횟수',),
            'effect_sites':('분석 점포','배출 비교 점포 수'),
            'new_pct':('새 장치 질량 제거율','새 장치 제거율'),
            'weekend_weekend_hours':('주말형 주말 조리시간','주말 영업 대상의 주말 조리시간'),
        }
        return tuple(Field(key,f'{title}({unit})',numeric_template(key),kind='integer' if unit in integers else 'number',
                           step=1 if unit in integers else .1,aliases=aliases.get(key,()),clear_replay=REPLAY)
                     for key,(title,unit) in INPUTS.items())
    if route=='solvent_balance':
        from clicomap.planning.solvent_balance import INPUTS, SIDES
        from .solvent_balance_intake import REPLAY, label, numeric_template

        aliases = {
            'waste_pct': ('폐용제 VOC 함량', '폐용제 VOC 분율'),
            'waste_kg': ('폐용제 총량', '폐용제 반출량'),
            'opening': ('기초 재고', '연초 재고'),
            'closing': ('기말 재고', '연말 재고'),
            'reuse_kg': ('내부 재사용', '내부 재사용량'),
            'jobs': ('세척 건수',),
            'per_job_g': ('건당 신규 VOC', '세척당 신규 VOC'),
        }
        return tuple(Field(key, f'{title}({unit})', numeric_template(key), kind='integer' if field=='jobs' else 'number',
                           step=.1, aliases=tuple(f'{short} {alias}' for alias in (INPUTS[field][0], *aliases.get(field,()))
                                                  for short in (name, '기존' if side=='base' else '대안')),
                           clear_replay=REPLAY)
                     for side,name in SIDES.items() for field in INPUTS if field!='stock_same'
                     for key in (f'{side}_{field}',) for title,unit in (label(key),))
    if route=='coating_oxidizer':
        from .coating_oxidizer_intake import LABELS, REPLAY, numeric_template
        from clicomap.planning.coating_oxidizer import FUEL_SPECIES, MATERIAL_INPUTS, OXIDIZER_INPUTS

        keys=[]
        if values.get('phase_requested'):
            keys.extend(('phase_months','phase_output_share_pct'))
        only=values.get('oxidizer_only')
        for side in ('base',) if only else ('base','coating'):
            material=tuple(side+'_'+suffix for suffix in MATERIAL_INPUTS)
            keys.extend(material if any(key in values for key in material) else (side+'_generated_kg_y',))
        keys.extend(('baseline_control_pct',*OXIDIZER_INPUTS))
        if values.get('intensity_requested'):
            keys.extend(('reference_units','growth_pct'))
        if values.get('scope_requested'):
            keys.append('coverage_pct')
        if values.get('fuel_requested'):
            keys.append('oxidizer_only_gas_y' if only else 'both_oxidizer_gas_y')
            dryer='oxidizer_only_dryer_gas_y' if only else 'both_dryer_gas_y'
            keys.extend(k for k in ('base_dryer_gas_y',dryer) if values.get('dryer_separate') or k in values)
            selected_factors=[f'{source}_{pollutant}_g_m3' for pollutant in FUEL_SPECIES for source in ('oxidizer','dryer')]
            keys.extend(k for k in selected_factors if k in values or k=='oxidizer_CO2_g_m3')
        extras=[k for k,(_,unit) in LABELS.items() if unit and k in values and k not in keys]
        aliases={'phase_months':('도료만 먼저 쓰는 기간','도입 시차','도료만 적용 기간'),
                 'capture_pct':('포집률','포집율'), 'destruction_pct':('산화효율',), 'online_pct':('가동률',)}
        return tuple(Field(key,f'{label}({unit})',numeric_template(key),
                           kind='integer' if unit in ('개월','개') else 'number',step=.1 if unit=='%' else 1,
                           aliases=aliases.get(key,()),clear_replay=REPLAY) for key in (*keys,*extras) for label,unit in (LABELS[key],))
    if route=='carbon_replacement':
        from clicomap.planning.carbon_replacement import INPUTS
        from .carbon_replacement_question import REPLAY

        mode=values.get('mode')
        if mode=='efficiency':
            return ()
        keys=('months','delay','cycle_a','cycle_b','replacement','initial','monthly') if mode=='cost' else (
            'contained','release','capture','efficiency','days','saturated_days','saturated_mass','saturated_efficiency') if mode=='saturation' else (
            'contained','release','capture','efficiency')
        return tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',
                           kind='integer' if unit in ('일','개월','원') else 'number',clear_replay=REPLAY)
                     for key in keys for label,unit,*_ in (INPUTS[key],))
    if route=='printing_voc':
        from clicomap.planning.printing_voc import LABELS, MATERIALS, SIDES, label
        from .printing_voc_question import REPLAY

        normal = [('quantity','kg',('kg','L')),('content','%',('%','g/L')),('density','kg/L',())]
        specs=normal+[('airborne','%',()),('observed','kg',())]
        return tuple(Field(key,f'{label(key)}({unit})',f'{label(key)} {{0:g}}{unit}',step=.01,
                           aliases=(f'{SIDES[side]} {LABELS[suffix]}',MATERIALS[material]),clear_replay=REPLAY,
                           clear_related=(key+'_unit',) if variants else (),unit_variants=variants)
                     for material in MATERIALS for side in SIDES for suffix,unit,variants in specs
                     for key in (f'{material}_{side}_{suffix}',)
                     if (values.get('include_both') or material=='ink' or any(k.startswith(material+'_') for k in values)))
    if route=='school_exposure':
        from clicomap.planning.school_exposure import INTERVALS, PHYSICS, SCALARS, SERIES

        timing=values.get('mode')=='timing'
        replay='확인한 학교 노출 조건으로 다시 계산'
        numeric=['step','clock_shift'] if timing else [*PHYSICS,'breath']
        lists=['obs_out','obs_in'] if timing else ['base_out','policy_out']
        if not timing and values.get('rule'):
            numeric.append('threshold')
            lists.append('trigger')
        specs=[Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',step=.01,clear_replay=replay,
                     clear_related=('breath_reference',) if key=='breath' else ())
               for key in numeric for label,unit,*_ in (SCALARS[key],)]
        specs.extend(Field(key,f'{SERIES[key]}(µg/m³)',SERIES[key]+' {0}µg/m³',kind='string',clear_replay=replay)
                     for key in lists)
        if not timing:
            specs.extend(Field(key,label,label+' {0}',kind='string',clear_replay=replay) for key,label in INTERVALS.items())
        return tuple(specs)
    if route=='community_air':
        from clicomap.planning.community_air import COUNTS, FIELDS

        mode=values.get('mode','compare')
        keys=['volume','hours','initial','outside','source','deposition','air_a','pen_a','cadr_a']
        if mode=='delay':
            keys+=['aged','delay_months','days','threshold']
        else:
            keys+=['air_b','pen_b','cadr_b','watts_a','watts_b','tariff','threshold','filter_price','filter_count']
        if mode=='events' or any(key.startswith(('clean_','cook_')) for key in values):
            keys += [key for key in FIELDS if key.startswith(('clean_','cook_'))]
        linked={'cadr_b':('same_cadr',),'air_b':('same_window',),'pen_b':('same_window',)}
        specs=[Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',
                     kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS else .01,
                     clear_replay='확인한 정화·창호 조건으로 다시 계산',clear_related=linked.get(key,()))
               for key in keys for label,unit in (FIELDS[key],)]
        if mode!='delay':
            specs.extend((Field('same_window','창호 조건 동일','창호 조건 동일',options=(('적용','적용'),)),
                          Field('same_cadr','유효 CADR 동일','CADR 동일',options=(('적용','적용'),))))
        return tuple(specs)
    if route=='seasonal_heating':
        from clicomap.planning.seasonal_heating import COUNTS, FIELDS

        mode=values.get('mode','compare')
        keys=(['billed','other'] if mode=='billing' else
              ['units','replaced','term_days','term_daily','break_days','break_daily','term_load','break_load',
               'share','break_share','eta_old','eta_new','new_output','heat_value','old_ef','new_ef','price',
               'ua','term_indoor','term_outdoor','break_indoor','break_outdoor'])
        if mode=='extend':
            keys+=['night_weekly','night_weeks','night_per','night_share','night_load','night_indoor','night_outdoor','gross_heat']
        linked={'old_ef':('regulatory_ref',),'price':('price_ref',),'heat_value':('hv_ref',)}
        specs=[Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',
                     kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS else .01,
                     clear_replay='확인한 계절 난방 조건으로 다시 계산',clear_related=linked.get(key,()))
               for key in keys for label,unit in (FIELDS[key],)]
        if mode!='billing':
            specs.append(Field('basis','열효율의 발열량 기준','{0} 기준',options=(('총발열량','총발열량'),('순발열량','순발열량'))))
        return tuple(specs)
    if route=='building_hvac':
        from clicomap.planning.building_hvac import FIELDS, INTEGERS

        mode=values.get('mode','compare')
        keys=['heat','cool','ground_heat','ground_cool','air_heat','air_cool']
        if mode=='extend':
            keys+=['old_heat','old_cool','extra_heat','extra_cool','load_heat','load_cool']
        elif mode=='verify':
            keys+=['actual_ground','actual_air']
        else:
            keys+=['years','price_year','ground_capex','air_capex','ground_om','air_om','discount','flat']
            if mode=='sensitivity':
                keys+=['ground_rise','offpeak','peak','ground_share','air_share']
        linked={'discount':('discount_ref',),'ground_cool':('cooling_ref',)}
        return tuple(Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',
                           kind='integer' if key in INTEGERS else 'number',step=1 if key in INTEGERS else .01,
                           clear_replay='확인한 건물 냉난방 조건으로 다시 계산',clear_related=linked.get(key,()))
                     for key in keys for label,unit in (FIELDS[key],))
    if route=='classroom_ventilation':
        from clicomap.planning.classroom_ventilation import COUNTS,FIELDS,PM_FIELDS

        mode=values.get('mode','compare')
        common={'facilities','hours','volume','base_flow','leak'}
        pm=PM_FIELDS|{'pm_out','new_filter','vent_flow'}
        co={'co_initial','co_out','co_source','children','adults'}
        power={'base_w','filter_w','vent_w','high_w','grid'}
        keys=({'volume','base_flow','leak','short_minutes','outside_minutes'} if mode=='sampling' else
              common|co|PM_FIELDS|{'pm_out','pm_high','high_after','high_hours','high_flow'} if mode=='high' else
              common|pm|co|(power if mode=='boundary' else set()))
        linked={'hours':('occupied_window',),'outside_minutes':('outside_hourly',)}
        specs=[Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',kind='integer' if key in COUNTS else 'number',
                     step=1 if key in COUNTS else .01,clear_replay='확인한 교실 환기 조건으로 다시 계산',clear_related=linked.get(key,()))
               for key,(label,unit) in FIELDS.items() if key in keys]
        if mode=='sampling':
            specs.append(Field('outside_hourly','에어코리아 시간별 해상도','에어코리아 시간별 자료 적용',options=(('적용','적용'),)))
        else:
            specs.append(Field('use_emission_ref','재실자 CO₂ 발생률 대용','Persily CO₂ 발생률 적용',options=(('적용','적용'),)))
        return tuple(specs)
    if route=='gas_connection':
        from clicomap.planning.gas_connection import COUNTS,FIELDS

        keys=['homes','connected_buildings','insulated','shared','in_home','ins_capex','gas_opex','ins_opex']
        if values.get('focus')=='split' or 'revised_homes' in values:
            keys[1:1]=['revised_homes','revised_shared']
        if values.get('focus') in ('vacancy','support'):
            keys+=['vacant','occupied_heat','vacant_heat','loss','old_eta','old_price','gas_eta','gas_price']
        if values.get('focus')=='support':
            keys+=['awarded','ins_awarded','eligible_homes','eligible_charge']
        linked={'gas_price':('gas_reference',),'homes':('same_homes',),'insulated':('same_homes',)}
        specs=[Field(key,f'{label}({unit})',f'{label} {{0:g}}{unit}',kind='integer' if key in COUNTS else 'number',
                     step=1 if key in COUNTS else .01,clear_replay='확인한 배관·단열 조건으로 다시 계산',clear_related=linked.get(key,()))
               for key in keys for label,unit in (FIELDS[key],)]
        specs.extend((Field('same_pipe','변경안 공용 배관 유지','같은 배관 구간 유지',options=(('적용','적용'),)),
                      Field('same_homes','신규 연결·단열 동일 가구','기준안 동일 가구 비교',options=(('적용','적용'),)),
                      Field('use_gas_rate','공표 가스요금','공개 가스요금 적용',options=(('적용','적용'),))))
        if values.get('region')=='43150':
            specs.append(Field('ordinance','제천 조례 지원 상한','제천 조례 상한 적용',options=(('적용','적용'),)))
        return tuple(specs)
    if route=='wood_heating':
        from clicomap.planning.wood_heating import FIELDS, INDOOR

        keys=['wood_kg','base_hours','feed','wood_lhv','wood_moisture_wet','wood_eta','wood_factor']
        alternatives = values.get('alternatives',())
        if 'pellet' in alternatives:
            keys.extend(('pellet_lhv','pellet_eta','pellet_factor','pellet_aux'))
            if values.get('pellet_model_ref'):
                keys.append('pellet_hhv')
        if 'electric' in alternatives:
            keys.append('electric_cop')
        if values.get('retain'):
            keys.extend(('retained_kg','retained_pct','cold_days','cold_hours','cold_feed'))
        if values.get('want_village'):
            keys.append('households')
        if values.get('focus','cost')=='cost':
            keys.extend(('wood_price','electric_price'))
            if 'pellet' in alternatives:
                keys.extend(('pellet_price','pellet_capex'))
            if 'electric' in alternatives:
                keys.append('electric_capex')
            if values.get('include_wiring'):
                keys.append('wiring')
        if values.get('focus')=='indoor' or 'indoor_alt' in values:
            keys=[*INDOOR,*keys]
        keys.append('grid_factor')
        fields=[Field(key,label+(f'({unit})' if unit else ''),f'{label} {{0:g}}{unit}',step=.01,
                      kind='integer' if key in ('households','cold_days') else 'number')
                for key in keys for label,unit in (FIELDS[key],)]
        if 'pellet' in alternatives:
            fields.append(Field('pellet_lhv_ref','주거용 펠릿 품질 하한','주거용 펠릿 품질 하한 적용',options=(('적용','적용'),)))
            fields.append(Field('pellet_model_ref','산림청 등록 K-2DE 제품 참고값','K-2DE 등록 참고값 {0}',
                                options=(('적용','적용'),('해제','해제'))))
        fields.append(Field('experiment','국내 PM2.5 실험계수','국내 실험계수 적용',options=(('적용','적용'),)))
        fields.append(Field('joint_experiment','국내 시험의 기타 배출물질 계수','국내 공동 물질 계수 {0}',
                            options=(('적용','적용'),('해제','해제'))))
        fields.append(Field('wood_grade','장작 등급의 습량 함수율 상한','장작 {0} 함수율 상한 적용',
                            options=(('A1','A1 · 20%'),('A2','A2 · 25%'))))
        if values.get('focus')=='indoor' or 'indoor_alt' in values:
            fields.insert(0,Field('indoor_alt','실내 비교 대안','실내 비교 대안은 {0}',options=(('펠릿','펠릿 보일러'),('전기','전기 난방'))))
        return tuple(fields)
    if route=='boiler_rollout':
        from clicomap.planning.boiler_rollout import FIELDS, STAGES
        from clicomap.planning.boiler_rollout_effects import FIELDS as EFFECT_FIELDS, REFERENCE_CHOICE
        from clicomap.reporting.boiler_rollout import PAYER

        focus=values.get('focus')
        keys=['target','public_budget_krw','total_unit_krw','city_budget_krw','city_unit_krw']
        if focus=='stages':
            keys=[*STAGES,'as_of',*keys]
        elif values.get('effect_count_basis')=='reported':
            keys=['installed','as_of',*keys]
        if focus=='cost' or values.get('change_copay'):
            keys.extend(('install_price','base_copay','after_copay','payer'))
        if values.get('change_copay') or any(key in values for key in ('base_share','after_share')):
            keys.extend(('base_share','after_share'))
        templates={'as_of':'기준일 {0}', 'payer':'{0}', 'city_unit_krw':'가구당 시비 부담액 {0:g}원',
                   'install_price':'가구당 설치비 {0:g}원', 'eligible':'적격 확인 {0:g}가구'}
        options={'payer':tuple((v,v) for v in PAYER.values())}
        fields=[Field(key,label+(f'({unit})' if unit else ''),templates.get(key,f'{label} {{0:g}}{unit}'),options=options.get(key,()),
                      kind='string' if key in templates and not unit else 'number' if unit=='%' else 'integer',step=.1 if unit=='%' else 1)
                for key in keys for label,unit in (FIELDS[key],)]
        if values.get('application_cases'):
            fields.append(Field('application_cases','비교할 신청률','신청률 {0}',kind='string'))
        if values.get('effect_requested'):
            effect_forms = {'effect_units':'가정 설치 대수 {0:g}대','effect_start':'효과 평가 시작일 {0}',
                            'effect_end':'효과 평가 종료일 {0}','effect_months':'평가 기간 {0:g}개월',
                            'effect_annual_gas':'대당 연간 가스 사용량 {0:g}m³','effect_efficiency':'교체 전 효율 {0:g}%',
                            'effect_price':'가스 변동단가 {0:g}원/m³'}
            fields.extend(Field(key,label,effect_forms[key],kind='string' if not unit else
                                'integer' if key in ('effect_units','effect_months') else 'number',step=1.)
                          for key,(label,unit) in EFFECT_FIELDS.items())
            fields.append(Field('apply_effect_reference','공개 시험·월별 가스 근거',REFERENCE_CHOICE,
                                options=(('적용','공개 계수 적용'),)))
        if values.get('region') in ('30000','30110') and values.get('program_year') in (None,2025):
            fields.append(Field('public_rate_cap','2025년 대전시 공고 상한','2025년 대전시 공고 단가 적용',options=(('적용','적용'),)))
            if values['region']=='30110':
                fields.append(Field('public_budget_reference','2025년 대전 동구 사업 예산','2025년 동구 결산상 사업 예산 적용',options=(('적용','적용'),)))
        return tuple(fields)
    if route=='kerosene_heatpump':
        from clicomap.planning.kerosene_heatpump import FIELDS, INVENTORY, SEGMENTS
        from clicomap.reporting.kerosene_heatpump import BASIS

        keys=['place','month',*INVENTORY] if values.get('mode')=='inventory' else ['place','basis','eta','boiler_kw','backup','aux','cold_days']
        if values.get('mode')!='inventory':
            if values.get('annual') and values.get('regular_hours')!=0:
                keys.append('regular_backup')
            for slot in ('cold','regular') if values.get('annual') else ('cold',):
                keys.append(slot+'_hours')
                if values.get(slot+'_hours')!=0:
                    keys.extend(slot+'_'+suffix for suffix in ('load','kw','cop','temperature','water'))
            if values.get('want_cost'):
                keys.extend(('oil_price','power_price'))
            if values.get('want_emissions'):
                keys.extend(('pollutant','oil_factor'))
        backup_options=(('가동','가동'),('미가동','미가동'))
        options={'basis':tuple((x,x) for x in BASIS.values()),'backup':backup_options,'regular_backup':backup_options,
                 'pollutant':tuple((x,x) for x in ('PM2.5','PM10','NOx'))}
        templates={'place':'{0}','month':'{0}','backup':'보조 등유 보일러 {0}','basis':'{0}',
                   'regular_backup':'일반 난방 보조 등유 보일러 {0}',
                   'pollutant':'{0}','oil_factor':'등유 배출계수 {0:g}g/L'}
        fields=[]
        for key in keys:
            label,unit=FIELDS[key]
            template=templates.get(key,f'{label} {{0:g}}{unit}')
            fields.append(Field(key,label+(f'({unit})' if unit else ''),template,options=options.get(key,()),
                                kind='string' if key in ('place','month',*options) else 'number',step=1 if key=='cold_days' else .01))
        if values.get('mode')!='inventory':
            for slot,label in SEGMENTS.items():
                if slot+'_kw' in keys:
                    fields.append(Field(slot+'_reference',label+' 공개 기종 성능표',f'{label} HU091MR 공개 성능표 적용',
                                        options=(('적용','적용'),)))
            if values.get('want_emissions') and values.get('pollutant') in (None,'NOx'):
                fields.append(Field('oil_reference','저황 실내등유 NOx 공표 참고값',
                                    '황 0.001% 국내 등유 난방시설 NOx 계수 적용',options=(('적용','적용'),)))
        if values.get('annual') and values.get('mode')!='inventory':
            fields.append(Field('annual_confirmed','두 구간에 연간 난방 전체 포함','두 구간이 연간 난방 전체입니다.',options=(('포함','포함'),)))
        if values.get('want_emissions') and values.get('mode')!='inventory':
            years=sorted(set(values.get('grid_years',())) | set(values.get('grid',{})))
            fields.extend(Field(f'grid_{y}',f'{y}년 소비단 전력 배출계수(g/kWh)',f'{y}년 소비단 전력 배출계수 {{0:g}}g/kWh',step=.001) for y in years)
            if not years:
                fields.append(Field('grid_year_text','연도와 소비단 전력 배출계수','{0}',kind='string'))
        return tuple(fields)
    if route=='home_retrofit':
        from clicomap.planning.home_retrofit import FIELDS
        from clicomap.reporting.home_retrofit import BASIS

        if values.get('mode')=='normalize':
            keys=['before','after','before_empty','after_empty','before_gas','after_gas']
            keys.extend(('balance',) if values.get('weather') else ('before_hdd','after_hdd'))
        else:
            keys=['basis','heat','loss','old_eta','new_eta','delta']
            if values.get('basis')=='equal_heat':
                keys.remove('loss')
            if values.get('delta'):
                keys.extend(('season','balance'))
            if values.get('fuel_cost_requested') or 'fuel_tariff' in values:
                keys.append('fuel_tariff')
            if values.get('cap') is not None or values.get('actual_city'):
                keys.extend(('cap','insulation_city','boiler_city'))
                if values.get('combined'):
                    keys.append('joint_city')
        if 'place' not in values:
            keys.insert(0,'place')
        rows=[]
        for key in keys:
            label,unit=FIELDS[key]
            unit=values.get('gas_unit','kWh') if key.endswith('_gas') else unit
            template='{0}' if key in ('place','basis') else f'{label} {{0:g}}{unit}' if unit else f'{label} {{0}}'
            options=tuple((value,title) for value,title in BASIS.items()) if key=='basis' else ()
            if key=='basis':
                template='{0}로 비교합니다.'
                options=tuple((title,title) for title in BASIS.values())
            rows.append(Field(key,label+(f'({unit})' if unit else ''),template,kind='number' if unit else 'string',
                              step=.1 if unit in ('%','℃','℃·일') else 1,options=options))
        return tuple(rows)
    if route=='tourist_shuttle':
        from .extraction_grounding import ALIASES
        from clicomap.planning.tourist_shuttle import FIELDS, INTEGER, PARKING

        if values.get('mode')=='validation':
            keys=('survey_total','survey_car',*PARKING)
        else:
            keys=tuple(key for key in FIELDS if key not in ('place','survey_total','survey_car',*PARKING)
                       and (not values.get('electric') or key not in ('run_km','bus_factor')))
        if not values.get('place'):
            keys=('place',*keys)
        templates={'place':'{0}', 'peak':'성수기 {0}', 'species':'{0}'}
        rows=tuple(Field(key,label+(f'({unit})' if unit else ''),templates.get(key,f'{label} {{0:g}}{unit}'),
                         kind='number' if unit and key not in INTEGER else 'integer' if unit else 'string',
                         options=tuple((pollutant,pollutant) for pollutant in ALIASES) if key=='species' else (),
                         step=.01 if unit in ('g/km','명/대') else 1)
                   for key in keys for label,unit in (FIELDS[key],))
        if values.get('mode')=='validation':
            return (*rows,Field('matched','같은 기간·요일·시간대·집계 기준','같은 기간·요일·시간대·집계 기준입니다.',
                                options=(('matched','확인함'),)))
        return rows
    if route=='bus_priority':
        from clicomap.planning.bus_priority import FIELDS

        if values.get('mode')=='observations':
            return ()
        keys=['place','segment','period','model_month','inventory_year',
              *(key for key in FIELDS if key.startswith(('before_','after_')))]
        if values.get('car_scope'):
            keys.extend(('car_count','car_idle_seconds','car_idle_factor'))
        templates={'place':'{0}', 'segment':'대상 노선은 {0}.', 'period':'비교 기간 {0}',
                   'car_count':'승용차 통행 {0}건', 'car_idle_seconds':'승용차 대당 추가 엔진 가동 공회전 {0}초'}
        return tuple(Field(key,label+(f'({unit})' if unit else ''),templates.get(key,f'{label} {{0}} {unit}'),
                           kind='string' if not unit else 'integer' if key in ('car_count','inventory_year') else 'number',
                           step=.01 if key.endswith('factor') else 1) for key in keys for label,unit in (FIELDS[key],))
    if route=='commute_cycling':
        from .extraction_grounding import ALIASES
        from clicomap.planning.commute_cycling import EMISSION_FIELDS, FIELDS, INTEGER, MONTH_FIELDS, SURVEY_FIELDS

        mode=values.get('mode','compare')
        scope=[Field('region_name','시도·시군구','{0}',kind='string')]
        if mode=='weather':
            scope.append(Field('active_month','대상 연·월','{0} 월별 강수 검토',kind='string'))
        elif mode!='survey':
            scope.append(Field('period','공통 평가 기간','평가 기간 {0} 동안',kind='string'))
        if mode=='compare' and values.get('cost_reference'):
            scope.append(Field('operating_scope','공통 비용 범위','{0}',options=(('운영비 기준','운영비 기준'),('전체 사업비 기준','전체 사업비 기준(설치비 포함)'))))
        if mode=='emissions':
            scope.append(Field('species','배출 물질','{0}',options=tuple((key,key) for key in ALIASES)))
        keys=({'weather':MONTH_FIELDS,'survey':SURVEY_FIELDS,'emissions':('prior_car',*EMISSION_FIELDS),
               'compare':('budget','bus_cost','bike_cost','bike_rentals','bus_replaced','bike_replaced')})[mode]
        templates={'workdays':'근무일 {0}일','wet_days':'비 온 날 {0}일','dry_rides':'비 없는 날 하루 이용 {0}건/일',
                   'wet_retained':'비 온 날 유지율 {0}%','bike_rentals':'자전거 이용 {0}회',
                   'trip_km':'건당 회피거리 {0}km/건'}
        scope.extend(Field(key,f'{FIELDS[key][0]}({FIELDS[key][1]})',templates.get(key,FIELDS[key][0]+' {0}'+FIELDS[key][1]),
                           kind='integer' if key in INTEGER else 'number',step=.01 if key.endswith('factor') else 1) for key in keys)
        return tuple(scope)
    if route=='parking_demand':
        from clicomap.assistant.extraction_grounding import ALIASES
        from clicomap.planning.parking_demand import FIELDS, MODES

        mode = values.get('mode','inventory')
        fields = [Field('sites','대상 공영주차장 이름','{0}',kind='string')]
        if mode=='inventory':
            fields.append(Field('window','자료 조회 월','{0} 월별 가동률',kind='string'))
        if mode in ('displacement','economics'):
            fields.append(Field('period','공통 비교 기간','공통 비교 기간 {0} 동안',kind='string'))
        if mode=='displacement':
            fields.append(Field('species','배출 물질','검토 물질 {0}',options=tuple((key,key) for key in ALIASES)))
        if mode=='verification':
            matched = '같은 시설·도로·요일·시간대로 맞췄습니다.'
            fields.append(Field('matched','같은 시설·요일·시간대 확인','{0}',options=((matched,'일치'),)))
        for key in MODES[mode]:
            label,unit = FIELDS[key]
            template = {'share':'이동 비율 {0}%', 'distance':'대당 추가 주행거리 {0} km', 'idle':'대당 추가 공회전 {0} 분',
                        'before_road':'시행 전 도로 교통량 {0} 대', 'after_road':'시행 후 도로 교통량 {0} 대'}.get(key,label+' {0} '+unit)
            fields.append(Field(key,f'{label}({unit})',template,kind='integer' if unit in ('면','일','건','대','원') else 'number',
                                step=.01 if unit.startswith('g/') else 1))
        return tuple(fields)
    if route=='coal_transfer':
        from clicomap.assistant.coal_transfer_question import DATE_FIELDS, FLAGS, SPECIES
        from clicomap.planning.coal_transfer import INTEGER, MATCHED_PUBLIC, MASS_BASIS, SPECS

        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                Field('species','대상 물질','{0}',options=tuple((s,s) for s in SPECIES)),
                Field('public_basis','공개 질량 기준','{0}',options=tuple((s,s) for s in MASS_BASIS)),
                Field('matched_public','장부와 이송 경계 일치','{0}',options=tuple(MATCHED_PUBLIC.items())),
                *(Field(key,label,label+' {0}',kind='string') for key,label in DATE_FIELDS.items()),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if key in INTEGER else 'number')
                  for key,(label,unit,*_) in SPECS.items()),
                *(Field(key,label,'{0}',options=(('confirmed',label),)) for key,label in FLAGS.items()))
    if route=='pump_replacement':
        from clicomap.planning.pump_replacement import AP42, ARMS, COMMON, ELIGIBLE, FRESH, SAME_DUTY, SPECS, SPECIES, ZERO

        fields = [('place','대상 지역','대상 지역은 {0}'),('period','비교 연도','비교 기간은 {0}년')]
        checks = [('same_duty',SAME_DUTY),('criteria_met',ELIGIBLE),('fresh_water',FRESH)]
        units = [(key,label,unit) for key,(label,unit,*_) in COMMON.items()]
        for arm,name in ARMS.items():
            units.extend((arm+'_'+key,name+' '+label,unit) for key,(label,unit,*_) in SPECS.items())
            checks.extend(((arm+'_ap42',name+' '+AP42),(arm+'_electric',name+' '+ZERO)))
        return (*(Field(key,label,template,kind='integer' if key=='period' else 'string') for key,label,template in fields),
                Field('species','직접배출 물질','{0}',options=tuple((p,p) for p in SPECIES)),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','일','원') else 'number')
                  for key,label,unit in units),
                *(Field(key,label,'{0}',options=(('confirmed',label),)) for key,label in checks))
    if route=='quarry_transport':
        from clicomap.assistant.quarry_transport_question import CHOICES
        from clicomap.planning.quarry_transport import DISTANCE, PASS_COUNT, SILT_CHOICES, SPECS, SPECIES

        flags = ('같은 노선 왕복','건조 노면 기준','변경안 노면 조건 고정','같은 운송량·주행거리','완전 전기차 전량 교체','국내 25톤 참고계수')
        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                Field('species','대상 물질','대상 물질 {0}',options=tuple((s,s) for s in SPECIES)),
                Field('length_basis','거리 기준','{0}',options=tuple(DISTANCE.items())),
                Field('count_basis','통과 횟수 기준','{0}',options=tuple(PASS_COUNT.items())),
                Field('silt_ref','공개 미사 참고값','{0}',options=tuple((key,row[0]) for key,row in SILT_CHOICES.items())),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('회/일','일','대/일') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                *(Field(key,label,'{0}',options=(('confirmed',phrase),)) for (key,phrase),label in zip(CHOICES,flags,strict=True)))
    if route=='excavator_upgrade':
        from clicomap.planning.excavator_upgrade import CAPSS_CHOICE, GRANT_CHOICES, LOAD_CHOICE, MATCHED_CHOICE, PRICE_ONLY, SPECS, SPECIES, TIERS

        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                Field('species','대상 물질','대상 물질 {0}',options=tuple((s,s) for s in SPECIES)),
                Field('fuel_name','대체 연료 종류·혼합 규격','대체 연료는 {0}입니다.',kind='string'),
                Field('old_tier','기존 엔진 규제 단계','기존 엔진 {0}',options=tuple((s,s) for s in TIERS)),
                Field('new_tier','교체 엔진 규제 단계','교체 엔진 {0}',options=tuple((s,s) for s in TIERS)),
                Field('grant','공표 장치 지원 규격','{0}',options=tuple((k,v[0]) for k,v in GRANT_CHOICES.items())),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','일','원','원/일','원/년') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                *(Field(key,label,'{0}',options=(('confirmed',phrase),)) for key,label,phrase in
                  (('capss','CAPSS 산정계수',CAPSS_CHOICE),('capss_load','CAPSS 대표 부하율',LOAD_CHOICE),
                   ('matched','실측 비교 범위',MATCHED_CHOICE),('price_only','유류비만 보조',PRICE_ONLY))))
    if route=='forklift_priority':
        from clicomap.planning.forklift_priority import FUEL_SCOPE, LOAD_CHOICE, PUBLIC_CHOICE, SPECS, SPECIES, TIER_CHOICES, UNCHANGED, UNIFORM, WELL_MIXED

        choices = (('fuel_only','연료 원장 범위',FUEL_SCOPE),('public_cost','공개 개조 단가',PUBLIC_CHOICE),
                   ('uniform','구역 내 연료 배분',UNIFORM),('same_duty','비교할 작업 조건',UNCHANGED),('same_room','실내 계산 조건',WELL_MIXED),
                   ('capss_load','CAPSS 대표 부하율',LOAD_CHOICE))
        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                Field('species','대상 물질','대상 물질 {0}',options=tuple((s,s) for s in SPECIES)),
                Field('tier','CAPSS 지게차 규제 단계','{0}',options=tuple(TIER_CHOICES.items())),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','원','일') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                *(Field(key,label,'{0}',options=(('confirmed',phrase),)) for key,label,phrase in choices))
    if route=='sweeper_transition':
        from clicomap.planning.sweeper_transition import SPECS, SPECIES

        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                Field('species','대상 배출 물질','대상 물질 {0}',options=tuple((s,s) for s in SPECIES)),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('회','분','원') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                Field('demands','충전 사이 필요량 순서 (예 30, 40, 20)','구간별 필요 에너지 {0} kWh',kind='string'))
    if route=='delivery_moto':
        from clicomap.planning.delivery_moto import (
            CAPSS_CHOICES, CAPS, CAP_CHOICE, DIRECT_FACTORS, DIRECT_SPECS, ELECTRIC, EQUAL_GRANT, EXTRA_INCLUDED, PAYERS, PAYMENT_KEYS, RENT_SPLIT,
            SPECS, SPECIES, STABLE_ACTIVITY, daegu,
        )

        if values.get('view')=='direct':
            fields = ('replacement_km','per_vehicle_km',*(DIRECT_FACTORS[species] for species in values.get('pollutants',[])))
            return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                    Field('electric','전환 차량','{0}',options=(('confirmed',ELECTRIC),)),
                    Field('pollutants','대상 배출 물질','대상 배출 물질 {0}',kind='string'),
                    Field('count','전환 대수 (대)','전환 대수 {0} 대',kind='integer'),
                    *(Field(key,f'{DIRECT_SPECS[key][0]} ({DIRECT_SPECS[key][1]})',
                            f'{DIRECT_SPECS[key][0]} {{0}} {DIRECT_SPECS[key][1]}',kind='number') for key in fields),
                    Field('capss','기존 휘발유 이륜차의 CAPSS 범위','{0}',options=tuple(CAPSS_CHOICES.items())))

        specs = (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                 *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',
                         kind='integer' if unit in ('대','년','원','원/년','원/대·년') else 'number')
                   for key,(label,unit,_) in SPECS.items()),
                 Field('species','배출 물질','배출 물질 {0}',options=tuple((s,s) for s in SPECIES)),
                 Field('capss','기존 휘발유 이륜차의 CAPSS 범위','{0}',options=tuple(CAPSS_CHOICES.items())),
                 *(Field(key,f'{label} 부담 주체',f'{label} {{0}} 부담',options=tuple(PAYERS.items())) for key,label in PAYMENT_KEYS.items()),
                 Field('equal_grant','두 안의 구매 보조금','{0}',options=(('confirmed',EQUAL_GRANT),)),
                 Field('city_balance','업체 외 구독료 부담','{0}',options=(('confirmed',RENT_SPLIT),)),
                 Field('aligned','두 대수의 자료 범위','{0}',options=(('confirmed',STABLE_ACTIVITY),)),
                 Field('included','교체비가 구독에 포함되는지','{0}',options=(('confirmed',EXTRA_INCLUDED),)))
        if daegu(values.get('place')):
            specs += (Field('cap','대구시 공고 상한','{0}',options=tuple((key,CAP_CHOICE.format(row[0])) for key,row in CAPS.items())),)
        return specs
    if route=='bus_lifecycle':
        from clicomap.planning.bus_lifecycle import ADVANCE_ALL, ADVANCE_EARLY, CAPSS_CHOICE, CAPSS_ROWS, ELECTRIC, GRANT_TERMS, SPECS, suncheon

        fields = (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','개월','원','원/대·년') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                Field('advance_scope','폐차 변경 범위','{0}',options=(('all',ADVANCE_ALL),('early',ADVANCE_EARLY))),
                Field('capss_class','기존 차량의 CAPSS 참고식','{0}',options=tuple((key,CAPSS_CHOICE.format(row[0])) for key,row in CAPSS_ROWS.items())),
                Field('electric','교체 차량','{0}',options=(('confirmed',ELECTRIC),)))
        if suncheon(values.get('place')):
            fields += (Field('grant_terms','순천시 공고 회수 기준','{0}',options=(('confirmed',GRANT_TERMS),)),)
        return fields
    if route=='school_bus_transition':
        from clicomap.planning.school_bus_transition import CAPSS_CHOICE, CAPSS_DIESEL, SPECS

        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','원','년') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                Field('budget_basis','예산 범위','{0}',options=(('public','공공 보조금 기준'),('purchase','차량 구매 총액 기준'))),
                Field('capss_class','경유·LPG 공개 계수','{0}',options=tuple(
                    (key,CAPSS_CHOICE.format(size=row[0])) for key,row in CAPSS_DIESEL.items())))
    if route=='freight_electrification':
        from clicomap.planning.freight_electrification import CAPSS_ROWS, GRID_CHOICE, PORT_CHOICES, ROAD_CHOICE, SPECS

        return (Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit in ('대','일') else 'number')
                  for key,(label,unit,_) in SPECS.items()),
                Field('road_reference','공개 차량 NOx 참고식','{0}',options=tuple(
                    (key,ROAD_CHOICE.format(category=row[0])) for key,row in CAPSS_ROWS.items())),
                Field('grid_plant','공개 발전 NOx 대용값','{0}',options=tuple(
                    (plant,GRID_CHOICE.format(plant=plant)) for plant in PORT_CHOICES)))
    if route=='lez_window':
        from clicomap.planning.lez_window import REGISTER, SPECS, city_match, survey_scope

        fields = [Field('place','대상 지역','대상 지역은 {0}',kind='string'),
                  Field('base','기준안 제한 시간','기준안 시간 {0}',kind='string'),
                  Field('peak','출퇴근안 제한 시간','출퇴근안 시간 {0}',kind='string')]
        if survey_scope(values.get('place')):
            fields.append(Field('site','조사 교차로','교통량 적용 {0}',kind='string'))
        if city_match(values.get('place')):
            fields.append(Field('composition','차종별 통행 구성','{0}',options=(('register',REGISTER),)))
        for key,(label,unit,_) in SPECS.items():
            fields.append(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if unit=='대' else 'number'))
        return tuple(fields)
    if route=='emergency_response':
        from clicomap.planning.emergency_response import ACTIONS, PRIORITIES
        from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

        fields = [Field('place','대상 지역','대상 지역은 {0}',kind='string')]
        if values['mode']=='history': return tuple(fields)
        fields.append(Field('budget','공통 예산 (원)','예산 {0} 원',kind='integer'))
        fields.extend(Field(key,RESPONSE_ACTIONS[key]+' 하루 비용 (원/일)',RESPONSE_ACTIONS[key]+' 하루 {0} 원',
                            kind='integer') for key in ACTIONS)
        if values['mode']=='replay':
            fields.extend((Field('window','비교 기간','비교 기간 {0}',kind='string'),
                           Field('criterion','고농도 기준','{0}',kind='string'),
                           Field('priority','하루 한 조치안 우선순위','{0}',options=tuple(PRIORITIES.items()))))
        return tuple(fields)
    if route=='school_idling':
        from clicomap.planning.school_idling import CODE, FLEET_BASIS, INTEGER, KEYS, MATCHED, SPECS, WAGE_CHOICES

        mode = values['mode']
        fields = [Field('place','대상 지역','대상 지역은 {0}',kind='string')]
        for key in KEYS[mode]:
            label,unit,_ = SPECS[key]
            integer = unit in INTEGER
            fields.append(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',
                                kind='integer' if integer else 'number',step=1 if integer else .01))
        if mode=='plan' and values.get('place',{}).get('code')==CODE and 'hourly_cost' not in values:
            wage_options = tuple((str(year),label) for year,label in WAGE_CHOICES.items()
                                 if values.get('plan_year') in (None,year))
            if wage_options:
                fields.append(Field('wage_reference','기본급 참고 기준','{0}',
                                    options=wage_options+(('none','생활임금 참고 취소'),)))
        if mode=='fleet':
            fields.append(Field('fleet_basis','동일 통행과 차량당 감소 시간','{0}',options=(('confirmed',FLEET_BASIS),)))
        if mode in ('observe','safety'):
            fields.append(Field('matched','전후 관찰 기준','{0}',options=(('confirmed',MATCHED),)))
        return tuple(fields)
    if route=='carfree':
        from .carfree_question import CONFIRM
        from clicomap.planning.carfree import KEYS, PERIODS, ROSTER, SCALARS

        mode=values['mode']
        labels = {'pilot':'시범 시간','sat':'토요일 시간','sun':'일요일 시간','sun_cap':PERIODS['sun_cap']}
        fields = [Field('place','대상 지역','대상 지역은 {0}',kind='string')]
        if mode=='schedule':
            fields.extend(Field(key,label,label+' {0}',kind='string') for key,label in labels.items())
        if mode=='monitor':
            fields.append(Field('species','입경','{0}',options=(('PM2.5','PM2.5'),('PM10','PM10'))))
        for key in KEYS[mode]:
            if key in SCALARS:
                label,unit = SCALARS[key]
                template = ('공통 버스 운행횟수' if key=='bus_runs' else label)+' {0} '+unit
                integer = unit in ('원','원/시간','회')
                fields.append(Field(key,f'{label} ({unit})',template,kind='integer' if integer else 'number',step=1 if integer else .01))
            elif key in ROSTER:
                fields.append(Field(key,ROSTER[key],ROSTER[key]+': {0}',kind='string'))
            elif key=='paired':
                fields.append(Field(key,'시행 전·중 관측 조건','{0}',options=(('confirmed',CONFIRM),)))
        return tuple(fields)
    if route=='corridor_restriction':
        from clicomap.planning.corridor_restriction import DIRECTIONS, SCALARS, STATION_DIRECTIONS

        directions = STATION_DIRECTIONS if values.get('teheran') else {
            key:value for key,value in DIRECTIONS.items() if key=='both' or key not in STATION_DIRECTIONS}

        return (Field('place','대상 지역','{0}',kind='string'),
                Field('corridor','대상 도로','대상 도로는 {0}',kind='string'),
                Field('dates','시행일 (YYYY-MM-DD)','시행일 {0}',kind='string'),
                Field('hours','시행 시간대','{0}',kind='string'),
                Field('direction','통행 방향','{0}',options=tuple(directions.items())),
                *(Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',
                        kind='integer' if unit=='대' else 'number',step=1 if unit=='대' else .01)
                  for key,(label,unit) in SCALARS.items()),
                Field('same_detour','변경안 우회거리','{0}',options=(('yes','우회 거리는 그대로'),)))
    if route=='flood_cleanup':
        from clicomap.planning.flood_cleanup import CLOCKS, INTEGER, MATCHED, MODE_KEYS, OBSERVATION, SPECS

        mode=values['mode']
        rows=[Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if key in INTEGER else 'number',
                    step=1 if key in INTEGER or unit=='원' else .01)
              for key in MODE_KEYS[mode] for label,unit in (SPECS[key],)]
        if mode=='cost':
            rows.extend(Field(key,label+' (시:분)',label+' {0}',kind='string') for key,label in CLOCKS.items())
        elif mode=='collection':
            size=min(7,values.get('collection_days',1))
            rows.extend(Field(f'collected.{day}',f'{day}일차 수거량 (kg)',f'{day}일차 수거량 {{0}} kg',step=.1)
                        for day in range(1,int(size)+1))
        elif mode=='weekly':
            rows.append(Field('week_start','주간 집계 시작일 (YYYY-MM-DD)','주간 집계 시작일 {0}',kind='string'))
            rows.extend(Field(f'daily.{day}.{kind}',f'{day}일차 {label} ({unit})',f'{day}일차 {label} {{0}} {unit}',
                              kind='integer' if kind=='hours' else 'number',step=1 if kind=='hours' else .1)
                        for day in range(1,8) for kind,(label,unit) in OBSERVATION.items())
        else:
            rows.append(Field('matched','같은 시각·입경','{0}',options=(('confirmed',MATCHED),)))
        return tuple(rows)
    if route=='road_link_review':
        from clicomap.planning.road_link_review import ALIGNMENT, AP42, COMMON_AXIS, DATE_FIELDS, INTEGER, MATCHED_MASS, MODE_KEYS, SPECS

        mode = values['mode']
        rows = [Field(key,f'{label} ({unit})',f'{label} {{0}} {unit}',kind='integer' if key in INTEGER else 'number',
                      step=1 if key in INTEGER else .01) for key in MODE_KEYS[mode] for label,unit in (SPECS[key],)
                if not (key=='after_silt' and values.get('same_silt'))]
        if mode=='alignment':
            rows.extend(Field(key,label+' (시작–끝 m)',label+' {0}',kind='string') for key,label in ALIGNMENT.items())
            rows.append(Field('axis','거리표와 방향','{0}',options=(('confirmed',COMMON_AXIS),)))
        if mode=='compare':
            rows.extend(Field(key,label+' (YYYY-MM-DD 목록)',label+' {0}',kind='string') for key,label in DATE_FIELDS.items())
            rows.append(Field('matched_mass','공통 날짜의 질량','{0}',options=(('confirmed',MATCHED_MASS),)))
        if mode in ('lane','decompose'):
            rows.extend((Field('ap42','건조 포장도로 참고식','{0}',options=(('confirmed',AP42),)),
                         Field('species','입경','{0}',options=(('PM10','PM10'),('PM2.5','PM2.5')))))
        return tuple(rows)
    if route=='sweeping_trial':
        from .sweeping_trial_question import MEASURES
        from clicomap.planning.sweeping_trial import COMMON_SCOPE, EVENT, MATCHED, MONITOR, UNITS, WATER, WINTER

        def numeric(key,label,unit,integer=False,prefix=''):
            return Field(key,f'{prefix}{label} ({unit})',prefix+label+' {0} '+unit,
                         kind='integer' if integer else 'number',step=1 if integer or unit=='원' else .01)

        mode = values['mode']
        if mode=='winter':
            return tuple(numeric(key,label,unit,True) for key,(label,unit) in WINTER.items())
        if mode=='monitor':
            unit = UNITS.get(values.get('measure'))
            common = (Field('measure','관측 지표','{0}',options=tuple(MEASURES.items())),
                      numeric('late_hours','지연 관측 시간','시간'))
            if not unit:
                return common
            return (*common,*(numeric(key,label,unit) for key,(label,_) in MONITOR.items()),
                    Field('matched','청소 전·직후·지연 관측 비교 조건','{0}',options=(('confirmed',MATCHED),)))
        rows = [Field('scope','같은 노선·거리·작업 범위','{0}',options=(('confirmed',COMMON_SCOPE),))]
        if values.get('exclude_rain'):
            rows.append(numeric('rain_hours','강우 직후 제외 시간','시간'))
        if values.get('water_reference'):
            rows.extend(numeric(key,label,unit) for key,(label,unit) in WATER.items())
        selected = list(values.get('events',{}))[-3:] or ['1']
        rows.extend(numeric(f'events.{event}.{key}',label,unit,prefix=f'짝 {event} ')
                    for event in selected for key,(label,unit) in EVENT.items()
                    if not key.endswith('_rain') or values.get('exclude_rain'))
        return tuple(rows)
    if route=='sweeping_service':
        from clicomap.planning.sweeping_service import COUNTS, KEYS, MATCHED, SPECS, STRIPS, WINDOWS

        mode = values['mode']
        rows = [Field(key,f'{label} ({unit})',label+' {0} '+unit,
                      kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS or unit=='원' else .01)
                for key in KEYS[mode] for label,unit in (SPECS[key],)]
        if mode=='routes' and values.get('rush'):
            rows.extend(Field(key,label,label+' {0}',kind='string') for key,label in WINDOWS.items())
        if mode=='geometry':
            rows.append(Field('strips','겹침 조건','{0}',options=tuple(STRIPS.items())))
        if mode=='verification' and set(KEYS[mode][2:])&values.keys():
            rows.append(Field('matched','전후 관측 비교 조건','{0}',options=(('confirmed',MATCHED),)))
        return tuple(rows)
    if route=='recycled_aggregate':
        from .recycled_aggregate_question import FLAGS
        from clicomap.planning.recycled_aggregate import INTEGER, KEYS, POLLUTANTS, PROVENANCE, SPECS

        mode = values.get('mode','cost')
        rows = []
        for key in KEYS[mode]:
            label,unit = SPECS[key]
            evidence = ('결산' if unit=='원' else '실측') if values.get('records_only') and key in PROVENANCE else ''
            tagged = f'{label} {evidence}'.strip()
            rows.append(Field(key,f'{tagged} ({unit})',tagged+' {0:g} '+unit,
                              kind='integer' if key in INTEGER else 'number',step=1 if key in INTEGER or unit=='원' else .01))
        flag = {'combined':'disjoint','sequence':'sequential','wind':'wind_scope','monitor':'paired'}.get(mode)
        if flag and not (mode=='wind' and values.get('records_only')):
            phrase = FLAGS[flag][0]
            rows.append(Field(flag,phrase,'{0}',options=(('confirmed',phrase),)))
        if mode=='monitor':
            rows.insert(0,Field('pollutant','공통 입경','{0}',options=tuple((p,p) for p in POLLUTANTS)))
        return tuple(rows)
    if route=='playground_exposure':
        from .playground_exposure_question import FLAGS
        from clicomap.planning.playground_exposure import COUNTS, POLLUTANTS, SPECS

        if values.get('mode')=='monitor':
            keys = ('yard_sensor','gate_sensor')
            flags = ('pair',)
        else:
            keys = tuple(key for key in SPECS if key not in ('yard_sensor','gate_sensor') and
                         (values.get('mode')=='compare' or key not in ('other_days','other_base','other_surface','dry_surface')))
            flags = ('same_dry','relocate')
        return (Field('pollutant','적용 입경','{0}',options=tuple((p,p) for p in POLLUTANTS)),
                *(Field(key,f'{label} ({unit})',label+' {0:g} '+unit,
                        kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS else .01)
                  for key in keys for label,unit in (SPECS[key],)),
                *(Field(key,FLAGS[key][0],'{0}',options=(('confirmed',FLAGS[key][0]),)) for key in flags))
    if route=='earthwork_support':
        from clicomap.planning.earthwork_support import SPECS, TRANSFER

        keys = {'support':('months','area','area_rate','hours','hour_rate'),
                'rain':('hours','stopped','recovered','pm_rate'),
                'evidence':(), 'transfer':('tonnes','wind','moisture','silt'),
                'timeline':()}.get(values.get('mode'),())
        rows = [Field(key,f'{label} ({unit})',label+' {0:g} '+unit,kind='integer' if key=='months' else 'number',step=1 if key=='months' else .01)
                for key in keys for label,unit in (SPECS[key],)]
        if values.get('mode')=='transfer':
            rows.insert(0,Field('ap42','야외 토사 상하차 모델','{0}',options=(('confirmed',TRANSFER),)))
        return tuple(rows)
    if route=='construction_dust':
        from clicomap.planning.construction_dust import BUILDINGS

        return (Field('building','건축물 유형','{0}',options=tuple((key,label) for key,(label,_) in BUILDINGS.items())),
                Field('area','건축 착공면적 (m²)','건축 착공면적 {0:g} m²',step=.01),
                Field('months','토공 기간 (개월)','토공 기간 {0:g}개월',step=.1))
    if route=='wheelwash':
        from .wheelwash_question import FLAGS, SILT_OPTIONS
        from clicomap.planning.wheelwash import EPA_K, IDLE_SPECIES, INTS, SPECS

        return (*(Field(key,f'{label} ({unit})',label+' {0:g} '+unit,
                        kind='integer' if key in INTS else 'number',step=1 if key in INTS else .01)
                  for key,(label,unit) in SPECS.items()),
                Field('idle_species','공회전 오염물질','{0}',options=tuple((name,name) for name in IDLE_SPECIES)),
                Field('road_species','재비산 입경','{0}',options=tuple((name,name) for name in EPA_K)),
                Field('silt_reference','개별안 CAPSS 도로 등급','{0}',options=SILT_OPTIONS),
                *(Field(key,phrase,'{0}',options=(('confirmed',phrase),)) for key,phrase in FLAGS.items()))
    if route=='port_ice_load':
        from .port_ice_load_question import TYPES
        from clicomap.planning.port_ice_load import PEAK_SOURCES, SPECS

        return (Field('start','성수기 시작 월','성수기 시작 월 {0:g}월',kind='integer'),
                Field('end','성수기 종료 월','성수기 종료 월 {0:g}월',kind='integer'),
                *(Field(key,f'{label} ({unit})',label+' {0:g} '+unit,
                        kind='integer' if key=='years' else 'number',step=1 if key=='years' else .01)
                  for key,(label,unit) in SPECS.items()),
                Field('ice_type','FAO 온대 제빙 방식','{0}',options=tuple(TYPES.items())),
                Field('peak_basis','성수기 전력량 산정 기준','{0}',options=tuple(PEAK_SOURCES.items())))
    if route=='port_truck_queue':
        from .port_truck_queue_question import CHOICES
        from clicomap.planning.port_truck_queue import COUNTS, SPECIES, SPECS

        return (*(Field(key,f'{label} ({unit})',label+' {0:g} '+unit,
                        kind='integer' if key in COUNTS else 'number',step=1 if key in COUNTS else .01)
                  for key,(label,unit) in SPECS.items()),
                Field('species','배출물질','{0}',options=tuple((name,name) for name in SPECIES)),
                *(Field(key,phrase,'{0}',options=(('confirmed',phrase),)) for key,phrase in CHOICES.items()))
    if route=='stockpile_control':
        from .stockpile_control_question import CHOICES
        from clicomap.planning.stockpile_control import INTEGERS, SPECS

        return (*(Field(key,f'{name} ({unit})',name+' {0:g} '+unit,
                        kind='integer' if key in INTEGERS else 'number',step=1 if key in INTEGERS else .01)
                  for key,(name,unit) in SPECS.items()),
                *(Field(key,phrase,'{0}',options=(('confirmed',phrase),)) for key,phrase in CHOICES.items()),
                Field('scope_pending','비교 범위','{0}',options=(('one','한 야적장으로 비교'),)))
    if route=='shipyard_dust':
        from .shipyard_dust_question import CHOICES
        from clicomap.planning.shipyard_dust import ACTIVITY_UNITS,PM,RATE_UNITS,SPECS

        basis = values.get('basis','tonne')
        units = {'활동':ACTIVITY_UNITS,'계수':RATE_UNITS}
        return (*(Field(key,f'{name} ({units[unit][basis] if unit in units else unit})',
                       name+' {0:g} '+(units[unit][basis] if unit in units else unit),
                       kind='integer' if unit.startswith('원') else 'number',step=1 if unit.startswith('원') else .01,
                       unit_variants=tuple(units[unit].values()) if unit in units else ())
                  for key,(name,unit,_) in SPECS.items()),
                Field('species','배출 입경','{0}',options=tuple((name,name) for name in PM)),
                *(Field(key,choices[0],'{0}',options=(('confirmed',choices[0]),)) for key,choices in CHOICES.items()))
    if route=='cargo_equipment':
        from .cargo_equipment_question import CHOICES
        from clicomap.planning.cargo_equipment import INTEGERS, SPECS, SPECIES

        return (*(Field(key,f'{name} ({unit})',name+' {0:g} '+unit,
                       kind='integer' if key in INTEGERS else 'number',step=1 if key in INTEGERS else .1)
                  for key,(name,unit,_) in SPECS.items()),
                Field('species','같은 배출물질','{0} 기준',options=tuple((name,name) for name in SPECIES)),
                *(Field(key,label,'{0}',options=options) for key,options in CHOICES.items()
                  for label in (options[0][1] if len(options)==1 else '충전량 공개 대용값',)))
    if route=='port_budget':
        from clicomap.assistant.port_budget_question import GOALS, INSTALL, PROGRAM, PROFILES, SHIP_PROFILES
        from clicomap.planning.port_budget import INTEGERS, SPECS

        return (Field('scope','공공예산 적용 범위','{0}',options=(('install',INSTALL),('program',PROGRAM))),
                Field('objective','우선 감축 물질','{0}',options=tuple(GOALS.items())),
                Field('profile','건조 표면의 임계 마찰속도 대용값','{0}',options=tuple(PROFILES.items())),
                Field('ship_tier','C3 중속 보조디젤 MGO/MDO의 EPA 등급별 대용값','{0}',options=tuple(SHIP_PROFILES.items())),
                *(Field(key,f'{name} ({unit})',name+' {0:g} '+unit,
                         kind='integer' if key in INTEGERS else 'number',step=1 if key in INTEGERS else .01)
                  for key,(name,unit,_) in SPECS.items()))
    if route=='shore_priority':
        from clicomap.reporting.shore_priority import GLOBAL, SHIPS, SPECS

        return (*(Field(f'{ship}__{key}',f'{SHIPS[ship]} {name} ({unit})',
                        f'{SHIPS[ship]} {name} '+'{0:g} '+unit,
                        kind='integer' if key=='plan' else 'number',step=1 if key=='plan' else .1)
                  for ship in values.get('ships',()) for key,(name,unit,_) in SPECS.items()),
                *(Field(key,f'{name} ({unit})',name+' {0:g} '+unit,step=1)
                  for key,(name,unit,_) in GLOBAL.items()))
    if route == 'backup_power':
        from clicomap.reporting.backup_power import CHOICES
        from clicomap.scenarios.backup_power import FACTORS, NUMBERS

        options = {key:tuple((choice,choice) for choice in choices) for key,choices in CHOICES.items()}
        options.update(pollutant=tuple((name,name) for name in FACTORS),
                       diesel=(('경유 엔진','경유 엔진'),),
                       uncontrolled=(('배기가스 후처리 없음','후처리 없음'),('배기가스 후처리 있음','후처리 있음')))
        fields = tuple(Field(key,f'{label} ({unit})',label+' {0:g} '+unit,step=.01)
                       for key,(label,unit,_,_) in NUMBERS.items())
        return (*fields,Field('profile','정전 구간별 지속시간·필수 부하·태양광','{0}',kind='string'),
                Field('hourly','시간대별 기준·대안 경유(L)','{0}',kind='string'),
                Field('events','발전기 일지 날짜·시간·목적·연료', '{0}',kind='string'),
                Field('event_year','첫 화면 일지 연도','일지 확인 연도 {0:g}년',kind='integer'),
                *(Field(key,label,'{0}',options=options[key]) for key,label in (
                    ('island','정전 중 독립운전'),('pollutant','배출 물질'),('ap42','AP-42 참고계수'),
                    ('eea','EMEP/EEA 참고계수'),('kr_diesel','경유 품질 상한'),
                    ('diesel','경유 엔진 확인'),('uncontrolled','배기가스 후처리'))))
    if route == 'rice_ammonia':
        from clicomap.planning.rice_ammonia import LABELS, UNITS
        from clicomap.reporting.rice_ammonia import REFERENCE_CHOICE

        options = ((REFERENCE_CHOICE,'국내 담수 논 시험값 적용'),('실측만 사용','현장 계수만 사용'))
        return (*(Field(key,f'{LABELS[key]} ({unit})',LABELS[key]+' {0:g} '+unit,step=0.1) for key,unit in UNITS.items()),
                Field('reference','배출분율 참고자료','{0}',options=options))
    if route=='coal_emissions':
        from clicomap.reporting.coal_emissions import FACILITIES, PERIOD, POLLUTANTS, SPECS, STACK_BASIS, TOTAL_BASIS, TRANSFER

        if values.get('intent')=='power_operation':
            from clicomap.planning.power_operation import SPECS as operation_specs

            prefix = '황사일을 제외한 ' if values.get('op_dust_adjust')=='pending' else ''
            return (*(Field(key,f'{label} ({unit})',(prefix if key=='op_part_h' else '')+f'{label} {{0:g}}{unit}',step=.01)
                      for key,(label,unit,_) in operation_specs.items()),
                    Field('op_unit','대상 호기','대상 {0:g}호기',kind='integer'),
                    Field('op_period','황사를 함께 볼 날짜','{0}',kind='string'),
                    Field('op_dust_source','인근 황사 관측 지점','{0}',options=(('hongseong_177','기상청 홍성 177 황사 목측'),)))
        if values.get('intent')=='power_replacement':
            from clicomap.planning.power_replacement import INPUTS, METER, REMAINDER

            return (*(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}',step=.001) for key,(label,unit,*_) in INPUTS.items()),
                    Field('replacement_fuel','대체 발전원','대체 발전원 {0}',kind='string'),
                    Field('replacement_meter','같은 시간대의 송전단 기준','{0}',options=(('confirmed',METER),)),
                    Field('replacement_demand','나머지 전력을 충당하는 방법','{0}',options=(('confirmed',REMAINDER),)),
                    Field('replacement_proxy','서인천 공개 월평균 원단위','{0}',kind='string'))
        if values.get('intent')=='power_dispatch':
            from clicomap.planning.power_dispatch import CONFIRM, input_specs

            return (Field('dispatch_site','대상 발전소 이름','{0}',kind='string'),
                    Field('dispatch_unit','대상 호기 또는 전체 호기','{0}',kind='string'),
                    Field('dispatch_months','감발 시행 월','{0}만 시행',kind='string'),
                    *(Field(key,label+' (kg)',label.replace('감발 적용','대안')+' {0:g}kg',step=.1) for key,label in input_specs(values)),
                    Field('dispatch_basis','같은 호기·월의 월 전체 배출량','{0}',options=(('confirmed',CONFIRM),)))
        if values.get('intent')=='power_maintenance':
            from clicomap.reporting.power_maintenance import POLLUTANTS as pollutants

            return (Field('maintenance_year','평가 연도','{0:g}년',kind='integer'),
                    Field('maintenance_pollutant','굴뚝 배출 물질','{0}',options=tuple((p,p) for p in pollutants)),
                    Field('maintenance_event','대안별 호기·정지·재가동 조건','{0}',kind='string'))
        if values.get('intent')=='stack_history':
            from clicomap.reporting.power_stack_history import PUBLIC_FACILITIES as sites, POLLUTANTS as pollutants, WESTERN_FACILITIES

            selection = (
                Field('facility','자료의 발전소','{0}',options=tuple((site,row[0]) for site,row in sites.items())),
                Field('history_base','기준 기간(연도 또는 월)','기준 기간 {0}',kind='string'),
                Field('history_compare','비교 기간(연도 또는 월)','비교 기간 {0}',kind='string'),
                Field('history_pollutant','공표 물질','{0}',options=(*pollutants.items(),('all','공표 물질 전체'))),
                Field('history_rate','사용자 가정 감축률(%)','감축률 {0:g}%'),
            )
            if values.get('facility') not in WESTERN_FACILITIES:
                return selection
            units = WESTERN_FACILITIES[values['facility']][3]
            options = tuple((unit,unit) for unit in units)
            if values['facility']!='pyeongtaek_power':
                options = (*options,('all','전체 호기'))
            return (*selection,Field('history_unit','자료의 호기','대상 호기 {0}',options=options))
        scope = (
            Field('facility','자료의 사업장','{0}',options=tuple(FACILITIES.items())),
            Field('transfer','하역 방식','{0}',options=tuple(TRANSFER.items())),
            *(Field(key,label+' 입경',label+' 입경 {0}',options=tuple((item,item) for item in POLLUTANTS))
              for key,label in (('handling_pm','하역'),('stack_pm','굴뚝'))),
            Field('same_period','평가기간 일치','{0}',options=(('yes',PERIOD),)),
            Field('stack_basis','굴뚝의 농도·유량 기준','{0}',options=(('yes',STACK_BASIS),)),
            Field('same_total','총먼지 채취와 보고 기준','{0}',options=(('yes',TOTAL_BASIS),)),
        )
        numbers = (Field(key,f'{label}({values.get(key+"_unit",unit)})',label+' {0:g}'+values.get(key+'_unit',unit))
                   for key,(label,unit,_) in SPECS.items())
        return (*scope,*numbers)
    if route=='policy_window':
        return (Field('region','조회할 시도·시군구','대상 지역 {0}',kind='string'),
                Field('anchor','비교 기준일','비교 기준일 {0}',kind='string'),
                Field('days','기준일 전후 각각의 일수','전후 {0:g}일',kind='integer'))
    if route=='industrial_city':
        from clicomap.reporting.industrial_city import CHOICES

        return (Field('city','비교할 도시','대상 도시 {0}',kind='string'),
                Field('scope','배출원 부문','{0}',options=tuple(CHOICES.items())),
                Field('year','공통 배출 기준연도','배출 기준연도 {0:g}년',kind='integer'),
                Field('coverage','현재 배출 중 대상 비중(%)','현재 배출 중 대상 비중 {0:g}%'),
                Field('net','대상 배출의 추가 순감축률(%)','대상 배출의 추가 순감축률 {0:g}%'),
                Field('direct','부문 전체 순감축률(%)','부문 전체 순감축률 {0:g}%'),
                Field('years','평가기간(년)','{0:g}년 동안',kind='integer'))
    if route=='regional_traffic':
        from clicomap.reporting.regional_traffic import WEEKS

        return (Field('regions','함께 규제할 두 시군구','비교 지역 {0}',kind='string'),
                Field('days','공통 시행기간(일)','{0:g}일 동안',kind='integer'),
                Field('activity','두 지역 공통 활동 감소율(%)','두 지역 공통 도로 활동 감소율 {0:g}%'),
                *(Field('activity_'+area['code'],area['name']+' 활동 감소율(%)',area['name']+' 도로 활동 감소율 {0:g}%')
                  for area in values.get('areas',())),
                Field('start','공통 시행 시작일','시작일 {0}',kind='string'),
                Field('week','공통 시행 요일','{0}',options=tuple(WEEKS.items())),
                Field('year','공통 CAPSS 기준연도','배출 기준연도 {0:g}년',kind='integer'))
    if route=='capss_basis':
        return (Field('region','대상 시도·시군구','{0}',kind='string'),
                Field('scopes','검토 부문','{0}',options=(('industrial','사업장 부문'),('road','도로이동오염원'),('both','사업장·도로이동오염원'))),
                Field('base_year','배출 기준연도','배출 기준연도 {0:g}년',kind='integer'),
                Field('application_year','정책 시행연도','시행연도 {0:g}년',kind='integer'),
                Field('application_start','정책 시행일','시행일 {0}',kind='string'))
    if route=='traffic_compliance':
        from clicomap.reporting.traffic_compliance import PHYSICAL, SCHEMES, WEEKS

        return (Field('region','대상 시도·시군구','{0}',kind='string'),
                Field('scheme','운행규제 방식','{0}',options=tuple(SCHEMES.items())),
                Field('rates','비교할 두 준수율','준수율 {0}',kind='string'),
                Field('restricted','제한 비중(%)','제한 비중 {0:g}%'),
                *(Field(key,label+'(%)',label+' {0:g}%') for key,label in PHYSICAL.items()),
                Field('start','시행 시작일','시작일 {0}',kind='string'),
                Field('days','달력 기간(일)','{0:g}일 동안',kind='integer'),
                Field('traffic_months','달력 기간(개월)','{0:g}개월 동안',kind='integer'),
                Field('traffic_week','시행 요일','{0}',options=tuple(WEEKS.items())),
                Field('year','CAPSS 배출 기준연도','배출 기준연도 {0:g}년',kind='integer'),
                Field('budget','공통 예산 한도(원)','예산 한도 {0:g}원',kind='integer'),
                Field('spend','대안별 공통 지출 가정(원)','공통 지출 가정 {0:g}원',kind='integer'))
    if route=='industrial_waste_heat':
        from clicomap.planning.industrial_waste_heat import BACKUP, COMPATIBLE, INPUTS, POLICIES, SAME_METER, SHARED

        return (
            Field('users','동시 사용처 수','사용처 {0}곳',kind='integer'),
            *(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}') for key,(label,unit,_,_) in INPUTS.items()),
            Field('shared','공통 증기 배관','{0}',options=(('yes',SHARED),)),
            Field('compatible','사용처별 온도·압력·공급시간','{0}',options=(('yes',COMPATIBLE),)),
            Field('backup','기존 LNG 보일러 전량 공급','{0}',options=(('yes',BACKUP),)),
            Field('same_meter','같은 계량 기간과 인도 경계','{0}',options=(('yes',SAME_METER),)),
            Field('policy','공급량이 부족할 때 배분','{0}',options=tuple((value,label) for label,value in POLICIES.items())),
        )
    if route=='waste_heat':
        from clicomap.planning.waste_heat import ANNUAL, INPUTS, SURPLUS, USABLE

        return (
            Field('start','평가 시작일 (YYYY-MM-DD)','평가 시작일 {0}',kind='string'),
            Field('end','평가 종료일 (YYYY-MM-DD)','평가 종료일 {0}',kind='string'),
            Field('closed_weekdays','정기휴관 요일','{0}',kind='string'),
            Field('dates_off','추가 휴관일','{0} 추가 휴관',kind='string'),
            Field('observations','날짜별 공급 가능 폐열 및 수영장 열수요','{0}',kind='string'),
            *(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}',kind='integer' if key=='life' else 'number')
              for key,(label,unit,_,_) in INPUTS.items()),
            Field('usable','수요 시간·온도와 공급열의 적합','{0}',options=(('yes',USABLE),)),
            Field('surplus','기존 발전·판매에 영향 없음','{0}',options=(('yes',SURPLUS),)),
            Field('repeat_annual','매년 같은 평가기간 반복','{0}',options=(('yes',ANNUAL),)),
        )
    if route=='waste_diversion':
        from clicomap.planning.waste_diversion import BILLING, COST_SCOPE, INPUTS, MATCHED, PLAN_ALL, SAME_SERVICE, SPECIES

        return (
            *(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}',
                    kind='integer' if unit in ('일','회') else 'number')
              for key,(label,unit,_,_) in INPUTS.items()),
            Field('species','비교할 공통 물질','{0}',options=tuple((name,name) for name in SPECIES)),
            Field('cost_scope','운송비 포함 여부','{0}',options=tuple((value,label) for label,value in COST_SCOPE.items())),
            Field('billing_basis','외부 위탁비 정산 물량','{0}',options=tuple((value,label) for label,value in BILLING.items())),
            Field('plan_all','계획량 전량 처리','{0}',options=(('yes',PLAN_ALL),)),
            Field('matched','계근과 처리 범위','{0}',options=(('yes',MATCHED),)),
            Field('same_service','관내 기준안의 동일 물량','{0}',options=(('yes',SAME_SERVICE),)),
        )
    if route=='maintenance_review':
        from clicomap.planning.maintenance_review import COHORT, EQUAL_SHARE, INPUTS, KEEP_FIXED, MATCHED, SAMPLING, SPECIES, SUPPORT

        mode = values.get('mode','dropout')
        cases = {'dropout':(COHORT,(
            Field('keep_fixed','이탈 후 고정비 계약','{0}',options=(('yes',KEEP_FIXED),)),
            Field('equal_share','활성 업체 분담 규칙','{0}',options=(('yes',EQUAL_SHARE),)))),
                 'sampling':(SAMPLING,(
                     Field('species','배출물질','{0}',options=tuple((item,item) for item in SPECIES)),
                     Field('matched','비교 기록 범위','{0}',options=(('yes',MATCHED),)))),
                 'access':(SUPPORT,())}
        fields,choices = cases[mode]
        return (*(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}',
                        kind='integer' if unit in ('곳','개월','곳·일') or unit.startswith('원') else 'number')
                  for key in fields for label,unit,_,_ in (INPUTS[key],)),*choices)
    if route=='furnace_trial':
        from clicomap.planning.furnace_trial import EXCLUSIONS, GRID_MODES, INPUTS, OFF_DAYS, SPECIES, WEEKDAYS

        def choices(key,label,items):
            return Field(key,label,'{0}',options=tuple((name,name) for name in items))

        return (
            Field('year','평가연도','평가연도 {0:g}년',kind='integer'),
            choices('weekdays','실제 시험 요일',WEEKDAYS),
            choices('interval','시험 반복 주기',('매주 시험','격주 시험')),
            Field('anchor','격주 기준 시험일','격주 기준일 {0}',kind='string'),
            Field('window','시험 시각(KST)','시험시간 {0}',kind='string'),
            choices('exclusion_scope','제외월 적용 범위',EXCLUSIONS),
            choices('off_action','시험 외 운전 방식',OFF_DAYS),
            choices('grid_mode','전력계수 해상도',GRID_MODES),
            choices('species','비교할 물질',SPECIES),
            *(Field(key,f'{label} ({unit})',f'{label} {{0:g}}{unit}') for key,(label,unit,_,_) in INPUTS.items() if key!='year'),
        )
    if route=='industrial_capture':
        from clicomap.planning.industrial_capture import INPUTS, MATCHED, MEASURE_KEYS, PROPORTIONAL, SAME, SPECIES

        measure = values.get('mode')=='measurement'
        keys = MEASURE_KEYS if measure else tuple(key for key in INPUTS if key not in MEASURE_KEYS)
        control = ((Field('matched','동일 계측 기준','{0}',options=(('yes',MATCHED),)),) if measure else
                   (Field('species','먼지 입경','{0}',options=tuple((value,value) for value in SPECIES)),
                    Field('mass_basis','대안 발생량의 기준','{0}',options=(('same',SAME),('proportional',PROPORTIONAL)))))
        return (*control,*(Field(key, f'{label} ({unit})', f'{label} {{0:g}}{unit}')
                           for key in keys for label,unit,_,_ in (INPUTS[key],)))
    if route=='vapor_recovery':
        from clicomap.planning.vapor_recovery import DESIGN, FIELDS, FINANCE, MEASURED, OUTAGE, PROPORTIONAL

        keys = DESIGN if values.get('mode')=='options' else OUTAGE + (FINANCE if values.get('finance') else ())
        return (
            *(Field(key, f'{FIELDS[key][0]} ({unit})', f'{FIELDS[key][0]} {{0:g}}{unit}',
                     kind='integer' if unit=='일' else 'number') for key in keys for unit in (FIELDS[key][1],)),
            *(() if values.get('mode')=='options' else (
                Field('fault_basis','고장일 VOC 발생량 기준','{0}',options=(('ratio',PROPORTIONAL),('site',MEASURED))),)),
        )
    if route=='burner_priority':
        fields = [Field('site_count','비교할 공장 수','공장 수 {0:g}곳',kind='integer'),
                  Field('budget','버너 교체 시비 한도(원)','시비 한도 {0:g}원',kind='integer'),
                  Field('priority','교체 기준','{0}',options=(('load','가동률이 높은 공장부터'),('count','교체 수량 최대'))),
                  Field('year','기준연도','기준연도 {0:g}년',kind='integer')]
        delay = values.get('mode')=='delay'
        if delay:
            from clicomap.planning.burner_schedule import INDIVIDUAL, UNIFORM

            fields = [fields[0],Field('schedule_start','효과 평가 시작일','평가 시작일 {0}',kind='string'),
                      Field('schedule_end','효과 평가 종료일','평가 종료일 {0}',kind='string'),
                      Field('schedule_delay_rule','공장별 지연 범위','{0}',options=(('uniform',UNIFORM),('individual',INDIVIDUAL))),
                      Field('schedule_delay_months','공통 지연 기간(개월)','지연 기간 {0:g}개월',kind='integer')]
        for index in range(1,values.get('site_count',0)+1):
            site = f'{index}번 공장'
            prefix = f'site_{index}_'
            if delay:
                fields.extend((Field(prefix+'scheduled',site+' 양쪽 교체 수량(기)',site+' 교체 {0:g}기',kind='integer'),
                               Field(prefix+'planned',site+' 예정 효과 시작일',site+' 예정 효과 시작일 {0}',kind='string'),
                               Field(prefix+'delayed',site+' 변경 효과 시작일',site+' 변경 효과 시작일 {0}',kind='string')))
            for key,label,unit in (('capacity','교체 가능 수량','기'),('cost','1기당 시비','원'),('load','평소 가동률','%')):
                if delay and key in ('capacity','cost'):
                    continue
                fields.append(Field(prefix+key,f'{site} {label}({unit})',f'{site} {label} {{0:g}}{unit}',
                                    kind='number' if key=='load' else 'integer'))
            for month in range(1,13):
                if (key:=prefix+f'm{month}') in values:
                    fields.append(Field(key,f'{site} {month}월 가동률(%)',f'{site} {month}월 가동률 {{0:g}}%'))
            for pollutant in values.get('pollutants',()):
                label = f'{site} 정격 {pollutant} 배출률 차이'
                fields.append(Field(prefix+'rate_'+pollutant,label+'(kg/h)',label+' {0:g}kg/h'))
        return tuple(fields)
    if route=='facility_ranking':
        from clicomap.reporting.facility_ranking import CHOICES, FACILITIES, LABELS, SAME, SAME_INTENSITY

        fields = [Field('basis','순위 기준','{0}',options=tuple(CHOICES.items())),
                  Field('pollutant','배출물질','배출물질 {0}',kind='string'),
                  Field('year','공통 기준연도','기준연도 {0}년',kind='integer')]
        for side,plant in FACILITIES.items():
            keys = ['annual','total','observed','rate' if side+'_rate' in values else 'mass','bounds','upper']
            if values.get('basis')=='intensity':
                keys.append('production')
            for key in keys:
                label,unit = LABELS[key]
                text = plant+' '+label
                fields.append(Field(f'{side}_{key}',f'{text} ({unit})',text+' {0}'+('' if key=='bounds' else unit),
                                    kind='string' if key=='bounds' else 'number'))
        button = SAME_INTENSITY if values.get('basis')=='intensity' else SAME
        return (*fields,Field('matched','같은 기준의 두 사업장','{0}',options=((button,button),)))
    if route=='stack_coverage':
        from clicomap.reporting.stack_coverage import LABELS, SAME, SIDES

        fields = []
        for side,period in SIDES.items():
            keys = ('total','observed','rate' if side+'_rate' in values else 'mass','bounds')
            for key in keys:
                label,unit = LABELS[key]
                text = period+' '+label
                fields.append(Field(f'{side}_{key}',f'{text} ({unit})',text+' {0}'+('' if key=='bounds' else unit),
                                    kind='string' if key=='bounds' else 'number'))
        return (*fields,Field('matched','같은 굴뚝·물질 기준 · 전후 각 1년','{0}',options=(('yes',SAME),)))
    if route=='voc_sensitivity':
        from clicomap.reporting.voc_sensitivity import DEVICES, DUST_CHOICE, GAS_CHOICE, LABELS

        keys = tuple(key for key in LABELS if values.get('device')!='dust' or key not in (
            'capture_pct','efficiency_pct','online_pct','alternative_efficiency'))
        device_options = (('dust',DUST_CHOICE),('gas',GAS_CHOICE),
                          *((key,DEVICES[key]) for key in ('carbon','thermal','rto','rco')))
        return (Field('device','장치 종류','{0}',options=device_options),
                *(Field(key,f'{LABELS[key][0]}({LABELS[key][1]})',LABELS[key][0]+' {0:g}'+LABELS[key][1]) for key in keys))
    if route=='road_distance_range':
        from clicomap.reporting.road_distance_range import LABELS
        from .road_distance_range_question import CHOICES

        split = {'work':('deadhead',), 'total':('share',)}.get(values.get('basis'),())
        keys = (*split,'day_cost','cost_rate','fixed','avoided','work_emit','travel_emit','days')
        return (Field('distance','하루 거리 (예: 30~60km)','하루 거리 {0}',kind='string'),
                Field('basis','거리 구분','{0}',options=tuple(CHOICES.items())),
                *(Field(key,f'{LABELS[key][0]}({LABELS[key][1]})',
                        LABELS[key][0]+' {0:g}'+LABELS[key][1],step=.00001 if LABELS[key][1]=='kg/km' else 1,
                        kind='integer' if key=='days' else 'number') for key in keys))
    if route=='shore_utilization':
        from clicomap.reporting.shore_utilization import COMMON, RATES
        from .shore_utilization_question import CHOICES

        choices = tuple(Field(key,label,'{0}',options=tuple(CHOICES[key].items()))
                        for key,label in (('perspective','비용 부담 주체'),('basis','투자비 포함 여부')))
        capital = ('capital','years','discount') if values.get('basis')=='investment' else ()
        rates = RATES.get(values.get('perspective'),{})
        labels = {**COMMON,**rates}
        return (*choices,*(Field(key,f'{labels[key][0]}({labels[key][1]})',
                  labels[key][0]+' {0:g}'+labels[key][1],kind='integer' if key in ('year','years') else 'number')
                  for key in ('energy',*rates,'fixed','year',*capital,'usage')))
    if route=='shore_cost_boundary':
        from clicomap.reporting.shore_cost_boundary import LABELS
        from .shore_cost_boundary_question import SAME

        fuel_keys = ('fuel_litres','fuel_rate') if {'fuel_litres','fuel_rate'}.intersection(values) else ('fuel_cost',)
        fees = ('ship_other','shore_other') if values.get('fee_scope')=='with_fees' else ()
        return (*(
            Field(key,f'{label}({unit})',label+' {0:g}'+unit,kind='integer' if key=='year' else 'number')
            for key in ('energy',*fuel_keys,'year','tariff',*fees) for label,unit in (LABELS[key],)
        ), Field('same_service','같은 선박·기간·공급 전력','{0}',options=(('yes',SAME),)))
    if route=='industry_provenance' and values.get('mode')=='industrial_load':
        from clicomap.reporting.industrial_load import LABELS

        return (Field('species','대상 물질','{0}',kind='string'),
                *(Field(key,f'{label}({unit})',label+' {0:g}'+unit,step=.1 if unit=='%' else 1)
                  for key,(label,unit) in LABELS.items()),
                Field('same_period','비교 기간의 길이','{0}',
                      options=(('yes','같은 길이의 기간으로 비교합니다.'),('no','비교 기간의 길이가 다릅니다.'))))
    if route=='exhaust_balance' and values.get('mode')=='relative':
        from .exhaust_balance_question import RATIO_LABELS

        aliases = {'flow_ratio':('유량','배기량'), 'concentration_ratio':('농도','배기 농도'),
                   'duration_ratio':('운전시간','가동기간')}
        return tuple(Field(key,label+'(배)',label+'은 기준의 {0:g}배',step=.01,aliases=aliases[key])
                     for key,label in RATIO_LABELS.items())
    if route=='stack_mass':
        from .stack_mass_question import OXYGEN_LABELS
        from .stack_measurements import FIELDS, UNITS, field_unit

        boundary = values.get('evaluation')=='hours_boundary'
        specs = []
        for side,period,role,short in (('before','교체 전','기준','전'),('after','교체 후','대안','후')):
            for quantity,(name,_,_,_) in FIELDS.items():
                if boundary and (side=='after' and quantity=='hours' or values.get('same_flow') and quantity=='flow'):
                    continue
                key = f'{side}_{quantity}'
                unit = field_unit(values,key)
                if key not in values and quantity in UNITS:
                    paired = f'{side}_'+('flow' if quantity=='concentration' else 'concentration')
                    peer = next((name for name in (paired,'before_concentration','after_concentration','before_flow','after_flow')
                                 if name in values),None)
                    if peer:
                        volume = field_unit(values,peer).split('/')[1 if peer.endswith('_concentration') else 0]
                        unit = 'mg/'+volume if quantity=='concentration' else volume+'/h'
                suffix = f" ({OXYGEN_LABELS[values[key+'_oxygen']]})" if key+'_oxygen' in values else ''
                specs.append(Field(key, f'{period} {name}({unit})',
                                   f'{period} {name}{suffix} {{0:g}}'+('시간' if quantity=='hours' else unit),
                                   aliases=(f'{role} {name}',f'{short} {name}',
                                            *((f'{period} 운전시간',f'{role} 운전시간') if quantity=='hours' else ())),
                                   unit_variants=UNITS.get(quantity,())))
        return tuple(specs)
    if route=='annual_activity':
        fields=(Field('daily_throughput_kg','가동일당 처리량(kg)','가동일당 처리량 {0:g}kg',aliases=('하루 처리량','일일 처리량')),
                Field('annual_operating_days','연간 실제 가동일수','연간 실제 가동일수 {0:g}일',kind='integer'))
        if values.get('manure_review'):
            fields += (Field('mass_basis','처리량의 질량 기준','처리량은 {0} 기준입니다',options=(('wet','습중량'),('dry','건조중량'))),
                       Field('moisture_pct','습중량 기준 수분함량(%)','습중량 기준 수분함량 {0:g}%',step=.1),
                       Field('alternative_days','대안 연간 실제 가동일수','대안 연간 실제 가동일수 {0:g}일',kind='integer'))
        if 'policy_duration_days' in values or 'policy_operating_days' in values:
            fields+= (Field('policy_duration_days','정책 시행기간(일)','정책 시행기간 {0:g}일',kind='integer'),
                      Field('policy_operating_days','시행기간 내 실제 가동일수','시행기간 내 실제 가동일수 {0:g}일',kind='integer'))
        return fields
    if route == 'shore_berth':
        from clicomap.assistant.shore_berth_question import CHOICES
        from clicomap.reporting.shore_berth import CAPACITY, COSTS, INTEGERS, LABELS, MEASURED_TIMES, MONEY, OPERATING, PERSPECTIVES, TIMES
        from clicomap.reporting.shore_seasonal import CONFIRM_METER, INTEGER, MODE_KEYS, SPECS

        intent = values.get('intent','delay')
        if intent in MODE_KEYS:
            scope = (Field('same_meter','검침 범위','{0}',options=(('confirmed',CONFIRM_METER),)),) if intent=='reconcile' else ()
            return (*scope,*(Field(key,f'{SPECS[key][0]}({SPECS[key][1]})',SPECS[key][0]+' {0:g}'+SPECS[key][1],
                                      kind='integer' if key in INTEGER else 'number') for key in MODE_KEYS[intent]))
        if intent=='usage':
            from clicomap.data_access.ulsan_shore_use import SITES

            return (Field('use_site','부두 집계 범위','{0}',options=tuple((site,site) for site in SITES)),
                    Field('use_year','공표 기준연도','{0:g}년',kind='integer'))
        if intent in ('cost','capacity'):
            keys = ('years','price_year',*(COSTS if intent=='cost' else CAPACITY))
            divisions = (Field('perspective','비용 주체','{0}',options=tuple(zip(PERSPECTIVES,CHOICES))),)
        else:
            keys = (*TIMES,*MEASURED_TIMES,*OPERATING) if intent=='delay' else (*TIMES,*OPERATING)
            divisions = ()
        return (*divisions,*(Field(key,f'{LABELS[key][0]}({LABELS[key][1]})',
                                LABELS[key][0]+' {0:g}'+('원' if key in MONEY else LABELS[key][1].split('/')[0]
                                                       if key not in ('ship_factor','grid_factor') else 'g/kWh'),
                                kind='integer' if key in INTEGERS else 'number',step=1 if key in INTEGERS or key in MONEY else .1)
                            for key in keys))
    if route == 'shore_load':
        demand = values.get('demand_mode')
        fleet = values.get('fleet_count')
        if 'aggregate_hours_pending' in values:
            return (Field('aggregate_time_role','합산한 시간의 구분','앞서 입력한 합계는 {0}입니다',
                          options=(('berth','전체 접안시간'),('connected','실제 육상전력 접속시간'))),)
        power_and_time = (
            Field('load','평균 부하(kW)','평균 부하 {0:g}kW'),
            Field('hours','접안 중 전력 사용시간(h)','접안 중 전력 사용시간 {0:g}시간') if demand else
            Field('hours','실제 접속시간(h)','실제 접속시간 {0:g}시간'),
            Field('load_basis','평균 부하의 기준','평균 부하는 {0}입니다', options=(('electric','선내 전기 부하'),('shaft','보조엔진 축출력'))),
            *([Field('efficiency','발전효율(%)','발전효율 {0:g}%')]
              if values.get('load_basis') != 'electric' or 'ship_reference_tier' in values else []),
        )
        connection = (Field('shore_hours','육상전력 접속시간(h)','육상전력 접속시간 {0:g}시간'),) if demand else ()
        if values.get('availability_review'):
            connection = (Field('possible_hours','접속 가능시간(h)','접속 가능시간 {0:g}시간'),)
        if fleet or values.get('fleet_aggregate'):
            times = {key: '척당' if values.get(key+'_fleet_scope')=='per_vessel' else '합계' for key in ('hours','shore_hours')}
            scope = '접안시간 가중 평균' if values.get('fleet_load_scope')=='weighted' else '척당 동일한'
            power_and_time = (
                *([Field('fleet_count','선박 수(척)','검토 선박 {0:g}척',kind='integer')] if fleet else []),
                Field('load',scope+' 전기부하(kW)',scope+' 전기부하 {0:g}kW'),
                Field('hours',f"접안 중 사용시간 {times['hours']}(h)",f"접안 중 사용시간 {times['hours']} {{0:g}}시간"),
            )
            connection = (Field('shore_hours',f"육상전력 접속시간 {times['shore_hours']}(h)",
                                f"육상전력 접속시간 {times['shore_hours']} {{0:g}}시간"),)
            if values.get('fleet_load_scope')=='weighted':
                connection += (Field('shore_load_kw','접속시간 가중 전기부하(kW)','접속시간 가중 평균 전기부하 {0:g}kW'),)
        if values.get('connection_basis')=='time_share' or values.get('same_connection_rate') and 'shore_hours' not in values:
            connection = (Field('connection_rate_pct','접안시간 대비 접속률(%)','접안시간 대비 접속률 {0:g}%',step=.1),*connection[1:])
        tariff = (Field('tariff_krw_kwh','전력량 단가(원/kWh)','전기 단가 {0:g}원/kWh',step=.1),) if values.get('scope_review') else ()
        if demand and not values.get('supply_review'):
            return (*power_and_time,*tariff)
        retained = Field('retained','보조엔진이 계속 공급할 전체 전기수요 비중(%)','전체 선내 전기수요의 {0:g}%는 보조엔진이 계속 공급합니다')
        if tariff and not values.get('emissions_requested'):
            return (*power_and_time,*connection,retained,*tariff)
        return (
            *power_and_time,
            *connection,
            retained,
            *tariff,
            Field('ship_nox','보조엔진 전기 생산 기준 NOx(g/kWh)','보조엔진 전기 생산 기준 NOx 계수 {0:g}g/kWh',step=.01,
                  aliases=('보조엔진 전기 생산 기준 NOx 계수','보조엔진 NOx 계수','선박 NOx 계수'),clear_replay='선내 전력수요와 NOx를 현재 조건으로 계산해줘.',
                  clear_related=('ship_nox_source_unit','ship_nox_source_value')),
            *([Field('ship_sulfur_pct','선박 연료 황함유량(질량%)','연료 황함유량 {0:g}%',step=.01)]
              if 'ship_reference_tier' in values else []),
            Field('grid_nox','육상전력 소비단 NOx(g/kWh)','소비단 전력 NOx 계수 {0:g}g/kWh',step=.01,
                  aliases=('소비단 NOx 계수','육상전력 NOx 계수','전력망 NOx 계수','전력 공급 NOx 계수'),
                  clear_replay='선내 전력수요와 NOx를 현재 조건으로 계산해줘.',
                  clear_related=('grid_nox_source_unit','grid_nox_source_value')),
        )
    if route == 'participation_cases':
        from .extraction_grounding import ALIASES

        return (Field('total','전체 대상 사업장 수(곳)','총 {0:g}곳입니다',kind='integer'),
                *(Field(key,label+' 참여 사업장 수(곳)',label+' {0:g}곳',kind='integer') for key,label in (
                    ('low','최악'),('mid','보통'),('high','최선'))),
                Field('species','물질','{0}',options=tuple((name,name) for name in ALIASES)),
                Field('target','연간 감축 목표(kg)','연간 {species} {0:g}kg 목표'),
                Field('per_site','사업장당 연간 감축량(kg/곳/년)','사업장 한 곳당 연간 {species} 감축량 {0:g}kg'))
    if route == 'transit_demand':
        from clicomap.planning.transit_demand import ACTIVITY_INPUTS, ALTERNATIVES, COST_INPUTS, SHIFT_INPUTS, emission_keys, trip_fields

        scope=(Field('region_name','공통 평가 지역','{0}',kind='string'),
               Field('years','평가 기간(년)','평가 기간은 {0:g}년입니다',kind='integer'),
               Field('budget_krw','제시 예산(원)','예산 {0:g}원',kind='integer',step=100_000,
                     clear_replay='승용차 대체 통행을 현재 조건으로 비교해줘.'))
        if values.get('transit_mode')=='shift':
            return (*scope, *(Field(key,f'{label}({unit})',label+' {0:g}'+unit,kind='integer' if key=='shift_trips' else 'number',
                                    step=1 if key=='shift_trips' else .01) for key,(label,unit) in SHIFT_INPUTS.items()),
                    Field('shift_car_share_range','전환 비중 범위(예: 30~60%)','나머지 중 승용차 전환 비중 {0}',kind='string'))
        if values.get('transit_mode')=='emission':
            from .extraction_grounding import ALIASES

            chosen=values.get('emission_alternative')
            derived = tuple(Field(f'emission_{key}_{part}',f'{label} · {name}({unit})',f'{label} {name} {{0:g}}{unit}',
                                  kind='integer' if part=='bus_runs' else 'number',step=1 if part=='bus_runs' else .001)
                            for key,label in ALTERNATIVES.items() if chosen in (None,key)
                            for part,(name,unit) in ACTIVITY_INPUTS.items())
            return (*scope, Field('emission_species','배출 검토 물질','검토 물질 {0}',options=tuple((name,name) for name in ALIASES)),
                    *(Field(key,f'{action} · {label}({unit})',f'{action} {label} {{0:g}}{unit}',step=.001)
                      for key,(action,label,unit) in emission_keys(values).items()),*derived)

        spending = tuple(Field(key,label+'(원)',label+' {0:g}원',kind='integer',step=100_000) for key,label in COST_INPUTS.items()
                         if key in values or '성남시' in values.get('region_name','') and 'budget_krw' in values
                         or any(other in values for other in COST_INPUTS))
        return (Field('years','평가 기간(년)','평가 기간은 {0:g}년입니다',kind='integer'),
                Field('budget_krw','제시 예산(원)','예산 {0:g}원',kind='integer',step=100_000,
                      clear_replay='승용차 대체 통행을 현재 조건으로 비교해줘.'),
                Field('time_split','통행 구분','{0}',options=(('split','시간대별로 비교'),('total','평가기간 합계로 비교'))),
                *(Field(key,f'{action} · {band}(건)',f'{action} {band} 승용차 대체 차량통행 {{0:g}}건',kind='integer')
                  for key,(action,band) in trip_fields(values.get('periods')).items()),*spending)
    if route == 'voc':
        from .voc_intake import VOLUME_FIELD, VOLUME_LABELS

        specs=[]
        if VOLUME_FIELD in values:
            specs.append(Field(VOLUME_FIELD,'함유량·사용량의 공통 부피 기준','함유량과 사용량 모두 {0} 기준',
                               options=tuple(VOLUME_LABELS.items())))
        replay='VOC 함유량과 공기방출량을 현재 조건으로 계산해줘.'
        for side,label in (('base','기준'),('policy','대안')):
            basis=values.get(side+'_content_basis',values.get('voc_basis'))
            content_unit='질량%' if basis=='mass' else 'g/L'
            expected_unit='kg' if basis=='mass' else 'L'
            quantity_unit=values.get(side+'_quantity_unit', values.get('quantity_unit',expected_unit))
            density_input = quantity_unit!=expected_unit or side+'_density' in values
            specs.extend((Field(side+'_quantity',f'{label} 사용량({quantity_unit})',f'{label} 사용량 {{0:g}}'+quantity_unit,
                                unit_variants=('L','kg') if density_input else ()),
                          Field(side+'_content',f'{label} 함유량({content_unit})',f'{label} 함유량 {{0:g}}'+content_unit,
                                unit_variants=('g/L','질량%')),
                          Field(side+'_airborne',f'{label} 공기배출분율(%)',f'{label} 공기배출분율 {{0:g}}%',
                                aliases=(f'{label} 배출분율',f'{label} 방출분율'),clear_replay=replay)))
            if density_input:
                specs.append(Field(side+'_density',f'{label} 제품 밀도(kg/L)',f'{label} 제품 밀도 {{0:g}}kg/L',
                                   step=.01,clear_replay=replay))
        return tuple(specs)
    if route in ('comparison', 'portfolio'):
        period = (Field('days','시행 일수','{0:g}일 동안',kind='integer') if route=='comparison' and values.get('group')!='long'
                  else Field('years','평가 연수','{0:g}년 동안',kind='integer'))
        fields = (Field('region','대상 시도·시군구','{0}',kind='string'), period,
                  Field('budget_krw','예산(원)','예산 {0:g}원',kind='integer',step=100_000))
        if route=='portfolio':
            from .target_basis import AVERAGE_FIELDS

            fields += tuple(Field(key,f'{species} 연평균 최소 감축량(t/년)',f'{species} 연평균 최소 {{0:g}}톤',step=.01)
                            for species,key in AVERAGE_FIELDS.items() if key in values)
        if route=='portfolio' and 'boiler_planned_quantity' in values:
            label,template = ('설치 완료 보일러 대수','보일러 설치 완료 {0:g}대') if (
                values.get('boiler_execution_stage')=='installed') else ('확인할 보일러 실행 대수','지원 적격 보일러 정확히 {0:g}대의 효과로 검토')
            fields += (Field('boiler_planned_quantity','당초 보일러 계획 대수','보일러 당초 계획 {0:g}대',kind='integer'),
                       Field('boiler_applicants','신청 가구 수','신청 가구 {0:g}가구',kind='integer'),
                       Field('boiler_quantity',label,template,kind='integer'))
        return fields
    return ()


def checklist(state, regions):
    """Return the fields of the active route with saved values and their status."""
    route, values = state.get('route'), state.get('fields') or {}
    fields = _profile(route,values)
    if not fields and (state.get('extraction') or {}).get('interpreter') in ('llm_rejected','local_fallback'):
        return [(Field('question','검토할 정책과 결과','{0}',kind='string'),None,'미입력')]
    initial = dict(values)
    if route == 'vehicle_funding' and 'place' in initial:
        initial['place'] = initial['place']['name']
    if route=='school_exposure':
        from clicomap.planning.school_exposure import INTERVALS, SERIES, breathing

        for key in initial.keys() & (SERIES.keys() | INTERVALS.keys()):
            initial[key]=', '.join(f'{value:g}' for value in initial[key])
        value,reference=breathing(values)
        if reference:
            initial['breath']=value
    if route=='community_air':
        for option,keys in (('same_window',('air','pen')),('same_cadr',('cadr',))):
            if values.get(option):
                initial[option]='적용'
                for key in keys:
                    if values.get(key+'_a') is not None:
                        initial.setdefault(key+'_b',values[key+'_a'])
    if route=='seasonal_heating':
        from clicomap.planning.seasonal_heating import GAS_HEAT, INCHEON_TARIFF, REGULATORY_NOX

        if values.get('hv_ref') and values.get('basis') in GAS_HEAT:
            initial.setdefault('heat_value',GAS_HEAT[values['basis']])
            initial.setdefault('gross_heat',GAS_HEAT['gross'])
        if values.get('price_ref'):
            initial.setdefault('price',INCHEON_TARIFF)
        if values.get('regulatory_ref'):
            initial.setdefault('old_ef',REGULATORY_NOX)
        if values.get('basis') in GAS_HEAT:
            initial['basis']='총발열량' if values['basis']=='gross' else '순발열량'
    if route=='building_hvac':
        from clicomap.planning.building_hvac import COOLING_REFERENCE
        from clicomap.data_access.lifecycle_references import DISCOUNT

        if values.get('discount_ref'):
            initial.setdefault('discount',DISCOUNT['percent'])
        if values.get('cooling_ref'):
            initial.setdefault('ground_cool',COOLING_REFERENCE)
    if route=='classroom_ventilation':
        for key in ('use_emission_ref','outside_hourly'):
            if values.get(key):
                initial[key]='적용'
    if route=='gas_connection':
        for key in ('same_pipe','same_homes','ordinance'):
            if values.get(key):
                initial[key]='적용'
        if values.get('gas_reference'):
            initial['use_gas_rate']='적용'
    if route=='wood_heating':
        if values.get('pellet_lhv_ref'):
            initial['pellet_lhv_ref']='적용'
        if 'pellet_model_ref' in values:
            initial['pellet_model_ref']='적용' if values['pellet_model_ref'] else '해제'
        if 'joint_experiment' in values:
            initial['joint_experiment']='적용' if values['joint_experiment'] else '해제'
        if values.get('wood_factor_ref') and values.get('pellet_factor_ref'):
            initial['experiment']='적용'
        if values.get('indoor_alt'):
            initial['indoor_alt']='펠릿' if values['indoor_alt']=='pellet' else '전기'
    if route=='boiler_rollout':
        from clicomap.reporting.boiler_rollout import PAYER
        from clicomap.reporting.shore_cost_boundary import format_value

        if 'payer' in initial:
            initial['payer']=PAYER[initial['payer']]
        if 'application_cases' in initial:
            initial['application_cases']=', '.join(format_value(rate)+'%' for rate in initial['application_cases'])
        for key in ('public_rate_cap','public_budget_reference'):
            if initial.get(key):
                initial[key]='적용'
        if values.get('effect_reference'):
            initial['apply_effect_reference']='적용'
    if route=='kerosene_heatpump':
        from clicomap.reporting.kerosene_heatpump import BASIS

        if 'basis' in initial:
            initial['basis']=BASIS[initial['basis']]
        for key in ('backup','regular_backup'):
            if key in initial:
                initial[key]='가동' if initial[key] else '미가동'
        for key in ('cold_reference','regular_reference','oil_reference'):
            if initial.get(key):
                initial[key]='적용'
        if initial.get('annual_confirmed'):
            initial['annual_confirmed']='포함'
        initial.update({f'grid_{year}':factor for year,factor in values.get('grid',{}).items()})
    if route=='home_retrofit':
        from clicomap.reporting.home_retrofit import BASIS

        for key in ('before','after','season'):
            if key in values:
                initial[key]=' ~ '.join(values[key])
        for key in ('before_empty','after_empty'):
            if key in values:
                initial[key]=', '.join(values[key]) or '없음'
        if 'basis' in values:
            initial['basis']=BASIS[values['basis']]
    if route=='tourist_shuttle':
        if peak:=values.get('peak'):
            initial['peak']=f'{peak[0]}~{peak[-1]}월'
        if values.get('matched'):
            initial['matched']='matched'
    if route=='bus_priority':
        from clicomap.planning.bus_priority import number

        for phase in ('before','after'):
            if bins:=values.get(phase+'_bins'):
                initial[phase+'_bins']=', '.join(f"{number(row['speed_kmh'])}km/h {number(100*row['vkt_share'])}%" for row in bins)
    if route=='commute_cycling' and values.get('mode')=='weather':
        initial.update(values.get('monthly',{}).get(values.get('active_month'),{}))
    if route=='commute_cycling' and 'operating_scope' in values:
        initial['operating_scope']='운영비 기준' if values['operating_scope'] else '전체 사업비 기준'
    if route=='parking_demand':
        if 'sites' in initial:
            initial['sites'] = ', '.join(initial['sites'])
        if 'window' in initial:
            start,end = initial['window']
            initial['window'] = start if start==end else f'{start} ~ {end}'
        if initial.get('matched'):
            initial['matched'] = '같은 시설·도로·요일·시간대로 맞췄습니다.'
        else:
            initial.pop('matched',None)
    if route=='policy_window' and values.get('place'):
        initial['region'] = values['place']['name']
    if route=='burner_priority':
        for key,value in values.items():
            if value=='lower_pending':
                initial.pop(key,None)
        if initial.get('schedule_delay_rule')=='pending':
            initial.pop('schedule_delay_rule')
    if route=='facility_ranking':
        for side in ('a','b'):
            key = side+'_bounds'
            if key in initial:
                initial[key]='~'.join(f'{value:g}' for value in initial[key])+'kg/h'
    if route=='stack_coverage':
        if initial.get('matched'):
            initial['matched']='yes'
        for side in ('before','after'):
            key = side+'_bounds'
            if key in initial:
                initial[key]='~'.join(f'{value:g}' for value in initial[key])+'kg/h'
    if route=='shore_cost_boundary' and initial.get('same_service') is True:
        initial['same_service']='yes'
    if route=='industry_provenance' and values.get('mode')=='industrial_load' and 'same_period' in initial:
        initial['same_period']='yes' if initial['same_period'] else 'no'
    if route == 'shore_load' and not values.get('demand_mode') and values.get('hours_basis') != 'actual':
        # The form accepts measured connection hours only.
        initial.pop('hours',None)
    if route == 'participation_cases':
        quantities = [initial[key] for key in ('target','per_site') if key in initial]
        if len({q['species'] for q in quantities})==1:
            initial['species']=quantities[0]['species']
        for key in ('target','per_site'):
            initial[key]=(initial.get(key) or {}).get('kg')
    if route == 'transit_demand' and 'periods' in initial:
        initial['time_split'] = 'split' if initial['periods'] else 'total'
    if route in ('comparison','portfolio'):
        initial['region'] = next((region['name'] for region in regions if region['code']==values.get('region')),None)
        if values.get('budget_million') is not None:
            initial['budget_krw'] = round(values['budget_million']*1_000_000)
        if route=='portfolio' and values.get('uptake_basis')=='needs_recheck':
            initial.pop('boiler_quantity',None)
    if route == 'voc' and values.get('quantity') is not None:
        for key in ('base_quantity','policy_quantity'):
            initial.setdefault(key,values['quantity'])
    if route=='voc' and initial.get('voc_volume_ref') in ('unconfirmed','mismatch'):
        initial.pop('voc_volume_ref')
    recheck=state.get('pending_recheck') or {}
    pending = set(recheck.get('keys',()))
    if route=='comparison':
        from .comparison_checks import as_prompt, open_checks, rate_names
        from .short_comparison import COST_LABELS, LABELS as CANDIDATE_LABELS

        checks=open_checks(recheck)
        rate_checks=[item for item in checks if item['kind']=='rate']
        for check in rate_checks:
            key=check['keys'][0]
            species,=rate_names([key])
            if check['context'].get('stage')=='value':
                field=f'comparison_rate_value_{key}'
                choices=as_prompt(check)['choices']
                owners=check['context']['owners']
                subject=f'{CANDIDATE_LABELS[owners[0]]} {species}' if len(owners)==1 else species
                if choices:
                    fields += (Field(field,f'{subject} 적용 비율',subject+'는 {0}로 해 주세요',
                                     options=tuple((choice,choice) for choice in choices)),)
                else:
                    fields += (Field(field,f'{subject} 적용 비율(%)',subject+'는 {0:g}%로 해 주세요',step=.1),)
                pending.add(field)
                continue
            if choices:=as_prompt(check)['choices']:
                field='comparison_rate_owner' if len(rate_checks)==1 else f'comparison_rate_owner_{key}'
                fields += (Field(field,f'{species} 감축률 적용 정책',species+'는 {0}에 적용해 주세요',
                                 options=tuple((choice,choice) for choice in choices)),)
                pending.add(field)
        for check in checks:
            if check['kind']!='cost':
                continue
            key=check['keys'][0]
            alias=key+'_krw'
            unit='원' if key.endswith('investment') else '원/일'
            label=COST_LABELS[key]
            fields += (Field(alias,f'{label}({unit})',label+' {0:g}'+unit,kind='integer',step=1000),)
            pending.add(alias)
            if values.get(key) is not None:
                initial[alias]=round(values[key]*1_000_000)
    if route=='industry_provenance' and values.get('mode')=='industrial_load':
        from clicomap.reporting.industrial_load import LABELS, PERIOD_NAMES

        fields += tuple(Field(key+'_period',label+' 집계 기간',label+' 집계 기간 {0}',options=tuple(PERIOD_NAMES.items()))
                        for key in ('mass_before','mass_after') if key+'_period' in pending or key+'_period' in initial
                        for label,_ in (LABELS[key],))
    pending.update(key for issue in state.get('input_questions',()) for key in issue['fields'])
    scope_draft = state.get('input_disambiguation') or {}
    if scope_draft.get('refinement')=='scope':
        pending.update(scope_draft['fields'])
    if 'budget_million' in pending:
        pending.add('budget_krw')
    references = {}
    if route=='portfolio' and values.get('quantity_mode')=='support_count_v1':
        from .report_attachment import support_amount_candidates

        matched_budget=support_amount_candidates(state.get('question'),values,keys=('budget_million',))
        if matched_budget:
            references['budget_krw']=f"첨부 PDF · {matched_budget[0]['page']}쪽"
    if route=='transit_demand' and values.get('transit_mode')=='emission':
        distances = (state.get('result') or {}).get('document',{}).get('distance_derivation',{})
        for action, parts in distances.items():
            for vehicle, data in parts.items():
                key=f'emission_{action}_{vehicle}_km'
                initial[key] = data['distance']
                if vehicle=='car':
                    references[key] = '계산값 · 전환 차량통행 × 건당 거리'
                else:
                    references[key] = '계산값 · 추가 운행 횟수 × 회당 거리' if data['count'] else '계산값 · 추가 운행 0회'
    optional = {spec.key:'선택 입력 · 주행 0km' for spec in fields
                if spec.key.startswith('emission_') and spec.key.endswith('_factor')
                and initial.get(spec.key.removesuffix('_factor')+'_km')==0}
    if route in ('waste_diversion','maintenance_review'):
        for key in (('plan_all','matched','same_service') if route=='waste_diversion' else ('keep_fixed','equal_share','matched')):
            if initial.get(key):
                initial[key] = 'yes'
            else:
                initial.pop(key,None)
    if route=='waste_diversion':
        optional.update({spec.key:'검토 목적 또는 계약 방식에 따라 입력' for spec in fields if spec.key not in pending})
    if route=='waste_heat':
        from clicomap.planning.waste_heat import BAEMI, OPEN, WEEK

        for key in ('usable','surplus','repeat_annual'):
            if initial.get(key):
                initial[key] = 'yes'
            else:
                initial.pop(key,None)
        if 'closed_weekdays' in values:
            days = ', '.join(WEEK[index] for index in values['closed_weekdays'])
            initial['closed_weekdays'] = (BAEMI if values.get('schedule_reference') else f'{days}에 휴관' if days else OPEN)
            if values.get('schedule_reference'):
                references['closed_weekdays'] = '아산시 공개 정기휴관 · 추가 휴관일 입력 가능'
        if values.get('dates_off'):
            initial['dates_off'] = ', '.join(values['dates_off'])
        if observed:=values.get('observations'):
            initial['observations'] = f'{len(observed)}일의 기록 입력됨'
            references['observations'] = '사용자 제공 날짜별 기록 · 원장 원본 미대조'
        else:
            initial.pop('observations',None)
        optional.update({spec.key:'검토 목적에 따라 입력' for spec in fields if spec.key not in pending})
    if route=='industrial_waste_heat':
        for key in ('shared','compatible','backup','same_meter'):
            if initial.get(key):
                initial[key]='yes'
            else:
                initial.pop(key,None)
        optional.update({spec.key:'검토 목적에 따라 입력' for spec in fields if spec.key not in pending})
        for name,label in (('eta','보일러 공통 효율'),('nox','보일러 공통 NOx 계수')):
            if name+'_common' in values:
                for site in 'ab'[:values.get('users',1)]:
                    key=name+'_'+site
                    if key not in values:
                        initial[key]=values[name+'_common']
                        references[key]='사용자가 확인한 '+label+'를 적용'
    if route=='maintenance_review':
        optional.update(unchecked_low='비점검 평균이 없을 때 쓰는 가정',unchecked_high='비점검 평균이 없을 때 쓰는 가정')
        if values.get('keep_fixed'):
            optional['fixed_after'] = '기존 고정비 유지 확인'
    if route=='furnace_trial':
        from clicomap.planning.furnace_trial import EXCLUSIONS, GRID_MODES, OFF_DAYS, WEEKDAYS
        from clicomap.reporting.furnace_trial import clock

        for key,items in (('weekdays',WEEKDAYS),('interval',{'매주 시험':1,'격주 시험':2}),
                          ('exclusion_scope',EXCLUSIONS),('off_action',OFF_DAYS),('grid_mode',GRID_MODES)):
            if key in values:
                initial[key] = next(label for label,value in items.items() if value==values[key])
        if 'window' in values:
            initial['window'] = clock(values['window']).removesuffix(' KST')
        optional.update(anchor='격주 시험일 때 사용',exclusion_scope='제외월이 있을 때 사용',
                        off_action='두 안의 시험일이 다를 때 사용',energy_day='일 전력량 직접 입력',
                        load_kw='시험시간 × 평균 전력으로 대체',uniform_factor='기간 공통 계수 선택 시 사용')
    if route=='industrial_capture':
        from clicomap.planning.industrial_capture import RATE_KEYS

        for key in RATE_KEYS:
            if evidence:=values.get('basis_'+key):
                references[key] = evidence
        if values.get('matched'):
            initial['matched'] = 'yes'
        optional['alt_filter'] = '선택 입력 · 집진기 교체안'
        if values.get('mass_basis'):
            optional['alt_g'] = '발생량 관계에 따라 계산'
        elif 'alt_g' in values:
            optional['mass_basis'] = '대안 발생량 직접 입력'
    if route=='vapor_recovery' and values.get('mode')=='outage':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        optional.update(activity_pct='선택 입력 · 직접 발생량으로 대체 가능', fault_basis='선택 입력 · 생산량으로 추정하는 경우')
        if 'proportional' in values:
            initial['fault_basis'] = 'ratio' if values['proportional'] else 'site'
        if work.get('fault_basis')=='생산량 비례 가정':
            initial['fault_g'] = work['fault_g']
            references['fault_g'] = '사용자 선택 가정 · 정상 발생량 × 생산량 비율'
        if values.get('fault_days')==0:
            optional.update(fault_g='고장일 0일 · 적용 없음',fault_eta='고장일 0일 · 적용 없음')
    if route in ('cooking_program','market_electrification','laundry_voc','cooking_ventilation','alley_policy','manure_storage','compost_control'):
        if (key:=(state.get('clarification') or {}).get('field')):
            pending.add(key)
        optional.update({spec.key:'선택 입력 · 검토 목적에 따라 사용' for spec in fields})
    if route=='solvent_balance':
        from clicomap.planning.solvent_balance import SIDES

        clarification = (state.get('clarification') or {}).get('field')
        for side in SIDES:
            prefix = side+'_'
            alternatives = ('fresh_kg','fresh_pct','fresh_l','fresh_g_l','waste_voc')
            if not values.get('activity_requested'):
                alternatives += ('jobs','per_job_g')
            if not values.get('reuse_requested'):
                alternatives += ('reuse_kg',)
            optional.update({prefix+key:'선택 입력 · 장부 또는 계산 방식에 따라 사용' for key in alternatives})
            if values.get(prefix+'stock_same'):
                optional.update({prefix+key:'사용자 조건 · 기초·기말 재고 동일' for key in ('opening','closing')})
            if values.get(prefix+'waste_kg')==0 or prefix+'waste_voc' in values:
                optional[prefix+'waste_pct']='선택 입력 · 폐용제 VOC 질량이 이미 확정됨'
        if clarification:
            pending.add(clarification)
    if route=='coating_oxidizer':
        from clicomap.planning.coating_references import applied

        for key,reference in applied(values).items():
            initial[key]=reference.percent
            references[key]='공개 기술자료 · 조건부 참고값'
        optional.update(growth_pct='선택 입력 · 변화가 없으면 같은 생산량',coverage_pct='선택 입력 · 확인한 생산 범위',
                        phase_output_share_pct='선택 입력 · 생략하면 월 생산량 일정',
                        oxidizer_CO2_g_m3='선택 입력 · 비교하실 물질의 연료 배출계수')
    if route=='carbon_replacement':
        from clicomap.planning.carbon_replacement import REFERENCE_WON

        if values.get('mode')=='cost':
            if 'months' not in initial:
                initial['months']=12
                references['months']='기본값 · 첫해'
            if values.get('cost_reference') and 'replacement' not in initial:
                initial['replacement']=REFERENCE_WON
                references['replacement']='공개 참고 · 김포 도장업체 회의록'
            optional.update(initial='선택 입력 · 설치 시 별도 결제',monthly='선택 입력 · 월 고정비까지 합산할 때')
        if values.get('mode')=='saturation':
            if not values.get('even_activity'):
                optional['days']='선택 입력 · 가동일로 기간 배분할 때'
            if values.get('even_activity'):
                optional['saturated_mass']='선택 입력 · 확인한 포화 기간 질량이 있을 때'
    if route=='printing_voc':
        from clicomap.planning.printing_voc import assess

        work=assess(values)
        for material,item in work['materials'].items():
            for side,row in item['raw'].items():
                prefix=f'{material}_{side}_'
                key=prefix+'quantity'
                if row['derived_delta'] is not None and key not in values:
                    initial[key]=row['quantity']
                    initial[key+'_unit']=row['unit']
                    references[key]='계산값 · 기준 사용량 + 입력한 증감량'
                if row['quantity'] is None or row['content'] is None or row['unit']==row['aligned_unit']:
                    optional[prefix+'density']='선택 입력 · 사용량과 함유량의 단위가 다를 때'
                if not values.get('request_air'):
                    optional[prefix+'airborne']='선택 입력 · 조건부 공기방출량을 계산할 때'
                if not values.get('request_observed'):
                    optional[prefix+'observed']='선택 입력 · 같은 기간·공정의 방출 실측량'
    if route=='school_exposure':
        if values.get('breath_reference') and 'breath' not in values:
            references['breath']='공개 참고 · 국내 아동 활동별 호흡률'
        if not values.get('exclude_vacation'):
            optional.update(occupied='선택 입력 · 생략하면 모든 입력 구간 재실',vacation='선택 입력 · 실제 방학·비재실 구간 번호')
    if route=='community_air':
        for option,keys in (('same_window',('air_b','pen_b')),('same_cadr',('cadr_b',))):
            if values.get(option):
                references.update({key:'사용자 조건 · A안과 동일' for key in keys if key not in values and key in initial})
        optional.update({key:'선택 입력 · 활동별 순간 발생을 비교할 때' for key in initial.keys()|{s.key for s in fields}
                         if key.startswith(('clean_','cook_'))})
        optional.update(threshold='선택 입력 · 초과 시간을 함께 계산할 때',days='선택 입력 · 동일 조건의 반복일을 합산할 때')
    if route=='seasonal_heating':
        if values.get('hv_ref'):
            references.update(heat_value='공개 참고 · 에너지법 환산기준',gross_heat='공개 참고 · LNG 총발열량')
        if values.get('price_ref'):
            references['price']='공개 참고 · 2025년 9월 인천 업무난방 요율'
        if values.get('regulatory_ref'):
            references['old_ef']='공개 참고 · 난방용 LNG 시설 분류계수'
        optional.update(ua='선택 입력 · 평균 난방부하가 없을 때',new_output='선택 입력 · 가용출력 제약을 비교할 때')
    if route=='building_hvac':
        if values.get('discount_ref'):
            references['discount']='공개 참고 · 예비타당성조사 수행 총괄지침'
        if values.get('cooling_ref'):
            references['ground_cool']='공개 참고 · 다른 도서관의 4일 냉방 관측을 적용한 가정'
        if values.get('mode')=='verify':
            optional.update({key:'선택 입력 · 현장 모델을 추가 대조할 때 사용' for key in initial.keys()|{'actual_ground','actual_air','heat','cool','ground_heat','ground_cool','air_heat','air_cool'}})
    if route=='classroom_ventilation':
        if values.get('outside_hourly'):
            references['outside_minutes']='공개 참고 · 에어코리아 시간별 해상도'
        optional.update(facilities='선택 입력 · 시설 수를 농도에 곱하지 않음',
                        outside_hourly='선택 입력 · 외기 원자료의 시간 해상도',
                        use_emission_ref='선택 입력 · 3–5세·30–39세 1.4met 시나리오',
                        children='CO₂ 발생률 대용을 고른 경우 입력',adults='CO₂ 발생률 대용을 고른 경우 입력')
    if route=='gas_connection':
        if rate:=values.get('gas_reference'):
            references['gas_price']=f"공개 참고 · {rate['effective_date']} 개별난방 사용량 단가"
        optional.update(connected_buildings='선택 입력 · 기존 연결은 신규 가구와 별도',
                        same_pipe='선택 입력 · 변경안 견적이 없고 공용 배관비가 그대로일 때',
                        same_homes='선택 입력 · 연료비의 비교 기준이 같은 가구일 때',
                        use_gas_rate='선택 입력 · 지역과 요금 적용일이 확인된 단가',
                        ordinance='선택 입력 · 제천의 조례 상한 시나리오')
        if values.get('same_pipe'):
            optional['revised_shared']='같은 배관비를 가정하면 생략 가능'
        if values.get('vacant')==0:
            optional['vacant_heat']='공실이 0가구인 경우 생략 가능'
    if route=='wood_heating':
        for key in ('wood_factor','pellet_factor','pellet_lhv'):
            if values.get(key+'_ref'):
                references[key]='공개 대용 · '+('주거용 품질 하한' if key=='pellet_lhv' else '국내 연소 실험')
        optional.update(experiment='선택 입력 · 국내 시험 설비를 대용',pellet_lhv_ref='선택 입력 · 수령 상태의 순발열량 품질 하한',
                        pellet_model_ref='선택 입력 · 모델별 공개 보급가와 총발열량 기준 효율',
                        joint_experiment='선택 입력 · PM10, CO, NO, SO₂, TVOC, NH₃, BC',
                        wood_grade='선택 입력 · 해당 KS 등급이 확인된 장작의 상한 시나리오',
                        wood_moisture_wet='순발열량이 없을 때 습량 기준으로 입력',
                        grid_factor='전력 공급 배출을 포함할 때 확인',pellet_capex='설치비 비교 시 확인',
                        electric_capex='설치비 비교 시 확인')
        if values.get('wood_lhv_ref'):
            references['wood_lhv']='계산값 · 습량 함수율과 공개 산식'
        if values.get('wood_moisture_wet_ref'):
            references['wood_moisture_wet']=f"공개 대용 · KS {values['wood_grade']} 등급 습량 상한"
        if values.get('pellet_capex_ref'):
            references['pellet_capex']='공개 참고 · K-2DE 등록 보급가'
        if values.get('pellet_model_ref') and {'pellet_lhv','pellet_eta'}<=values.keys():
            optional['pellet_hhv']='순발열량과 같은 기준 효율을 사용하는 경우 생략 가능'
        if 'wood_kg' in values:
            optional.update(base_hours='사용량을 가동시간으로 대신 추정할 때',feed='사용량을 가동시간으로 대신 추정할 때')
    if route=='boiler_rollout':
        optional['public_rate_cap']='선택 입력 · 2025년 대전시 공고'
        optional['public_budget_reference']='선택 입력 · 2025회계연도 대전 동구 사업비'
        if values.get('effect_requested'):
            optional['effect_end']='평가 개월 수로 지정할 수 있습니다.'
            optional['effect_months']='실제 종료일로 지정할 수 있습니다.'
            if values.get('effect_count_basis')=='reported':
                optional['effect_units']='다른 설치 규모를 가정할 때 입력'
        if values.get('public_rate_cap'):
            references['total_unit_krw']='공개 대용 · 2025년 대전시 보조금 상한'
        if values.get('public_budget_reference'):
            references['public_budget_krw']='공개 참고 · 대전 동구 2025회계연도 성과보고서'
        if reference:=values.get('effect_reference'):
            references['apply_effect_reference']='국내 시험 배출계수 · 전국 가스 이용 비중 대용'
            for key,value in (('effect_annual_gas',reference['boiler']['annual_reference_m3_assumption']),
                              ('effect_efficiency',reference['boiler']['reference_efficiency_assumption']*100)):
                if key not in values:
                    initial[key]=value
                    references[key]='동의한 대용 가정'
        if 'city_budget_krw' in values or 'city_unit_krw' in values:
            for key in ('public_budget_krw','total_unit_krw'):
                optional[key]='선택 입력 · 전체 재원 또는 가구 비용을 함께 볼 때'
        if 'public_budget_krw' in values or 'total_unit_krw' in values:
            for key in ('city_budget_krw','city_unit_krw'):
                optional[key]='선택 입력 · 시비 별도 검토'
    if route=='kerosene_heatpump':
        optional['cold_days']='선택 입력 · 난방시간과 별개'
        optional['oil_reference']='선택 입력 · 실내등유 황 0.001% 조건의 NOx'
        for slot in ('cold','regular'):
            optional[slot+'_reference']='선택 입력 · 출수 35℃에서 공개 기종을 대용으로 적용'
            if not values.get(slot+'_reference'):
                for suffix in ('temperature','water'):
                    optional[slot+'_'+suffix]='공개 기종 성능표를 선택할 때 필요'
        if values.get('oil_reference'):
            references['oil_factor']='공개 대용 · 저황 실내등유 난방시설'
        work=(state.get('result') or {}).get('document',{}).get('work',{})
        if 'regular' in work.get('segments',{}) and 'regular_backup' not in values:
            optional['regular_backup']='일반 난방 부하보다 히트펌프 출력이 작을 때 확인'
        for slot,row in work.get('performance',{}).items():
            for suffix in ('kw','cop'):
                key=f'{slot}_{suffix}'
                initial[key]=row[suffix]
                references[key]='공개 대용 · LG 해외 기종 성능표'
    if route=='home_retrofit':
        optional['delta']='선택 입력 · 실내온도 상승 민감도'
        if values.get('eta1_reference'):
            references['new_eta']='공개 대용 · 이용자가 선택한 1종 인증 하한'
    if route=='tourist_shuttle':
        optional['budget']='선택 입력 · 순지출 예산 제약'
        if values.get('public_season'):
            initial['peak']='2025년 공개 개장기간'
            references['peak']='공개 참고 적용 · 해운대구 2025년 개장 달력'
        if values.get('year_from_public'):
            references['year']='공개 참고 적용 · 선택한 개장 달력의 연도'
        if values.get('survey_basis'):
            references['car_share']='사용자가 적용한 자체 설문 조사값'
    if route=='bus_priority':
        for phase in ('before','after'):
            optional[phase+'_bins']='선택 입력 · 속도대별 VKT를 확보했을 때'
            if not values.get('mixed'):
                optional[phase+'_electric']='선택 입력 · 전기 버스가 있을 때'
            if values.get(phase+'_bins'):
                optional[phase+'_speed']='선택 입력 · 거리 비중으로 가중'
            if values.get(phase+'_diesel')==0:
                optional[phase+'_speed']='선택 입력 · 경유 버스 VKT 0km'
                optional[phase+'_factor']='선택 입력 · 경유 버스 VKT 0km'
            phase_result=(state.get('result') or {}).get('document',{}).get('work',{}).get('phases',{}).get(phase,{})
            if phase_result.get('factor_rows') and phase+'_factor' not in initial:
                optional[phase+'_factor']='편람 계산값 · '+number(phase_result['ef'])+'g/km'
    if route=='commute_cycling':
        work=(state.get('result') or {}).get('document',{}).get('work',{})
        if (active:=work.get('active')) and active['proxy'] and active['observed']:
            initial['workdays']=active['days']
            references['workdays']='대전 133 관측 · 월~금 근무 달력 대용'
            optional['wet_days']=f"관측 범위 · {active['wet'][0]}~{active['wet'][1]}일"
        if values.get('mode')=='compare':
            optional['bike_rentals']='선택 입력 · 타슈 운영비 대용을 쓸 때'
            if values.get('cost_reference') and work.get('comparison') and 'bike_cost' not in initial:
                cost=work['comparison'][1]['지출(원)']
                if cost is not None:
                    initial['bike_cost']=cost
                    references['bike_cost']='계산값 · 계획 이용 × 타슈 도시 평균 대용'
    if route=='parking_demand':
        if 'window' not in initial:
            optional['window'] = '선택 입력 · 공개 파일 수록 기간'
        if initial.get('distance')==0:
            optional['moving_factor'] = '선택 입력 · 추가 주행 0km'
            references['moving_factor'] = '보관 입력 · 이번 추가 주행 0km'
        if initial.get('idle')==0:
            optional['idle_factor'] = '선택 입력 · 추가 공회전 0분'
            references['idle_factor'] = '보관 입력 · 이번 추가 공회전 0분'
    if route=='shore_utilization':
        optional['usage']='선택 입력 · 해당 이용률의 예상 수지'
    if route=='transit_demand' and values.get('transit_mode') in ('shift','emission'):
        optional['budget_krw']='선택 입력 · 평가 맥락'
        if values['transit_mode']=='emission':
            from clicomap.planning.transit_demand import ALTERNATIVES

            for action in ALTERNATIVES:
                prefix=f'emission_{action}_'
                if prefix+'car_km' in values:
                    optional[prefix+'car_trip_km']='선택 입력 · 누적 거리 직접 입력'
                if prefix+'bus_km' in values:
                    optional[prefix+'bus_runs']='선택 입력 · 누적 거리 직접 입력'
                    optional[prefix+'bus_run_km']='선택 입력 · 누적 거리 직접 입력'
                elif values.get(prefix+'bus_runs')==0:
                    optional[prefix+'bus_run_km']='선택 입력 · 추가 운행 0회'
    if route=='exhaust_balance':
        optional.update(concentration_ratio='선택 입력 · 배출이 같아지는 경계는 계산 가능',
                        duration_ratio='선택 입력 · 시간당 배출률만 계산할 때')
    if 'shift_car_share_range' in initial:
        initial['shift_car_share_range']='~'.join(f'{value:g}' for value in initial['shift_car_share_range'])+'%'
        optional['shift_car_share']='선택 입력 · 단일 비중으로 계산'
    optional['shift_car_share_range']='선택 입력 · 범위를 알고 있을 때'
    if route=='coal_transfer':
        from clicomap.assistant.coal_transfer_question import FLAGS

        work = (state.get('result') or {}).get('document',{}).get('work',{})
        for key in FLAGS:
            if values.get(key) is True:
                initial[key] = 'confirmed'
        if work.get('public_applied'):
            initial['mass'] = work['mass']
            references['mass'] = '경계 일치를 확인한 보령 공개 장부'
        factors = work.get('factors',{})
        if factors.get('tail_reference'):
            initial['tail'] = factors['tail']
            references['tail'] = '국내 건설현장 25톤급 덤프트럭'
        if ref:=factors.get('ap42'):
            for key in ('moisture','silt'):
                if ref['ref_'+key]:
                    initial[key] = ref[key]
                    references[key] = '미국 석탄화력 인수탄 참고값'
    if route=='pump_replacement':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if str(values.get('period',''))[:4].isdigit() and '년' in values.get('period',''):
            initial['period'] = int(values['period'][:4])
        else:
            initial.pop('period',None)
        for key in ('same_duty','criteria_met','fresh_water','fixed_ap42','mobile_ap42','fixed_electric','mobile_electric'):
            if values.get(key):
                initial[key] = 'confirmed'
        for arm,row in work.get('rows',{}).items():
            if row['reference']:
                initial[arm+'_factor'] = row['rate']
                references[arm+'_factor'] = 'AP-42 · 무후처리 산업용 경유 · 정격과 적용 조건 확인'
        if values.get('fresh_water') and 'density' not in values:
            initial['density'] = 1000
            references['density'] = '물과 비슷한 밀도 가정'
    if route=='quarry_transport':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        for key in ('closed_loop','dry','same_silt','same_travel','full_ev','kict_tailpipe'):
            if values.get(key):
                initial[key] = 'confirmed'
            optional[key] = '선택 입력 · 적용 범위가 맞을 때'
        optional['public_passes'] = '선택 입력 · 외부 도로 비교용'
        dust = work.get('dust',{})
        if dust.get('silt_source'):
            initial['silt'] = dust['silts'][1]
            references['silt'] = '선택한 표본의 노면 미사 대용값'
        if work.get('direct_basis')=='distance' and work.get('tailpipe_reference'):
            initial['diesel_g_km'] = work['tailpipe_factor']
            references['diesel_g_km'] = 'KICT 25톤급 건설기계 계수'
    if route=='excavator_upgrade':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        for key in ('capss','capss_load','matched','price_only'):
            if values.get(key):
                initial[key] = 'confirmed'
            optional[key] = '선택 입력 · 적용 범위가 맞을 때'
        optional['grant'] = '선택 입력 · 규격에 해당할 때'
        if work.get('hours') is not None and 'hours' not in values:
            initial['hours'] = work['hours']
            references['hours'] = '봄철과 나머지 가동시간 합계'
        for side in ('old','new'):
            part = work.get(side,{})
            if part.get('load_reference'):
                initial[side+'_load'] = part['load']
                references[side+'_load'] = 'CAPSS 대표 부하율 대용값'
            if part.get('reference') and part.get('coefficient') is not None:
                initial[side+'_coefficient'] = part['coefficient']
                references[side+'_coefficient'] = 'CAPSS 출력·규제 단계·대상 물질 계수'
    if route=='forklift_priority':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        portfolio,activity = work.get('portfolio',{}),work.get('activity',{})
        for key in ('fuel_only','public_cost','uniform','same_duty','same_room','capss_load'):
            if values.get(key):
                initial[key] = 'confirmed'
            optional[key] = '선택 입력 · 조건이 맞을 때 적용'
        for key in ('indoor','outdoor'):
            if key not in values and portfolio.get('counts',{}).get(key) is not None:
                initial[key] = portfolio['counts'][key]
                references[key] = '전체에서 다른 구역의 대수 차감'
            if key+'_cost' not in values and portfolio.get('costs',{}).get(key) is not None:
                initial[key+'_cost'] = portfolio['costs'][key]
                references[key+'_cost'] = '선택한 공표 전동화 장치가격'
        if activity.get('reference') and 'shaft_factor' not in values:
            initial['shaft_factor'] = activity['factor']
            references['shaft_factor'] = 'CAPSS NOx 축일 참고값'
        if values.get('capss_load') and 'load' not in values and activity.get('load') is not None:
            initial['load'] = activity['load']
            references['load'] = 'CAPSS 건설장비 대표 부하율 대용값'
    if route=='sweeper_transition':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if isinstance(initial.get('demands'),list):
            initial['demands'] = ', '.join(f'{value:g}' for value in initial['demands'])
        if values.get('reference') and values.get('species')=='NOx':
            keys = {'travel':'travel_hour_coeff' if work.get('travel_by_hour') else 'travel_coeff','idle':'idle_coeff','work':'work_coeff'}
            for mode,key in keys.items():
                value = work.get('coefficients',{}).get(mode)
                if value is not None and key not in values:
                    initial[key] = value
                    references[key] = 'Caltrans PEMS 실도로 대용값'
    if route=='delivery_moto':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if values.get('view')=='direct':
            if values.get('electric') is True:
                initial['electric'] = 'confirmed'
            if values.get('pollutants'):
                initial['pollutants'] = ' · '.join(values['pollutants'])
            for row in work.get('direct_emissions',[]):
                if row['reference']:
                    initial[row['key']] = row['factor']
                    references[row['key']] = '휘발유 이륜차 CAPSS 대용값'
            for key in ('count','replacement_km','per_vehicle_km'):
                if key not in pending and key not in values:
                    optional[key] = '선택 입력 · 주행거리 기준에 맞을 때'
        for key in ('equal_grant','city_balance','aligned','included'):
            if values.get(key):
                initial[key] = 'confirmed'
            optional[key] = '선택 입력 · 확인한 조건만 적용'
        for key in ('grant_a','grant_b'):
            if work.get(key) is not None and key not in values:
                initial[key] = work[key]
                references[key] = ('같은 단가를 사용자 지정' if key=='grant_b' and values.get('equal_grant') else '대구시 1차 공고 상한 시나리오')
        if work.get('factor_reference'):
            initial['factor'] = work['factor']
            references['factor'] = '휘발유 이륜차 CAPSS 대용값'
        optional['capss'] = '선택 입력 · 차량군의 연식과 배기량이 맞을 때'
        optional['cap'] = '선택 입력 · 승인 보조금과 따로 표시'
    if route=='bus_lifecycle':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        for key in ('electric','grant_terms'):
            if values.get(key):
                initial[key] = 'confirmed'
            optional[key] = '선택 입력 · 확인한 경우만 적용'
        for key,value in work.get('factors',{}).items():
            if key not in values and value is not None:
                initial[key] = value
                references[key] = '전기버스 배기관 가정' if key=='new_replace' else 'CAPSS 차종·실적용연식 대용값'
        for key in ('replace','dpf'):
            rate = work.get('rates',{}).get(key)
            if key+'_rate' not in values and rate is not None:
                initial[key+'_rate'] = rate
                references[key+'_rate'] = '입력 주행거리와 배출계수로 계산'
        optional['speed'] = '선택 입력 · CAPSS 사용 시 필요'
        optional['capss_class'] = '선택 입력 · 차량군의 차종·실적용연식이 같을 때'
    if route=='school_bus_transition':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        for key,value in work.get('travel',{}).items():
            if value is not None:
                initial[key] = value
                if key not in values:
                    references[key] = '같은 해의 다른 주행거리 항목에서 계산'
                elif values.get('school_log'):
                    references[key] = '사용자가 학교 기록으로 명시한 거리'
        for key in work.get('computed',{}):
            initial[key] = work['factors'][key]
            references[key] = '선택한 CAPSS 식과 입력 평균차속'
        for key,row in work.get('arms',{}).items():
            if row['grant'] is not None and key+'_grant' not in values:
                initial[key+'_grant'] = row['grant']
                references[key+'_grant'] = row['grant_basis']
    if route=='freight_electrification':
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if work.get('reference_factor') is not None:
            initial['common_nox'] = work['reference_factor']
            references['common_nox'] = '공개 CAPSS 식과 사용자가 입력한 차속으로 산정'
            references['road_reference'] = '공개 참고 · 차종·연식별 CAPSS 계수'
        if work.get('power'):
            initial['grid'] = work['grid']
            references['grid'] = '공표 발전 원단위를 소비단으로 환산'
            references['grid_plant'] = '공표 발전 원단위 대용값'
            if 'delivery_loss' not in values:
                initial['delivery_loss'] = work['loss_pct']
                references['delivery_loss'] = '한국전력공사 공표 손실률'
    if route=='lez_window':
        from clicomap.reporting.lez_window import window_text

        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if values.get('place'): initial['place']=values['place']['name']
        for key in ('base','peak'):
            if windows:=values.get(key): initial[key]=window_text(windows)
        if values.get('site'):
            references['site'] = ('원문의 표·본문 불일치 · 직접 관측 필요' if work.get('survey_conflict') else '공개 교차로 조사 지점')
        if values.get('official'): references['base']='공개 참고 · 수원시 계절관리제 운영시간'
        if work.get('source')=='survey':
            for key,count in work['counts'].items():
                initial[key+'_count'] = count
                references[key+'_count'] = '공개 영상 관측의 해당 정각 구간 합계'
        if values.get('register'):
            initial['composition']='register'
            references['composition']='공개 등록자료 대용 · 2026년 10월'
            if values.get('exception') and 'biz' not in values and work.get('biz') is not None:
                initial['biz'] = 100*work['biz']
                references['biz'] = '공개 등록자료 대용 · 실제 통행 구성 가정'
    if route=='emergency_response':
        if values.get('place'): initial['place']=values['place']['name']
        initial.update(values.get('costs',{}))
        if values.get('window'): initial['window']=' ~ '.join(values['window'])
        if criterion:=values.get('criterion'):
            initial['criterion']=f'{criterion["threshold"]:g}㎍/㎥ '+('초과' if criterion['operator']=='gt' else '이상')
    if route=='school_idling':
        from clicomap.planning.school_idling import WAGE_RATES, number

        if values.get('place'):
            initial['place']=values['place']['name']
        for key in ('matched','fleet_basis'):
            if values.get(key):
                initial[key]='confirmed'
            else:
                initial.pop(key,None)
        if values['mode']=='plan' and values.get('crew_cap')==1:
            for key in ('rush_teams','all_day_teams'):
                if key not in initial:
                    initial[key]=1
                    references[key]='가정 · 한 팀을 각 안에 단독 배치'
        for key in ('nox','arrivals','saved_per_car'):
            optional[key]='선택 입력 · 절대 감축량 계산'
        optional['wage_reference']='선택 입력 · 생활임금으로 기본급 추정'
        optional['team_size']='선택 입력 · 팀당 인원과 생활임금으로 기본급 추정'
        if (year:=values.get('wage_reference')) in WAGE_RATES and 'hourly_cost' not in values:
            initial['wage_reference']=str(year)
            references['wage_reference']=f'공개 참고값 · {number(WAGE_RATES[year])}원/인·시간'
    if route=='carfree':
        from clicomap.planning.carfree import DAEHAKRO_HOURS, ROSTER
        from clicomap.reporting.carfree import clock

        if values.get('place'):
            initial['place']=values['place']['name']
        if values.get('reference') and 'pilot' not in initial:
            initial['pilot']=DAEHAKRO_HOURS
            references['pilot']='공개 참고값 · 2025-08-30 대학로 통제 공지'
        for key in ('pilot','sat','sun'):
            if key in initial:
                initial[key]='–'.join(map(clock,initial[key]))
        if 'sun_cap' in initial:
            initial['sun_cap']=clock(initial['sun_cap'])
        if initial.get('paired') is True:
            initial['paired']='confirmed'
        else:
            initial.pop('paired',None)
        for key in ROSTER.keys() & initial.keys():
            initial[key]=', '.join(initial[key]) or '없음'
        for key in ('budget','sun_cap','bus_runs','bus_before_ef','bus_after_ef','detours'):
            optional[key]='선택 입력 · 요청한 비교 범위에 적용'
    if route=='corridor_restriction':
        from clicomap.planning.corridor_restriction import active_days

        if values.get('place'):
            initial['place'] = values['place']['name']
        if dates:=active_days(values):
            initial['dates'] = ', '.join(dates)
            if 'first_workdays' in values:
                references['dates'] = '공개 달력 적용'
        if hours:=values.get('hours'):
            initial['hours'] = f'{hours[0]}시~{hours[1]}시'
        if values.get('same_detour'):
            initial['same_detour'] = 'yes'
        work = ((state.get('result') or {}).get('document') or {}).get('work') or {}
        if work.get('traffic_basis')=='historical':
            initial['traffic_total'] = work['traffic']
            references['traffic_total'] = '공개 교통량 대용값 · 2025년 1월'
        if work.get('traffic_basis')=='observed':
            initial['traffic_total'] = work['traffic']
            references['traffic_total'] = '일별 관측 입력 합계'
    if route=='flood_cleanup':
        from clicomap.planning.flood_cleanup import CLOCKS, MIN_HOURS
        from clicomap.reporting.flood_cleanup import clock

        for key in CLOCKS.keys() & initial.keys():
            initial[key]=clock(initial[key])
        if initial.get('matched'):
            initial['matched']='confirmed'
        else:
            initial.pop('matched',None)
        if values['mode']=='weekly' and 'min_hours' not in initial:
            initial['min_hours']=MIN_HOURS
            references['min_hours']='집계 기본값 · 하루 75%'
        for key,value in values.get('collected',{}).items():
            initial[f'collected.{key}']=value
        for key,values_day in values.get('daily',{}).items():
            initial.update({f'daily.{key}.{name}':value for name,value in values_day.items()})
        optional['week_start']='선택 입력 · 날짜가 있는 관측'
    if route=='road_link_review':
        from clicomap.planning.road_link_review import ALIGNMENT, CORRIDORS, DATE_FIELDS

        for key in ALIGNMENT.keys() & initial.keys():
            initial[key]='–'.join(f'{value:g}' for value in initial[key])+'m'
        for key in DATE_FIELDS.keys() & initial.keys():
            initial[key]=', '.join(initial[key])
        for flag in ('matched_mass','axis','ap42'):
            if initial.get(flag):
                initial[flag]='confirmed'
            else:
                initial.pop(flag,None)
        for side in CORRIDORS:
            key = side+'_clean_lanes'
            if values.get(side+'_all_lanes') and side+'_lanes' in initial:
                initial[key]=initial[side+'_lanes']
                references[key]='사용자 지정 전체 차로에서 채움'
            optional[side+'_mass']='선택 입력 · 같은 날짜 직접 감축이 있을 때'
        optional['species']='선택 입력 · 참고식 기본 표시 PM10'
    if route=='sweeping_trial':
        from clicomap.planning.sweeping_trial import WATER_PRICE_KRW_M3, uses_seoul_water_tariff

        if uses_seoul_water_tariff(values):
            initial['wash_price']=WATER_PRICE_KRW_M3
            references['wash_price']='공개 참고값 · 서울시 일반용 요율, 1m³/톤 환산'
        for flag in ('scope','matched'):
            if initial.get(flag):
                initial[flag]='confirmed'
            else:
                initial.pop(flag,None)
        for event,row in values.get('events',{}).items():
            initial.update({f'events.{event}.{key}':value for key,value in row.items()})
        for spec in fields:
            if spec.key.startswith('control_') or spec.key=='planned' or spec.key.endswith('_extra') and not values.get('net'):
                optional[spec.key]='선택 입력 · 해당 효과 또는 계획까지 비교할 때'
    if route=='sweeping_service':
        from clicomap.planning.sweeping_service import WINDOWS, assess
        from clicomap.reporting.construction_dust import clock

        for key in WINDOWS.keys() & initial.keys():
            initial[key]='~'.join(clock(minute) for minute in initial[key])
        if initial.get('matched'):
            initial['matched']='confirmed'
        else:
            initial.pop('matched',None)
        if 'both_legs' in initial and 'passes' in initial:
            references['passes']='왕복 횟수와 청소 방향에서 계산'
        if values['mode']=='verification':
            for side,mean in assess(values)['tire_means'].items():
                key = side+'_tire'
                if key not in values:
                    initial[key] = mean
                    references[key]='공개 한국환경공단 측정식으로 계산'
            for side in ('before','after'):
                for channel in ('left','right'):
                    optional[f'{side}_{channel}']='대체 입력 · 타이어 좌우 원시값으로 평균 계산'
        for key in ('school_rate','market_rate','fixed','unique_width','strips','collection','cleanup_km'):
            optional[key]='선택 입력 · 해당 비교에 사용할 때'
    if route=='recycled_aggregate':
        from .recycled_aggregate_question import FLAGS
        from clicomap.planning.recycled_aggregate import PROVENANCE, allowed

        for key in FLAGS:
            if values.get(key):
                initial[key]='confirmed'
            else:
                initial.pop(key,None)
        for key in PROVENANCE:
            if allowed(values,key) is None:
                initial.pop(key,None)
            elif key in values.get('observed',()):
                references[key]='사용자 제시 현장 결산·실측'
        if values.get('mode')=='coverage':
            for key in ('wind_days','moist_days','matched_days'):
                optional[key]='일별 자료가 있을 때 입력'
    if route=='playground_exposure':
        from clicomap.planning.playground_exposure import assess

        work = assess(values)
        for key in ('pair','same_dry','relocate'):
            if values.get(key):
                initial[key]='confirmed'
            else:
                initial.pop(key,None)
        if work['assumed'] and values.get('mode') != 'monitor':
            initial['dry_restriction']=work['dry_after']
            references['dry_restriction']='사용자 선택 가정 · 기준 건조일 농도 유지'
        for key in ('replacement','relocate','min_minutes','same_dry'):
            optional[key]='선택 입력 · 운영 및 비교 범위'
    if route=='earthwork_support':
        if values.get('ap42'):
            initial['ap42']='confirmed'
        else:
            initial.pop('ap42',None)
        if values.get('mode')=='support':
            optional['months']='선택 입력 · 달력 일정 표시용'
    if route=='construction_dust':
        from clicomap.planning.construction_dust import assess

        work=assess(values)
        if work['standard']:
            initial['months']=work['months']
            references['months']='공개 참고값 · CAPSS 편람 Ⅶ 표준 토공 기간'
        if values.get('mode') != 'mass':
            for spec in fields:
                optional.setdefault(spec.key,'선택 입력 · 현장 총배출 계산용')
    if route=='wheelwash':
        from .wheelwash_question import FLAGS
        from clicomap.planning.wheelwash import silt_reference

        if values.get('mode')=='road' and (value:=silt_reference(values)) is not None:
            initial['silt_sep']=value
            references['silt_sep']='공개 참고값 · CAPSS Ⅶ 표 12-3'
        for spec in fields:
            if spec.key in FLAGS:
                if values.get(spec.key):
                    initial[spec.key]='confirmed'
                else:
                    initial.pop(spec.key,None)
            if spec.key not in initial and spec.key not in pending:
                optional.setdefault(spec.key,'선택 입력 · 검토 범위에 따라 적용')
    if route=='port_ice_load':
        for spec in fields:
            if spec.key not in initial and spec.key not in pending:
                optional.setdefault(spec.key,'선택 입력 · 비교 범위에 따라 적용')
    if route=='port_truck_queue':
        from .port_truck_queue_question import CHOICES
        from clicomap.planning.port_truck_queue import PUBLIC_WAITS
        from clicomap.reporting.port_truck_queue import KNOWN

        if values.get('public_wait'):
            for key,value in zip(KNOWN,PUBLIC_WAITS,strict=True):
                if key not in initial:
                    initial[key] = value
                    references[key] = KNOWN[key]
        for spec in fields:
            if spec.key in CHOICES and values.get(spec.key):
                initial[spec.key] = 'confirmed'
            if spec.key not in initial and spec.key not in pending:
                optional.setdefault(spec.key,'선택 입력 · 비교 범위에 따라 적용')
    if route=='stockpile_control':
        from .stockpile_control_question import CHOICES
        from clicomap.planning.stockpile_control import prices
        from clicomap.reporting.stockpile_control import TARIFF_BASIS

        for key,value in prices(values).items():
            if value is not None and key not in initial:
                initial[key] = value
                references[key] = TARIFF_BASIS[key]
        if values.get('wet_target')==0 and 'wet_passes' in values and 'reduced_effect' not in initial:
            initial['reduced_effect'] = 0
            references['reduced_effect'] = '모델 적용 · 해당 기간 살수 0회'
        for spec in fields:
            if spec.key in CHOICES and values.get(spec.key):
                initial[spec.key] = 'confirmed'
            if spec.key not in initial and spec.key not in pending:
                optional.setdefault(spec.key,'선택 입력 · 비교 범위에 따라 적용')
        if 'scope_pending' in pending:
            initial.pop('scope_pending',None)
    if route=='shipyard_dust':
        from .shipyard_dust_question import CHOICES
        from clicomap.planning.shipyard_dust import SAND

        if values.get('sand') and 'gross_factor' not in values and values.get('species') in SAND:
            initial['gross_factor'] = SAND[values['species']]
            references['gross_factor'] = 'EPA 연강 모래 분사 · 선택한 공개 대용값'
        for spec in fields:
            if spec.key in CHOICES and values.get(spec.key):
                initial[spec.key] = 'confirmed'
            if spec.key not in initial and spec.key not in pending:
                optional.setdefault(spec.key,'선택 입력 · 검토 범위에 따라 적용')
    if route=='cargo_equipment':
        from clicomap.planning.cargo_equipment import LOAD_REFERENCE

        if values.get('load_proxy') and 'fork_load' not in values:
            initial['fork_load'] = LOAD_REFERENCE*100
            references['fork_load'] = 'EPA 경유 지게차 부하율 · 선택한 공개 대용값'
        work = ((state.get('result') or {}).get('document') or {}).get('work',{})
        if work.get('proxy') and work.get('base_energy') is not None and 'charger_kwh' not in values:
            initial['charger_kwh'] = work['base_energy']
            references['charger_kwh'] = '롱비치 실증과 입력한 작업일·충전효율로 환산'
        for spec in fields:
            if spec.key not in pending and spec.key not in initial:
                optional.setdefault(spec.key,'선택 입력 · 검토하는 계산 범위에 따라 적용')
    if route=='port_budget':
        from clicomap.planning.port_budget import PROFILES, PROJECTS

        if profile := PROFILES.get(values.get('profile')):
            initial['threshold'] = profile[1]
            references['threshold'] = profile[0]+' · 사용자 선택 대용값'
        work = ((state.get('result') or {}).get('document') or {}).get('work',{})
        if work.get('ship_factor_shaft') is not None:
            initial['ship_factor'] = work['ship_factor']
            references['ship_factor'] = 'EPA 공개계수 · 사용자 발전효율 환산'
        for key in PROJECTS:
            if key+'_private' in values:
                optional[key+'_pct'] = '금액으로 입력됨 · 비율로 바꿀 수 있음'
            elif key+'_pct' in values:
                optional[key+'_private'] = '비율로 입력됨 · 금액으로 바꿀 수 있음'
        for spec in fields:
            if spec.key not in pending and spec.key not in initial:
                optional.setdefault(spec.key,'선택 입력 · 비용 또는 계절별 조건')
    if route=='shore_priority':
        for key in initial:
            if key.endswith(('__actual','__night_actual','__hours')):
                references[key] = '사용자 제공 실적'
        optional.update({spec.key:'선택 입력 · 대안 계산 또는 비용 상세'
                         for spec in fields if spec.key not in pending and spec.key not in initial})
    if route == 'backup_power':
        from clicomap.reporting.backup_power import CHOICES, clock_range, factor_label
        from clicomap.scenarios.backup_power import FACTORS, NUMBERS
        from clicomap.scenarios.backup_power_logs import event_text

        for key in CHOICES.keys() & values.keys():
            initial[key] = CHOICES[key][0 if values[key] else 1]
        if 'uncontrolled' in values:
            initial['uncontrolled'] = '배기가스 후처리 없음' if values['uncontrolled'] else '배기가스 후처리 있음'
        if values.get('diesel'):
            initial['diesel'] = '경유 엔진'
        if values.get('profile'):
            initial['profile'] = '. '.join(f"정전 구간 {row['segment']}: "+', '.join(
                f"{row[key]:g}시간" if key=='hours' else f"{NUMBERS[key][0]} {row[key]:g}kW"
                for key in ('hours','load','pv') if key in row) for row in values['profile'])
        if values.get('hourly'):
            initial['hourly'] = '. '.join(f"시간대 {clock_range(row)}: 기준 경유 {row['before']:g}L, 대안 경유 {row['after']:g}L"
                                          for row in values['hourly'])
        if events:=values.get('events'):
            initial['events'] = '\n'.join(event_text(row) for row in events) if len(events)<=5 else f'{len(events)}건의 일지 입력됨'
        if 'event_year' in values:
            initial['event_year'] = int(values['event_year'])
        work = (state.get('result') or {}).get('document',{}).get('work',{})
        if baseline:=work.get('log',{}).get('baseline'):
            initial['test_before'] = baseline['fuel']
            references['test_before'] = f"{baseline['year']}년 전체 시험운전 · 사용자가 확인한 일지"
        for factor in (row for row in work.get('factors',{}).values() if row and row['reference']):
            key = FACTORS[factor['pollutant']]
            initial[key] = factor['g_per_l']
            references[key] = factor_label(factor)
            for input_key, factor_key, cap_key in (('sulfur_ppm','ppm','ppm_cap'),('density','density','density_cap')):
                if factor.get(cap_key):
                    initial[input_key] = factor[factor_key]
                    references[input_key] = '공개 품질기준 상한'
        optional.update({key:'선택 입력 · 현재 계산 범위에 적용하지 않음'
                         for key in NUMBERS.keys()|CHOICES.keys()|{'profile','hourly','events','event_year','pollutant','diesel','uncontrolled'}
                         if key not in pending and key not in initial})
    if route == 'rice_ammonia':
        from clicomap.reporting.rice_ammonia import REFERENCE_CHOICE

        if 'reference' in values:
            initial['reference'] = REFERENCE_CHOICE if values['reference'] else '실측만 사용'
        else:
            optional['reference'] = '선택 입력 · 현장 계수 대신 시험값 사용'
        doc = (state.get('result') or {}).get('document',{})
        for row in doc.get('work',{}).get('rows',[]):
            key = row['side']+'_factor'
            if row['source'] == '국내 시험 대용값':
                initial[key] = row['factor']
                references[key] = '국내 시험 대용값 · 시비량에 따라 다시 선택'
            elif row['rate'] == 0:
                optional[key] = '해당 없음 · 질소 시비 없음'
    if route=='coal_emissions':
        for key in ('same_period','stack_basis','same_total'):
            initial[key] = 'yes' if values.get(key) else None
        if values.get('intent')=='stack_history':
            from clicomap.reporting.power_stack_history import period_label

            for key in ('history_base','history_compare'):
                if key in values:
                    initial[key] = period_label(values[key])
                    references[key] = '사용자 선택 기간 · 한국남부발전 공표 원장 조회'
            if 'history_compare' not in pending:
                optional['history_compare'] = '선택 입력 · 같은 단위의 두 기간을 비교할 때'
            optional['history_rate'] = '선택 입력 · 한 기간을 가정의 기준으로 사용할 때'
        if values.get('intent')=='power_dispatch':
            from clicomap.planning.power_dispatch import month_label, months

            initial['dispatch_months'] = month_label(months(values)) or None
            initial['dispatch_basis'] = 'confirmed' if values.get('dispatch_basis') else None
            if values.get('dispatch_season')=='winter' and 'dispatch_months' not in values:
                references['dispatch_months'] = '기본 범위 · 겨울 12월~2월'
        if values.get('intent')=='power_replacement':
            initial['replacement_meter'] = 'confirmed' if values.get('replacement_meter') else None
            initial['replacement_demand'] = 'confirmed' if values.get('replacement_demand') else None
            doc = (state.get('result') or {}).get('document',{})
            ref = doc.get('replacement_reference',{})
            if ref:
                initial['replacement_proxy'] = ref['label']
                references['replacement_proxy'] = '공개 원장 · 사용자가 선택한 월평균 대용값'
                for species,factor in ref['factors'].items():
                    key = 'factor_'+species
                    if key not in values:
                        initial[key] = factor
                        references[key] = '공개 월평균 대용값 · '+ref['label']
            optional['replacement_proxy'] = '선택 입력 · 예: 서인천 복합 7CC 2025년 1월 원단위를 대용값으로 적용'
            for key in ('replacement_mw','replacement_hours'):
                if key not in pending:
                    optional[key] = '선택 입력 · 전력량을 모를 때 출력 × 합계 시간으로 환산'
        if values.get('intent')=='power_operation':
            if 'op_period' in values:
                initial['op_period'] = ' ~ '.join(values['op_period'])
            if values.get('op_dust_source'):
                references['op_dust_source'] = '공개 목측 · 홍성 177 · 인근 날짜 표시'
            optional['op_min_mw'] = '실행 검토에 필요 · 제한 후 출력과 대조'
            optional['op_unit'] = '선택 입력 · 호기별 운전 자료를 받은 경우'
    if route=='shore_berth':
        from clicomap.reporting.shore_berth import MEASURED_TIMES, TIMES

        if values.get('same_meter'):
            initial['same_meter'] = 'confirmed'
        if values.get('intent')=='seasonal':
            optional['evaluation_year']='선택 입력 · 같은 12개월의 설계 비교는 연도 없이도 가능'
        if 'berth_calls' not in pending:
            optional['berth_calls']='선택 입력 · 동일 선석의 연간 전체 접안'
        if 'eligible' not in pending:
            optional['eligible']='선택 입력 · 예산상 상한을 운영 범위에 맞춤'
        if values.get('intent')=='delay':
            for key in MEASURED_TIMES:
                if key in values:
                    references[key] = '사용자 제공 실제 시간'
                elif key not in pending:
                    optional[key] = '선택 입력 · 준비시간 시나리오 대신 회당 실제 연결시간 비교'
            if any(key in values for key in MEASURED_TIMES):
                for key in TIMES:
                    optional[key] = '시나리오용 · 현재 계산에는 실제 연결시간 적용'
    if route=='shore_load' and values.get('availability_review'):
        optional['possible_hours'] = '선택 입력 · 접속 가능한 범위'
        references['possible_hours'] = '사용자 입력 · 가능 범위'
    if route=='industrial_city':
        initial['city'] = values.get('city',{}).get('name')
        result = state.get('result') or {}
        reference = result.get('adapter_request',{}).get('reference',{}) if result.get('kind')=='industrial_city' else {}
        if reference.get('source') and 'year' not in initial:
            initial['year'] = reference['year']
            references['year'] = '모든 구 공통 CAPSS 공표값'
        optional['direct'] = '선택 입력 · 대상 비중과 추가 순감축률 대신 사용'
        optional['years'] = '선택 입력 · 기본은 연간'
    if route=='regional_traffic':
        areas = values.get('areas',())
        if areas:
            initial['regions'] = ' · '.join(area['name'] for area in areas)
        rates = values.get('solo_pct',{})
        if 'all' in rates and len(rates)==1:
            initial['activity'] = rates['all']
        for area in areas:
            code = area['code']
            value = rates.get(code,rates.get('all'))
            if value is not None:
                initial['activity_'+code] = value
        result = state.get('result') or {}
        reference = result.get('adapter_request',{}).get('reference',{}) if result.get('kind')=='regional_traffic' else {}
        if reference.get('source') and 'year' not in initial:
            initial['year'] = reference['year']
            references['year'] = '두 지역 공통 CAPSS 공표값'
        optional['start'] = '선택 입력 · 날짜 대신 연평균 사용 가능'
        optional['week'] = '선택 입력 · 기본은 모든 달력일'
    if route=='capss_basis':
        initial['region'] = values.get('region_name')
        if values.get('scopes'):
            initial['scopes'] = values['scopes'][0] if len(values['scopes'])==1 else 'both'
        result = state.get('result') or {}
        request = result.get('adapter_request',{}) if result.get('kind')=='capss_basis' else {}
        reference = request.get('reference',{})
        if reference.get('baseline'):
            initial['base_year'] = reference['year']
            references['base_year'] = '저장 계산의 공표 배출' if request.get('saved') else 'CAPSS 공표값'
        optional['application_year'] = '선택 입력 · 기준연도와의 차이를 계산'
        optional['application_start'] = '선택 입력 · 시행일과 공표일 순서를 확인'
    if route=='traffic_compliance':
        initial['region'] = values.get('region_name')
        if values.get('rates'):
            initial['rates'] = '와 '.join(f'{rate:g}%' for rate in values['rates'])
        if values.get('scheme')=='plate':
            initial['restricted'] = 50
            references['restricted'] = '공개 제도 설계 · 2부제 번호판 몫'
        reference = ((state.get('result') or {}).get('adapter_request') or {}).get('reference') or {}
        if 'year' not in initial and reference.get('baseline'):
            initial['year'] = reference['year']
            references['year'] = 'CAPSS 공표값 · 선택 지역에서 보유한 최신 연도'
        for key in ('budget','spend','traffic_months'):
            optional[key] = '선택 입력'
    if route=='voc_sensitivity':
        from clicomap.reporting.voc_sensitivity import effective, efficiency_reference

        initial = effective(values)
        if 'release_pct' in initial and 'release_pct' not in values:
            references['release_pct']='공개 산정법 · 전량 방출 가정'
        for key in ('alternative_content','alternative_efficiency'):
            optional[key]='선택 입력 · 실제 변경 대안이 있을 때'
        if efficiency := efficiency_reference(values):
            low,high = efficiency['bounds']
            optional['efficiency_pct']=f'선택 입력 · 공개 {low}~{high}% 범위로 비교 중'
    if route=='road_distance_range':
        from clicomap.reporting.road_distance_range import effective_fields

        initial = effective_fields(values)
        for key in ('distance','avoided','day_cost'):
            if key in initial and key not in values:
                references[key]='공개 참고값 · 출처 및 적용 범위 확인'
        if 'distance' in initial:
            initial['distance']='~'.join(dict.fromkeys(f'{value:g}' for value in initial['distance']))+'km'
        for key in ('fixed','days','work_emit','travel_emit'):
            optional[key]='선택 입력'
        if 'cost_rate' in initial:
            optional['day_cost']='대체 입력 · 일당을 사용하는 경우'
        if 'day_cost' in initial:
            optional['cost_rate']='대체 입력 · 거리 단가를 사용하는 경우'
    if route=='voc':
        from clicomap.data_access.voc_paint_references import PAINT_REFERENCES

        for key in ('base_content','policy_content'):
            if key not in initial and (paint:=PAINT_REFERENCES.get(initial.get(key+'_ref'))):
                initial[key]=paint['content_g_l']
                references[key]='공개 시험 참고값' if initial.get('voc_volume_ref')=='paint_test' else '공개 시험 참고값 · 부피 기준 확인 필요'
        document = (state.get('result') or {}).get('document', {})
        if reference := document.get('reference_snapshot', {}).get('airborne_reference'):
            for key in ('base_airborne', 'policy_airborne'):
                if key not in initial:
                    initial[key] = reference['airborne_pct']
                    references[key] = '공개 참고값 · 무방지 도장 가정'
    if route=='shore_load' and 'grid_reference' in values and 'grid_nox' not in initial:
        from .shore_load_question import _grid_factor

        initial['grid_nox'] = _grid_factor(values)
        references['grid_nox'] = '공개 발전 실적 대용값 · 소비단 환산'
    if route=='shore_load' and 'ship_reference_tier' in values and 'ship_nox' not in initial:
        from .shore_load_question import _ship_factor

        reference = _ship_factor(values)
        if reference is not None:
            initial['ship_nox'] = reference
            references['ship_nox'] = '공개 배출계수 대용값 · 축출력에서 전기 기준으로 환산'
    if route=='shore_load' and 'ship_sulfur_reference' in values:
        from clicomap.planning.shore_vessel_reference import SULFUR_CAP

        initial['ship_sulfur_pct'] = SULFUR_CAP['percent']
        references['ship_sulfur_pct'] = '공개 법정 상한 · 지정 해역의 연료 시나리오'
    if route=='policy_window' and 'days' not in values:
        from clicomap.reporting.policy_window import DEFAULT_DAYS

        initial['days'] = DEFAULT_DAYS
        references['days'] = '기본 비교 기간'
    if route=='annual_activity' and values.get('moisture_profile'):
        from clicomap.planning.manure_basis import MOISTURE

        initial['moisture_pct'] = MOISTURE[values['moisture_profile']]
        references['moisture_pct'] = '공개 돼지 슬러리 대용값'
    carried = state.get('carried_calendar',{})
    for key in ('region','start','days','traffic_week'):
        if key in initial and key in carried and values.get(key)==carried[key]:
            references[key] = '이전 대화에서 이어받은 조건'
    return [(spec, initial.get(spec.key), '재확인 필요' if spec.key in pending else
             optional.get(spec.key,'미입력') if initial.get(spec.key) is None else references.get(spec.key,'사용자 입력')) for spec in fields]


def to_question(rows, values):
    """Validate a partial edit, then project it into the existing local intake."""
    specs={spec.key:spec for spec,_,_ in rows}
    schema={'type':'object','additionalProperties':False,'properties':{key:spec.schema() for key,spec in specs.items()}}
    if not values or not _matches_schema(values,schema):
        raise ValueError('입력할 항목과 값의 형식을 확인해 주세요.')
    if 'time_split' in values and any(key.startswith('trip_') for key in values):
        raise ValueError('통행 구분을 먼저 적용한 뒤, 새 구분에 맞는 건수를 입력해 주세요.')
    if {'shift_car_share','shift_car_share_range'}<=values.keys():
        raise ValueError('전환 비중은 한 값이나 범위 중 하나로 알려주세요.')
    if 'shift_car_share_range' in values:
        from .transit_extension_intake import CAR_SHARE_RANGE, shift_items

        expression=specs['shift_car_share_range'].template.format(values['shift_car_share_range'].strip())
        if not CAR_SHARE_RANGE.fullmatch(expression):
            raise ValueError('전환 비중 범위를 30~60%처럼 알려주세요.')
        shift_items(expression)
    known={spec.key:old for spec,old,_ in rows}
    known.update(values)
    if (values.keys() & {'target','per_site'}) and 'species' in specs and not known.get('species'):
        raise ValueError('연간 수치를 적용할 물질을 선택해 주세요.')
    sends_species_with_amount = bool(specs.keys() & {'target','per_site'} and 'species' in specs)
    if 'species' in values and sends_species_with_amount:
        for key in ('target','per_site'):
            if known.get(key) is not None:
                values={**values,key:known[key]}
        if not values.keys() & {'target','per_site'}:
            raise ValueError('물질과 함께 적용할 연간 수치를 입력해 주세요.')
    parts=[]
    for key,spec in specs.items():
        if key not in values or (key=='species' and sends_species_with_amount):
            continue
        value=values[key]
        if isinstance(value,str) and not value.strip():
            raise ValueError(spec.label+'을 입력해 주세요.')
        if spec.options:
            value=dict(spec.options)[value]
        if type(value) in (int,float):
            value=format(Decimal(str(value)), 'f')
            if '.' in value:
                value=value.rstrip('0').rstrip('.')
        parts.append(spec.template.replace('{0:g}','{0}').format(value, species=known.get('species')))
    question='\n'.join(parts)
    if not question or len(question)>4000:
        raise ValueError('한 번에 적용할 변경 범위를 확인해 주세요.')
    return question
