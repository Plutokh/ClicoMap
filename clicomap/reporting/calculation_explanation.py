"""Readable material-to-result trace; distinguishes assumptions from validation."""
from html import escape
from clicomap.planning.drafts import evaluation_window
from clicomap.scenarios.policy_catalog import POLICY_CATALOG

ECONOMIC_NOTES = [
    '할인은 미래 금액을 현재가치로 비교하는 처리입니다. 회계상 감가상각은 자산 가치를 사용기간에 배분하는 처리로, 초기 투자 지출에 다시 더하지 않습니다.',
    '장기 직접 총액은 초기 투자를 시작 시점, 운영비·중단손실·절감액을 매년 말로 계산합니다. 실행량 방식은 도입 연도와 수량을 따릅니다. 단기는 기간 전체 합계에 일수 곱셈·할인을 적용하지 않습니다.',
    '잔존가치·자산 교체·세금 효과는 현재 자동 반영하지 않습니다. 할인율과 가격연도는 입력 근거를 확인하세요.',
    '비건강 절감액의 후보는 연료비·전력비 차액, 유지관리비 감소, 에너지·원료 절약입니다. 실제 차액과 적용 기간의 자료가 있어야 하며, 이미 단가에 포함한 금액이나 건강편익을 중복 계산하지 않습니다.',
]


def explanation_rows(calculation):
    d = calculation['input']
    if d.get('project_kind') not in ('long_term', 'short_term'):
        return []
    start, end = evaluation_window(d)
    road = calculation.get('road_analysis')
    assessment = d.get('assessment', {})
    scope = '선택 시군구의 도로이동 NOx' if road else f'등록한 정책의 배출부문 · {d["pollutant"]}'
    if 'emission_analysis' in calculation:
        scope = '선택 시군구의 CAPSS 9종 배출 원장 · 대표 물질 ' + d['pollutant']
    timing = '부문별 전체 연도 정규화 활동 가중치 · 평일/주말/공휴일/월별 입력' if 'emission_analysis' in calculation else '전체 연도 정규화 활동 가중치 · 평일/주말/공휴일/월별 입력' if road else '연간 배출량을 365/366일로 균등 배분'
    response = ('대표 농도 반응 계수 가정' if 'representative' in assessment else
                '현재 정책 입력에 연결한 외부 농도 모형' if assessment.get('response') else '지원하는 농도 반응 자료 없음')
    return [
        dict(stage='1. 비교 범위와 재료', detail=f'{d["region"]} · {start}~{end} · CAPSS {d["base_year"]}년 · {scope}'),
        dict(stage='2. 사용자가 바꾸는 정책', detail='대상 지역·실행 비율·대상 비중·제외 비중·준수율·주행 감소·시행일·운영시간. 목표 입력은 달성 가정을 뜻하며 실행 규모가 아닙니다.'),
        dict(stage='3. 시간과 활동', detail=timing + f' · 연 활동량 변화 {d["activity"]:g}% · 연 배출계수 변화 {d["factor"]:g}%'),
        dict(stage='4. 질량 계산과 비교', detail='일별 재고 × 활동/배출계수 경로 × 연간 일별 비중 × 정책 시행 조건 → 날짜별 질량을 합산. 감축량 = 기준 − 대안. A/B는 같은 공통 조건을 사용합니다.'),
        dict(stage='5. 농도·노출·건강', detail=response + ' → 지원 범위의 인구·역학계수. 단기에는 연간 건강함수를 적용하지 않습니다. 배출 t를 농도 µg/m³로 직접 바꾸지 않습니다.'),
        dict(stage='6. 돈과 결정 조건', detail='선택 비용·비건강 절감액·산출 가능한 건강편익을 구분. 예산·규제 제약과 비금전 효과는 별도로 검토합니다.'),
    ]


def explanation_html(calculation):
    rows = explanation_rows(calculation)
    if not rows:
        return ''
    d = calculation['input']
    rate = d.get('decision_support', {}).get('economics', {}).get('discount_pct', 0)
    policies = []
    multi = 'emission_analysis' in calculation
    labels = {(kind, effect): label for label, (kind, effect, _) in POLICY_CATALOG.items()}
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        if multi:
            continue  # Original scalar coverage is replaced by species evidence.
        for i, p in enumerate(d['plans'][plan], 1):
            label = labels.get((p['policy_type'], p.get('effect_mode', 'persistent')), p['policy_type'])
            policies.append(f'<tr><td>{plan} #{i}</td><td>{escape(label)}</td><td>{p["reduction_pct"]:g}%</td>'
                f'<td>{p.get("eligible_fraction", 1):.1%}</td><td>{p.get("compliance_fraction", 1):.1%}</td>'
                f'<td>{p.get("activity_reduction_fraction", 1):.1%}</td><td>{escape(p["start_date"])}~{escape(p["end_date"])}</td></tr>')
            dates = '전체 시행기간' if p.get('active_dates') is None else ', '.join(p['active_dates']) or '없음'
            detail = (f'제외 비중 {p.get("excluded_fraction", 0):.1%} · 시간대 활동 {p.get("time_activity_fraction", 1):.1%} · '
                f'적용 지연 {p.get("implementation_lag_months", 0)}개월 · 점진적 확대 {p.get("ramp_months", 0)}개월 · 시행일 {dates}')
            policies.append(f'<tr><td colspan="7">{escape(detail)}</td></tr>')
    return ('<style>.cm-explanation table{border-collapse:collapse;width:100%;margin:12px 0}'
        '.cm-explanation td,.cm-explanation th{border:1px solid #b5c6ce;padding:10px;text-align:left;vertical-align:top;overflow-wrap:anywhere}'
        '.cm-explanation th{background:rgba(110,150,160,.12)}.cm-explanation .cm-table-scroll{overflow-x:auto}</style>'
        '<section class="cm-explanation"><h2>이 결과가 나온 과정</h2><table><tr><th>단계</th><th>재료·처리·해석</th></tr>'
        + ''.join(f'<tr><th>{escape(r["stage"])}</th><td>{escape(r["detail"])}</td></tr>' for r in rows) + '</table>'
        + ('<div class="cm-table-scroll"><table><tr><th>안·대책</th><th>정책</th><th>입력 비율</th><th>대상 비중</th><th>준수율</th><th>활동 감소</th><th>시행기간</th></tr>' + ''.join(policies) + '</table></div>' if policies else '')
        + ('<p>대상 배출 비중·추가 제어 효율은 위의 정책별 물질 근거표를 사용합니다. 기존 조치 카드의 대상 비율·효율은 대체하며 다시 곱하지 않습니다.</p>' if multi else '')
        + f'<p>등록 할인율 {rate:g}% · PV = Σ 금액ₜ / (1 + 할인율)ᵗ. 단기는 할인 미적용입니다.</p>'
        + '<ul>' + ''.join(f'<li>{escape(v)}</li>' for v in ECONOMIC_NOTES) + '</ul>'
        + '<p>관측 기록은 과거 상황의 근거입니다. 정책 적용 후 결과의 독립 검증과는 다릅니다. 실제 오차는 지역·계절·물질·평가 목적에 맞는 보류 자료가 필요합니다.</p>'
        + '<p>자료·모델 버전: ' + escape(str(calculation['versions'])) + '</p></section>')
