"""Match manure throughput and a process coefficient on the same mass basis."""

from math import isfinite


BASES = {'wet':'습중량', 'dry':'건조중량'}
REFERENCE = {
    'title':'국립축산과학원 · 가축분뇨 퇴비 및 액비화 관련기술',
    'url':'https://www.nias.go.kr/front/soboarddown.do?boardSeqNum=637&cmCode=M090814151125016&fileSeqNum=663',
    'locator':'3절 표 1 · 돈사에서 발생한 돼지 슬러리의 성장단계별 수분함량',
}
MOISTURE = {
    '자돈':95.5, '육성비육돈':93.9, '임신돈':95.4, '포유모돈':97.2,
}
METHOD_SOURCE = {
    'title':'USDA NRCS · Agricultural Waste Management Field Handbook',
    'url':'https://directives.nrcs.usda.gov/sites/default/files2/1720533082/Chapter%2004%20-%20Agricultural%20Waste%20Characteristics.pdf',
    'locator':'제4장 예 4–1 · 습중량 기준 수분과 총고형물',
}


def assess(fields, annual):
    """Compute only the reported mass basis. Days scenarios fix other conditions."""
    basis = fields.get('mass_basis')
    profile = fields.get('moisture_profile')
    moisture = fields.get('moisture_pct')
    factor = fields.get('nh3_factor')
    after = fields.get('alternative_days')
    if basis is not None and basis not in BASES:
        raise ValueError('반입 처리량의 습중량·건조중량 기준을 확인해 주세요.')
    if profile is not None:
        if profile not in MOISTURE or basis!='wet' or moisture is not None or fields.get('observed_only'):
            raise ValueError('국내 돼지 슬러리 수분 참고값은 같은 형태의 습중량 예비 시나리오에만 적용합니다.')
        moisture = MOISTURE[profile]
    if moisture is not None and (
        type(moisture) not in (int,float) or not isfinite(moisture) or not 0<=moisture<=100
    ):
        raise ValueError('습중량에 대한 수분함량을 0~100%로 알려주세요.')
    if factor is not None and (
        not isinstance(factor,dict) or set(factor)!={'basis','kg_per_tonne','kind'} or factor['basis'] not in BASES
        or factor['kind'] not in ('emission','reduction') or type(factor['kg_per_tonne']) not in (int,float)
        or not isfinite(factor['kg_per_tonne']) or not 0<=factor['kg_per_tonne']<=1000
    ):
        raise ValueError('NH₃ 배출·감축계수의 종류와 분모 및 단위를 확인해 주세요.')
    if after is not None and (type(after) is not int or not 0<=after<=366):
        raise ValueError('대안의 연간 실제 가동일을 0~366일의 정수로 알려주세요.')
    fraction = (100-moisture)/100 if moisture is not None else None
    if basis=='dry' and fraction==0:
        raise ValueError('수분함량 100%인 경우 양의 건조중량을 습중량으로 환산할 수 없습니다.')
    if annual is None:
        return None
    comparisons = [('기준',fields['annual_operating_days'],annual)]
    if after is not None:
        comparisons.append(('대안',after,fields['daily_throughput_kg']*after))
    rows = []
    for label,days,mass in comparisons:
        wet = mass if basis=='wet' else mass/fraction if basis=='dry' and fraction is not None else None
        dry = mass if basis=='dry' else mass*fraction if basis=='wet' and fraction is not None else None
        applicable = ({'wet':wet,'dry':dry}[factor['basis']] if factor else None)
        total = applicable/1000*factor['kg_per_tonne'] if applicable is not None else None
        rows.append(dict(label=label,days=days,activity_kg=mass,wet_kg=wet,dry_kg=dry,
                         applicable_kg=applicable,nh3_kg=total))
    return dict(rows=rows,moisture_pct=moisture,solids_fraction=fraction,
                day_ratio=(after/fields['annual_operating_days'] if after is not None and fields['annual_operating_days'] else None))
