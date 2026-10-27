"""Native-unit ledgers and explicitly conditional energy/emission comparisons.

Accounting changes are not causal estimates. Electricity meters measure delivered
electric energy, not engine shaft energy. Missing upstream emissions and complete
cost ledgers remain None, never zero or another project's costs.
"""
from copy import deepcopy
import math

VERSION='matched-cases-v1'


def _row(label,value,unit,formula,status='공개값 재계산'):
    if value is not None and (isinstance(value,bool) or not math.isfinite(value)):
        raise ValueError('계산값은 유한한 수치여야 합니다.')
    return dict(label=label,value=value,unit=unit,formula=formula,status=status)


def observed(case):
    method=case['method']; records=case['records']; out=[]
    if method=='company_ledger':
        base,after=records[-2:]
        for pollutant in ('NOx','SOx','total_dust'):
            label={'NOx':'NOx','SOx':'SOx','total_dust':'총먼지'}[pollutant]
            out.append(_row(label+' 보고 총량 감소',base[pollutant]-after[pollutant],'kg/연도 비교',
                f'{base["year"]} − {after["year"]}; 음수는 증가; 집진기 교체 인과효과 아님'))
        out.append(_row('회사 환경설비 투자 변화',after['company_capex_krw']-base['company_capex_krw'],'KRW/연도 비교','당사투자 2024 − 2023; 정부투자와 합산하지 않음'))
        out.append(_row('집진기·폐수처리장 합산 운영비 감소',base['combined_facility_opex_krw']-after['combined_facility_opex_krw'],'KRW/연도 비교','합산운영비 2023 − 2024; 교체 집진기 단독 절감비 아님'))
    elif method=='metered_heat':
        energy=sum(r['power_kwh'] for r in records); fuel=sum(r['diesel_l'] for r in records)
        out.extend([
            _row('표3 전력 합계',energy,'kWh/43일','일별 적산전력 합; 원문 kW 표기와 ×860 관계를 근거로 에너지로 해석'),
            _row('표3 경유 합계',fuel,'L/43일','일별 경유 소비량 합; 다른 구역군 비교'),
            _row('표 합계 − 본문 전력',energy-5852,'kWh','본문5852와 표 합계 차이; 자동 정정하지 않음'),
            _row('표 합계 − 본문 경유',fuel-4782.9,'L','본문4782.9와 표 합계 차이'),
            _row('완전히 같은 연속 일별 값',5,'일','11/25~29; 독립계량/대체 여부 미확인')])
    elif method=='metered_shore':
        for r in records:
            out.append(_row(str(r['year'])+' 평균 전기요금',r['electricity_krw']/r['shore_kwh'],'KRW/kWh',
                '표4 실제 보고 전기요금(천원×1000) / 공급전력; 연료 단가·단순 전력량요금과 구별'))
        out.append(_row('5년 육상전력 합계',sum(r['shore_kwh'] for r in records),'kWh/5년','연도별 합계; 연간값 아님'))
        out.append(_row('5년 전기요금 합계',sum(r['electricity_krw'] for r in records),'KRW/5년','표4 천원×1000; 원청구서 독립 검증 아님'))
    elif method=='bill_ledger':
        r=records[0]
        out.extend([
            _row('같은 농가 보고 난방비 감소',r['baseline_bill_krw']-r['policy_bill_krw'],'KRW/보고기간','1000만원 − 600만원; 보고기간 미공개'),
            _row('보고 난방비 감소율',100*(1-r['policy_bill_krw']/r['baseline_bill_krw']),'%비용','비용 기준40%; 연료량·PM 감축률 아님')])
    else: raise ValueError('지원하지 않는 추가 사례입니다.')
    return dict(rows=out,status='published_record_arithmetic',causal_effect_verified=False,
                npv_krw=None,cost_per_reduced_kg_krw=None,
                finance_reason='설비·기간·부담주체가 일치하는 완전 설치·운영 현금흐름 미확보',
                ambient_pm25_reduction=None,health_benefit_krw=None)


def _parameters(case,overrides):
    rows=deepcopy(case['parameters']); known={r['key'] for r in rows}
    if set(overrides)-known: raise ValueError('지원하지 않는 입력값입니다.')
    for r in rows:
        if r['key'] in overrides and overrides[r['key']]!=r['value']:
            r.update(value=overrides[r['key']],status='사용자 가정',source_id=None,note='사용자 변경값; 공개 실측·계수로 승격하지 않음')
        v=r['value']
        if v is None:continue
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:
            raise ValueError('입력값은 0 이상의 유한한 수치여야 합니다: '+r['label'])
        if r['key'] in ('generator_efficiency','berth_power','fuel_density') and v<=0:
            raise ValueError('효율·전력·밀도는 0보다 커야 합니다.')
        if r['key']=='generator_efficiency' and v>1: raise ValueError('발전기 효율은1 이하여야 합니다.')
    return rows,{r['key']:r['value'] for r in rows}


def conditional(case,*,confirmed=False,service_equivalent=False,overrides=None):
    if confirmed is not True: raise ValueError('대용값·가정과 평가 경계를 먼저 확인하세요.')
    rows,p=_parameters(case,overrides or {})
    out=[]; missing=[r['label'] for r in rows if r['value'] is None]
    method=case['method']; records=case['records']
    if method=='metered_heat' and service_equivalent is not True:
        return dict(status='not_calculated_service_unconfirmed',rows=[],parameters=rows,
                    missing=['경유 구역군과 HP 구역군의 동일 유효 난방서비스 가정 확인'],npv_krw=None)
    def add(label,value,unit,formula):out.append(_row(label,value,unit,formula,'대용값·가정 포함'))
    if method=='metered_shore':
        required=('generator_efficiency','nox_factor','berth_power','fuel_rate','fuel_density','sfoc')
        if all(p[k] is not None for k in required):
            for r in records:
                year=str(r['year']);e=r['shore_kwh']; eta=p['generator_efficiency']
                low_l=e/p['berth_power']*p['fuel_rate']
                rated_l=e/eta*p['sfoc']/1000/p['fuel_density']
                nox=e/eta*p['nox_factor']/1000
                add(year+' 저부하 일정 운전 반사실 연료량',low_l,'L/년','계량 kWh전기 / 시험 kW전기 × L/h; 연간 일정130kW 가정; 발전효율 중복 적용 없음')
                add(year+' 정격SFOC 전용 반사실 연료량',rated_l,'L/년','계량 kWh전기 / 축→전기효율 × 정격 g/kWh축 /1000 /kg/L; 정박저부하 실측 아님')
                add(year+' 저부하법 에너지비 절감',low_l*r['mgo_krw_l']-r['electricity_krw'],'KRW/년','저부하 반사실연료 × 같은해 MGO평균가격 − 실제 보고 전기요금; 전체O&M 아님')
                add(year+' 정격법 에너지비 절감',rated_l*r['mgo_krw_l']-r['electricity_krw'],'KRW/년','정격 반사실연료 × 같은해 MGO평균가격 − 실제 보고 전기요금; 전체O&M 아님')
                add(year+' 기술파일 전용 온사이트 NOx 대체량',nox,'kgNOx/년','계량 kWh전기 / 발전효율 × 시험 NOx g/kWh축 /1000; BunkerA 시험계수→MGO 부하 전용 가정')
                grid=None if p['grid_nox'] is None else e*p['grid_nox']
                add(year+' 전력 상류 포함 NOx 순대체량',None if grid is None else nox-grid,'kgNOx/년','온사이트대체량 − 소비전력×소비단 전력NOx계수; 미확보는0이 아님')
    elif method=='metered_heat':
        fuel=sum(r['diesel_l'] for r in records); energy=sum(r['power_kwh'] for r in records)
        if p['diesel_price'] is not None: add('경유 구역군 에너지비 추정',fuel*p['diesel_price'],'KRW/43일','표3 L × 기간평균단가; 고지서 아님')
        if p['electricity_price'] is not None: add('HP 구역군 전력량 요금 추정',energy*p['electricity_price'],'KRW/43일','표3 kWh × 대용 요금; 기본료·세금·기금·정비비 제외')
        if p['diesel_price'] is not None and p['electricity_price'] is not None:
            add('동일서비스 가정 에너지비 차이',fuel*p['diesel_price']-energy*p['electricity_price'],'KRW/43일','서로 다른 구역군을 동일 유효열 서비스로 가정한 비교; 실측 정책 절감 아님')
            add('본문 HP비용 − 전력량요금 재계산',5505000-energy*p['electricity_price'],'KRW/43일','본문 연구비용5505000과 비교; 누락기본료 등의 규모로 설명되는지 미확인')
        for key,label in [('nox','NOx'),('pm25','PM2.5')]:
            onsite=None if p['fuel_'+key] is None else fuel/1000*p['fuel_'+key]
            add('조건부 온사이트 '+label+' 대체량',onsite,'kg'+label+'/43일','경유 L/1000 × 분류별 kg/kL; 동일 서비스·HP onsite연소없음 가정; 현장 EF 아님')
            grid=None if p['grid_'+key] is None else energy*p['grid_'+key]
            add('전력 상류 포함 '+label+' 순대체량',None if onsite is None or grid is None else onsite-grid,'kg'+label+'/43일','온사이트대체량 − kWh × 소비단 계통계수; 도시 농도·건강효과 아님')
    elif method=='bill_ledger':
        for key,label in [('nox','NOx'),('pm25','PM2.5')]:
            value=None if any(p[k] is None for k in ('baseline_l','policy_l','fuel_'+key)) else (p['baseline_l']-p['policy_l'])/1000*p['fuel_'+key]
            add('동일기간 연료 차이 기반 '+label+' 감소',value,'kg'+label+'/보고기간','(설치전L − 설치후L) /1000 × 같은유종·기종 kg/kL; 연료·기간·서비스 일치 가정')
    elif method=='company_ledger':
        missing=['설비 단독의 동시 배출·비용 원장; 회사 총계로 나눠 원/kg를 만들지 않음']
    else: raise ValueError('지원하지 않는 추가 사례입니다.')
    return dict(status='conditional_partial' if missing else 'conditional_inputs_complete_not_observed',
                rows=out,parameters=rows,missing=missing,npv_krw=None,
                service_equivalent_assumed=service_equivalent if method=='metered_heat' else None,
                finance_reason='정산·유지관리·기간별 현금흐름 미확보: 에너지비 차이는 전체O&M·NPV가 아님',
                causal_effect_verified=False)


def report(case,versions,*,include_scenario=False,confirmed=False,service_equivalent=False,overrides=None):
    return dict(schema=1,kind='matched_policy_case',version=VERSION,case=deepcopy(case),
                record_calculation=observed(case),
                scenario=conditional(case,confirmed=confirmed,service_equivalent=service_equivalent,overrides=overrides) if include_scenario else None,
                source_versions=deepcopy(versions),
                interpretation='실적·연구 산정·개략비·대용값·가정을 구분. 같은 회사·주제의 자료여도 설비·기간 경계가 다르면 자동 합산하지 않음.')
