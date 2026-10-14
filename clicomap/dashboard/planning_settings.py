"""Compact source summaries and explicit file download state."""
from .evidence_notes import caption as evidence_caption
from hashlib import sha256
import json
import streamlit as st
from clicomap.planning.drafts import new_draft
from clicomap.planning.representative import default_cost_profile
from .representative_inputs import defaults
from .planning_inputs import ASSUMPTION_FIELDS


def changed_count(draft):
    base = new_draft('emissions', draft['region'], draft['base_year'])
    count = sum(draft[field] != base[field] for field in ASSUMPTION_FIELDS)
    profile = draft.get('assessment', {}).get('representative')
    if profile:
        regional = profile.get('population_context', {}).get('mode') == 'regional'
        observed = profile.get('reference_pm25_context', {}).get('mode') == 'observed'
        count += sum(profile[k] != v for k, v in defaults().items() if isinstance(v, (int, float))
                     and k != 'version' and not (regional and k == 'population') and not (observed and k == 'reference_pm25'))
    costs = draft.get('decision_support', {}).get('economics', {})
    if costs.get('enabled'):
        count += costs['discount_pct'] != 0
        count += sum(v is not None for plan in costs['plans'].values() for v in plan.values())
        if 'representative' in costs:
            count += sum(costs['representative'][k] != v for k, v in default_cost_profile().items() if isinstance(v, (int, float)) and k != 'version')
        if 'activity' in costs:
            from clicomap.planning.activity_costs import default_profile, region_defaults
            from clicomap.data_access.population import population_context
            default = default_profile()
            p = costs['activity']
            if p['version'] == 2:
                from clicomap.planning.ev_subsidies import defaults as subsidy_defaults
                count += sum(p['ev_subsidy'][k] != v for k, v in subsidy_defaults().items())
            count += p['price_year'] != default['price_year']
            for group in ('ev', 'industry'):
                count += sum(p[group][k] != v for k, v in default[group].items())
            context = population_context(draft['region'])
            if context and draft['region'] in p['regions']:
                row, base_row = p['regions'][draft['region']], region_defaults(context['total'])
                count += sum(row[k] != base_row[k] for k in ('vehicles', 'sites'))
    return count


def render_summary(draft):
    if draft['workflow'] == 'research':
        return
    profile = draft.get('assessment', {}).get('representative')
    costs = draft.get('decision_support', {}).get('economics', {})
    lines = [f'**배출자료** CAPSS {draft["base_year"]}년 · {draft["pollutant"]}']
    if profile:
        applied = profile.get('population_context', {})
        from clicomap.data_access.population import population_context
        context = population_context(draft['region'])
        lines += [f'**평가 인구** 65세 이상 {profile["population"]:,.0f}명' + (' · 지역 통계' if applied.get('mode') == 'regional' else ' · 직접 입력/가정')]
        reference=profile.get('reference_pm25_context',{})
        if reference.get('mode')=='observed':
            lines += [f'**기준농도** {reference["year"]}년 실측 {profile["reference_pm25"]:.1f} µg/m³']
        if context:
            with st.expander('지역 인구·밀도 확인', expanded=False):
                st.metric('지역 총인구', f'{context["total"]:,}명')
                st.metric('인구 밀도', f'{context["density_per_km2"]:,.0f}명/km²')
                st.metric('65세 이상 인구', f'{context["age65"]:,}명')
                evidence_caption(f'{context["reference_date"]} 주민등록 인구 · 밀도는 앱 경계 면적 기준 근사치')
    else:
        lines.append('**농도·인구 자료** 외부 입력 사용' if 'assessment' in draft else '**농도·건강 평가** 사용 안 함')
    cost_label = '직접 입력액'
    if 'activity' in costs:
        cost_label = '차량 대수·설비 규모 × 단가'
        from clicomap.planning.ev_subsidies import uses_subsidy
        if uses_subsidy(costs['activity']):
            cost_label = '전기차: 국비 + 지방비 지원금 · 산업: 설비 규모 × 단가'
    if 'representative' in costs:
        cost_label = '참고 단가 + 직접 입력액' if any(v is not None for plan in costs.get('plans', {}).values() for v in plan.values()) else '참고 단가'
    compound = 'compound_comparison' in draft
    lines.append('**비용** ' + ('복합 공공 집행비 · 고정비＋일 운영비' if compound else cost_label if costs.get('enabled') else '사용 안 함'))
    evidence_caption('\n\n'.join('- '+line for line in lines))
    if costs.get('enabled') and 'activity' in costs and not compound:
        evidence_caption('비용 대상 차량 수는 인구비례 추정입니다. 산업 사업장 수·설비 단가는 예시이므로 세부 설정에서 실제 수량과 견적으로 수정할 수 있습니다.')
    if not compound and (profile or 'representative' in costs):
        evidence_caption('농도 반응·비용은 참고 가정입니다. 세부 설정에서 출처와 값을 확인·수정할 수 있습니다.')
    if draft['base_year'] == 2020:
        st.warning('2020년 CAPSS 보정본이 아직 연결되지 않았습니다. 계산 전 다른 기준연도를 선택해 주세요.')
    count = changed_count(draft)
    if count:
        evidence_caption(f'기본값에서 조정하거나 직접 입력한 수치 {count}개')
    with st.expander('현재 입력값의 근거·임의 가정 점검', expanded=False):
        import pandas as pd
        from clicomap.planning.parameter_audit import parameter_rows
        rows = parameter_rows(draft)
        frame = pd.DataFrame(rows)
        evidence_caption('연구 수치라도 지역·물질·기간·설비 조건이 맞아야 적용할 수 있습니다. 실증 근거가 없는 값은 그대로 표시하고 정책효과 정확도의 근거로 사용하지 않습니다.')
        st.dataframe(frame.rename(columns={'parameter':'입력','value':'현재값','unit':'단위',
            'evidence':'근거 구분','reference':'출처','applicability':'적용 조건·미확인 사항'}), hide_index=True, width='stretch')
        st.download_button('현재 입력 근거 목록 CSV',frame.to_csv(index=False).encode('utf-8-sig'),
            file_name='clicomap-parameter-evidence.csv',mime='text/csv',key='pw_parameter_audit_csv')


def mark_download(mode, signature):
    st.session_state.setdefault('planning_download_requests', {})[mode] = signature


def download_signature(payload):
    content = json.loads(payload) if payload else {}
    # Saving refreshes this metadata on every rerun, even with unchanged content.
    content.pop('saved_at', None)
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def render_save_status(mode, payload):
    signature = download_signature(payload)
    previous = st.session_state.get('planning_download_requests', {}).get(mode)
    if previous == signature:
        evidence_caption('현재 계획 파일의 내려받기를 요청했습니다. 다운로드 폴더에서 파일을 확인하세요.')
    elif previous:
        evidence_caption('마지막 내려받기 이후 내용이 바뀌었습니다. 현재 계획 파일을 다시 내려받으세요.')
    else:
        evidence_caption('이 세션에서 현재 계획 파일을 아직 내려받지 않았습니다.')
    return signature
