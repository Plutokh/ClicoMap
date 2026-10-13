"""Comparable economic cards, using the displayed calculation snapshot only."""
from html import escape
from datetime import datetime, timedelta, timezone
import streamlit as st
from clicomap.planning.economics import compare_costs
from clicomap.planning.drafts import period_label, evaluation_window
from .planning_guidance import money_label
from .theme import palette
from clicomap.planning.ev_subsidies import GAP_FIELD, COMPARISON_NOTE, has_fiscal_cost, cost_label, notice


def card_values(calculation, plan):
    draft = calculation['input']
    welfare = next((r for r in calculation.get('impact', {}).get('welfare', [])
                    if r['plan'] == plan and r['case'] == 'central'), None)
    if welfare:
        return dict(cost=welfare['gross_cost_pv_million_krw'], health=welfare['health_benefit_pv_million_krw'],
                    savings=welfare['savings_pv_million_krw'],
                    benefit=welfare['health_benefit_pv_million_krw'] + welfare['savings_pv_million_krw'],
                    net=welfare.get(GAP_FIELD, welfare['net_benefit_pv_million_krw']))
    cost = next((r for r in compare_costs(draft, calculation) if r['plan'] == plan and r['complete']), None)
    if cost is None:
        return dict(cost=None, health=None, savings=None, benefit=None, net=None)
    if cost.get('activity'):
        return dict(cost=cost['gross_cost_pv'], health=None, savings=cost['savings_pv'], benefit=None, net=None)
    start, end = evaluation_window(draft)
    years = int(end[:4]) - int(start[:4]) + 1 if draft['project_kind'] == 'long_term' else 1
    discount = draft.get('decision_support', {}).get('economics', {}).get('discount_pct', 0) / 100
    factor = sum((1 + discount) ** -year for year in range(1, years + 1)) if draft['project_kind'] == 'long_term' else 1
    savings = cost['total_savings'] / years * factor
    return dict(cost=cost['present_cost'] + savings, health=None, savings=savings, benefit=None, net=None)


def render(calculation, names, *, stale=False):
    d = calculation['input']
    p = palette()
    timestamp = datetime.fromisoformat(calculation['calculated_at']).astimezone(timezone(timedelta(hours=9)))
    st.markdown(f'### {names.get(d["region"], d["region"])} · 정책 비교')
    st.caption(f'{period_label(d)} · 추가 대책 없는 기준 대비' if d['reference_mode'] == 'none' else f'{period_label(d)} · 예정 계획 대비')
    compound = 'compound_comparison' in d
    amount_note = '금액은 평가기간 합계 · 단기 할인 미적용' if d['project_kind'] == 'short_term' else '금액은 평가기간 합계 현재가치'
    st.caption(f'{"이전 계산" if stale else "계산 완료"} {timestamp:%Y-%m-%d %H:%M} · {amount_note}')
    if d['project_kind'] == 'short_term':
        with st.popover('표시 단위 선택'):
            outcome_view = st.radio('결과 표시 단위', ['금액과 물리 단위', '물리 단위 중심'],
                                    horizontal=True, key='pw_outcome_view')
        _render_short(calculation, money=outcome_view == '금액과 물리 단위')
        return
    outcome_view = st.radio('결과 표시 단위', ['금액과 물리 단위', '물리 단위 중심'],
                            horizontal=True, key='pw_outcome_view')
    activity = not compound and 'activity' in d.get('decision_support', {}).get('economics', {})
    cost_rows = compare_costs(d, calculation) if activity or compound else []
    fiscal = has_fiscal_cost(cost_rows)
    if activity:
        st.caption(notice(d['decision_support']['economics']['activity']))
    card_columns = 1 if compound else 3
    st.html(f'''<style>
    .cm-money-grid{{display:grid;grid-template-columns:repeat({card_columns},minmax(0,1fr));gap:14px;margin:12px 0 16px}}
    .cm-money-card{{background:{p['surface']};border:1px solid {p['border']};border-radius:16px;padding:22px;min-height:164px}}
    .cm-money-card.cm-net{{background:{p['badge_bg']};border-color:{p['badge_border']}}}
    .cm-money-label{{font-size:15px;font-weight:650;color:{p['text_muted']}}}
    .cm-money-value{{font-size:clamp(23px,2.6vw,36px);font-weight:750;line-height:1.35;margin:14px 0;color:{p['text']};overflow-wrap:anywhere}}
    .cm-money-note{{font-size:13px;color:{p['text_muted']};line-height:1.5}}
    @media(max-width:700px){{.cm-money-grid{{grid-template-columns:1fr}}.cm-money-card{{min-height:0;padding:18px}}}}
    </style>''')
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        values = card_values(calculation, plan)
        st.markdown(f'#### {plan}안')
        cards = [('정책 집행 비용', values['cost'], '초기 투자 + 운영비 + 중단손실', ''),
                 ('사회적 편익', values['benefit'], '건강편익 + 비건강 절감액', ''),
                 ('순편익', values['net'], '사회적 편익 − 정책 집행 비용', 'cm-net')]
        row = next((r for r in cost_rows if r['plan'] == plan), None)
        if fiscal:
            cost_note = ('차량·사업장 집행비 + 공통 운영비 · 기간 합계' if compound
                         else '전환 대수 × (국비 + 지방비)' if (row or {}).get('cost_perspective') == 'fiscal'
                         else '전기차 지원금 + 산업시설 비용' if (row or {}).get('cost_perspective') == 'mixed'
                         else '초기 투자 + 운영비 + 중단손실')
            if (row or {}).get('overrides'):
                cost_note += ' · 직접 입력액 반영'
            cards[0] = (cost_label(row), values['cost'], cost_note, '')
            cards[2] = ('편익 − 선택 비용', values['net'], '예산 검토용 참고 차액', 'cm-net')
        if compound:
            cards = cards[:1]
        local = next((r for r in calculation['records'] if r['region'] == d['region'] and r['plan'] == plan), {})
        reduction = local.get('reduction_tonnes')
        a, b, c = st.columns(3)
        a.metric(f'{d["pollutant"]} 배출 감축', '미산출' if reduction is None else f'{reduction:,.1f} t')
        health = [r['avoided_cases'] for r in calculation.get('impact', {}).get('health_totals', [])
                  if r['case'] == 'central' and r['plan'] == plan]
        if compound:
            ratio = (values['cost'] / reduction if values['cost'] is not None and reduction is not None and reduction > 0 else None)
            if outcome_view == '금액과 물리 단위':
                b.metric('NOx 1t당 집행비', '미산출' if ratio is None else f'{ratio:,.2f} 백만원/t')
            c.caption('농도 변화·건강효과·민간 손실·절감액은 이번 비교 범위 밖입니다.')
        else:
            b.metric('건강효과 · 회피건수', '미산출' if not health else f'{sum(health):,.3g} 건')
        if not compound and outcome_view == '금액과 물리 단위':
            c.metric('비건강 절감액', money_label(values['savings']))
        elif not compound:
            c.caption('건강효과는 연결된 평가 인구·건강 결과의 기준 가정 합계입니다. 미산출은 효과 0을 뜻하지 않습니다.')
        money_html = '<div class="cm-money-grid">' + ''.join(
            f'<section class="cm-money-card {css}" aria-label="{plan}안 {label}"><div class="cm-money-label">{label}</div>'
            f'<div class="cm-money-value">{escape(money_label(amount))}</div><div class="cm-money-note">{note}</div></section>'
            for label, amount, note, css in cards) + '</div>'
        if outcome_view == '금액과 물리 단위':
            st.html(money_html)
        if activity:
            from clicomap.reporting.activity_costs import breakdown_html
            row = next((r for r in cost_rows if r['plan'] == plan), None)
            with st.expander(f'{plan}안 비용 계산 근거 · 수량·단가·연도별 지출'):
                st.html(breakdown_html(d, [row] if row else []))
    st.caption('공공 집행비만 비교합니다. 민간 중단손실·절감액·건강편익은 별도 자료가 필요합니다.' if compound
               else COMPARISON_NOTE if fiscal else '사회적 편익은 현재 계산에 포함한 건강·절감 항목의 합계입니다. 순편익이 음수이면 포함된 편익보다 비용이 큽니다.')
    if d['project_kind'] == 'short_term':
        st.info('이번 복합 비교는 공공 집행비와 NOx 감축 질량을 함께 봅니다. 지역 PM2.5 농도 저감 효과는 검증되지 않았습니다.' if compound
                else '단기는 집행 비용과 절감액을 비교합니다. 연간 건강편익을 적용할 수 없어 사회적 편익·순편익은 미산출로 표시합니다.')
    else:
        st.caption('건강편익 범위: 65세 이상 뇌졸중 사망 감소. 농도 반응·시설 효율·비용 단가에는 참고 가정이 포함됩니다.')
        profile = d.get('assessment', {}).get('representative', {})
        if profile:
            source = profile.get('population_context', {})
            st.caption(f'반영 인구: 65세 이상 {profile["population"]:,.0f}명 · '
                       + (f'{source["reference_date"]} 주민등록 통계' if source.get('mode') == 'regional' else '직접 입력·가정')
                       + f' · {profile["price_year"]}년 가격')
        missing = [s['reason'] for s in calculation.get('impact', {}).get('stages', []) if s['status'] == 'missing']
        if missing:
            st.info('일부 편익 미산출 · ' + missing[-1])


def _render_short(calculation, *, money=True):
    d = calculation['input']
    plans = ('A', 'B') if d['b_enabled'] else ('A',)
    for column, plan in zip(st.columns(len(plans)), plans):
        with column, st.container(border=True):
            st.markdown(f'#### {plan}안 · 정책 {len(d["plans"][plan])}개')
            local = next((r for r in calculation['records'] if r['region'] == d['region'] and r['plan'] == plan), {})
            reduction = local.get('reduction_tonnes')
            st.metric(f'{d["pollutant"]} 배출 감축 · 기간 합계', '미산출' if reduction is None else f'{reduction:,.3f} t')
            if money:
                cost = card_values(calculation, plan)['cost']
                st.metric('정책 집행 비용', money_label(cost))
                if 'compound_comparison' in d:
                    ratio = cost / reduction if cost is not None and reduction is not None and reduction > 0 else None
                    st.metric('NOx 1t당 집행비', '미산출' if ratio is None else f'{ratio:,.2f} 백만원/t')
    st.caption('배출 감축량과 지역 PM2.5 농도 감소는 서로 다른 결과입니다. 비용과 감축량은 등록한 시행 규모·가정에 따른 비교값입니다.')
    if not calculation.get('acute_health_result'):
        st.info('단기 건강편익은 설정 화면의 «단기 건강편익 · 대표 가정 조정»에서 켤 수 있습니다.')
