"""A compact result view for site-specific coating and fuel scenarios."""

import streamlit as st

from clicomap.planning.coating_oxidizer import SCENARIOS
from clicomap.reporting.coating_oxidizer import focus_for, shown, validate_result


def _table(rows, *, height='auto'):
    columns = [key for key in rows[0] if any(row[key] is not None for row in rows)]
    display = [{key: row[key] if isinstance(row[key], str) else shown(row[key]) for key in columns} for row in rows]
    st.dataframe(display, hide_index=True, width='stretch', height=height)


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    focus=focus_for(result)
    start = '가스·연료 배출' if focus=='fuel' else '첫해 VOC'
    fields = result['adapter_request']['fields']
    rows = {row['key']: row for row in result['document']['rows']}
    target_key = 'oxidizer' if fields.get('oxidizer_only') else 'both'
    name = SCENARIOS[target_key]
    target, phased = rows[target_key], rows.get('phased', {})
    highlights = []
    if target['voc_kg'] is not None:
        highlights.append(f"{name} VOC **{shown(target['voc_kg'])}kg**")
    if fields.get('oxidizer_only') and target['reduction_kg'] is not None:
        highlights.append(f"기준 대비 VOC 감축 **{shown(target['reduction_kg'])}kg**")
    if phased.get('voc_kg') is not None:
        highlights.append(f"도료를 먼저 바꾸면 **{shown(phased['voc_kg'])}kg**")
    if focus=='intensity' and target['grams_per_unit'] is not None:
        highlights.insert(0,f"{name} 제품당 VOC **{shown(target['grams_per_unit'])}g/개**")
    if focus=='fuel':
        fuel=[]
        if fields.get('oxidizer_only') and target['oxidizer_gas_m3'] is not None:
            highlights.append(f"장치 보조가스 **{shown(target['oxidizer_gas_m3'])}m³**")
        for species in ('CO2','NOx','CO'):
            data=target['emissions'][species]
            species_name='CO₂' if species=='CO2' else species
            if data['oxidizer'] is not None:
                fuel.append(f"장치 보조 {species_name} **{shown(data['oxidizer'])}kg**")
            if data['combined_delta'] is not None:
                fuel.append(f"건조 포함 {species_name} 순변화 **{shown(data['combined_delta'])}kg**")
            if fuel and not fields.get('oxidizer_only'):
                break
        highlights=fuel+highlights
    if highlights:
        st.markdown('첫해 · '+' · '.join(highlights))
    if fields.get('scope_requested'):
        st.caption('성분자료가 있는 도료의 범위입니다. 누락된 도료의 배출은 별도로 산정해야 합니다.')
    references = [row for row in result['inputs'] if row['basis'] == '공개 기술자료 · 조건부 참고값']
    if references:
        st.caption('공개 참고값 적용 · ' + ' · '.join(f"{row['label']} {row['value']}%" for row in references))
    voc, fuel, evidence = st.tabs(('첫해 VOC', '가스·연료 배출', '적용 범위·출처'), default=start)
    tables = result['tables']
    with voc:
        if any(row['voc_kg'] is not None for row in rows.values()):
            _table(tables['도입 대안의 첫해 VOC'])
        else:
            material = '기존 도료' if fields.get('oxidizer_only') else '기존·전환 도료'
            st.caption(f'VOC 비교에는 {material} 발생량, 포집률, 산화효율, 생산 중 가동률이 필요합니다.')
        if fields.get('intensity_requested') and 'reference_units' not in fields:
            st.caption('제품당 VOC에는 기준 연간 생산량이 필요합니다.')
    with fuel:
        if any(key.endswith('_gas_y') for key in fields):
            _table(tables['공정별 연료와 변화'])
        else:
            st.caption('기준·대안의 건조 가스와 신설 장치 보조가스를 알려주세요.')
        if '연료 배출의 물질별 변화' in tables:
            _table(tables['연료 배출의 물질별 변화'], height=210)
        elif any(key.endswith('_gas_y') for key in fields):
            st.caption('공정과 물질별 배출계수를 알려주시면 연료 배출의 변화도 비교합니다.')
        st.caption('변화가 양수이면 증가, 음수이면 감소입니다.')
    with evidence:
        for limit in result['limitations']:
            st.caption(limit)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"[{source['title']}]({source['url']})")
