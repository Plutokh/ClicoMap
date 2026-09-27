"""Reader-facing interpretation of measured error, with the denominator visible."""
from html import escape

import pandas as pd

NAMES = {'available_annual_uniform': '가용 연간 배출량 균등배분',
         'available_recent_three': '가용 최근 3개월 배출률',
         'recent_daily_activity': '최근 30일 발전량 × 과거 배출원단위'}
PROVIDERS = {'west': '서부발전', 'kospo': '남부발전'}
AUDIT_NAMES = {'incomplete_daily_month': '누락·유효성 문제로 월 대조 제외',
               'matched_within_rounding': '1 MWh 이내 일치',
               'compatible_reported_precision': '표시 정밀도상 반올림 범위에서 양립',
               'monthly_reference_unusable': '월별 대조 자료 부족',
               'generation_disagreement': '합계 불일치·확인 필요'}


def _table(rows):
    if not rows:
        return '비교 가능한 자료가 없습니다.', '<p>비교 가능한 자료가 없습니다.</p>'
    data = pd.DataFrame(rows)
    # Keep markdown export independent of optional tabulate installation.
    clean = lambda v: str(v).replace('|', '/').replace('\n', ' ')
    lines = ['| ' + ' | '.join(map(clean, data.columns)) + ' |',
             '| ' + ' | '.join(['---']*len(data.columns)) + ' |']
    for row in data.itertuples(index=False, name=None):
        lines.append('| ' + ' | '.join(map(clean, row)) + ' |')
    return '\n'.join(lines), data.to_html(index=False, escape=True, border=0)


def accuracy_sections(summary, tables):
    md, html = [], []
    def section(title, text, rows=None):
        md.extend(['', '## '+title, '', text, ''])
        html.append('<section><h2>'+escape(title)+'</h2><p>'+escape(text)+'</p>')
        if rows is not None:
            m, h = _table(rows)
            md.append(m)
            html.append(h)
        html.append('</section>')

    rows = []
    for a in summary.get('current_accuracy', []):
        rows.append({'자료': PROVIDERS.get(a['dataset_id'], a['dataset_id']), '물질': a['pollutant'],
            '기간': a['first_month']+' ~ '+a['last_month'], '사업장': a['plant_count'],
            '호기': a['unit_count'], '호기·월': a['month_count'],
            'MAE(t/월)': f"{a['macro_plant_mae_t']:.3f}", 'WAPE(%)': f"{a['wape_pct']:.1f}",
            '±20% 이내 월(%)': f"{a['within_20pct_rate']:.1f}"})
    section('현재 어느 정도 맞는가: 기존 기본식',
        'MAE는 사업장에 같은 가중치를 준 월평균 절대오차입니다. WAPE는 전체 절대오차 합 ÷ 전체 관측량 합으로, '
        '작을수록 좋고 100%를 넘을 수 있습니다. ±20% 이내 월 비율은 관측값 대비 오차가 20% 이하인 호기·월 비율입니다. '
        '허용 기준의 예시이며 정책 의사결정에 충분하다고 승인한 기준은 아닙니다. 100−WAPE를 정확도로 표시하지 않습니다.', rows)

    activity = summary.get('activity_evaluation', {})
    if activity.get('enabled'):
        p = activity['protocol']
        section('새로 연결한 일별 가동량',
            f"태안 일별 발전량 {activity['daily_rows']:,}행을 연결했습니다. 호기·월 대조 {activity['unit_month_audits']}개, "
            f"예상 호기·날짜 중 누락 {activity['missing_daily_records']:,}개, 확인된 발전량 0 보고 {activity['reported_zero_days']:,}개입니다. "
            '누락 날짜를 0이나 정책 시행으로 바꾸지 않았습니다. 1 MWh 엄격 대조와 원문 표시 정밀도의 반올림 범위 내 양립 여부를 함께 기록합니다. '
            '표시 정밀도 판정은 최초 재현 후 수정했으며 실제 반올림 정의나 측정 동등성을 입증하지 않습니다. '
            '일별 배출량 관측은 없으므로 일별 감축 정확도는 계산하지 않습니다.',
            [{'대조 결과': AUDIT_NAMES.get(k, k), '호기·월 수': v} for k, v in activity['reconciliation_status_counts'].items()])
        rows = []
        scores = tables.get('rolling_scores', pd.DataFrame())
        if not scores.empty:
            subset = scores[(scores.phase == 'retrospective_test') &
                (scores.mass_delay_months == p['main_mass_delay_months']) &
                (scores.activity_delay_days == p['main_activity_delay_days'])]
            for a in subset.to_dict('records'):
                rows.append({'물질': a['pollutant'], '비교 방식': NAMES[a['model']],
                    'MAE(t/월)': f"{a['macro_plant_mae_t']:.3f}", 'WAPE(%)': f"{a['wape_pct']:.1f}",
                    '±20% 이내 월(%)': f"{a['within_20pct_rate']:.1f}",
                    '호기 수': a['unit_count'], '호기·월 수': a['month_count']})
        section('최근 가동량 반영: 같은 표본에서 비교',
            f"{p['test_year']}년을 결과 확인용으로 분리하고 이전 연도에서 후보를 선택했습니다. "
            f"주 조건은 배출량 추가 지연 {p['main_mass_delay_months']}개월, 발전량은 예측일 {p['main_activity_delay_days']}일 전까지입니다. "
            '매월 초 그달 총배출량을 예측하며, 세 방식 모두 같은 호기·월에서 평가했습니다. '
            '이 자료는 이전 연구에서 이미 본 과거자료입니다. 새 독립 검증이나 실제 공개 시점이 검증된 운영 성능은 아닙니다. '
            '위 기존 기본식 표와는 대상·기간·정보 시점이 다르므로 직접 비교하지 않습니다.', rows)
        rows = []
        for d in activity['decisions']:
            if 'candidate_mae_t' not in d:
                continue
            rows.append({'물질': d['pollutant'], '배출 추가 지연(월)': d['mass_delay_months'],
                '발전 자료 지연(일)': d['activity_delay_days'], '개발자료 선택': NAMES[d['selected_on_development']],
                '기준 MAE(t/월)': f"{d['baseline_mae_t']:.3f}", '선택 MAE(t/월)': f"{d['candidate_mae_t']:.3f}",
                '호기·월': d['month_count'], '주 조건': '예' if d['main_scenario'] else ''})
        section('자료가 늦게 들어오는 경우',
            '지연 조건마다 그때까지 이용 가능하다고 가정한 자료로만 계산했습니다. 조건별 결측 제외로 표본이 달라질 수 있어 '
            '지연 조건 간 우열을 직접 비교하지 않습니다. 모든 결과를 공개하고 결과가 좋은 지연 조건으로 주 조건을 바꾸지 않습니다.', rows)
        section('확보된 검증 수준과 다음 단계',
            '현재 확보한 것은 양수로 보고된 월별 배출량의 과거 예측 오차입니다. 새 가동량 비교는 태안 한 사업장에 한정됩니다. '
            '며칠 단위 가동제한의 회피 배출량, 지역 PM2.5 농도 저감, 경제적 효과의 예측 정확도는 아직 검증되지 않았습니다. '
            '일별 배출 질량과 실제 조치일·급전·정비 이력, 공개 시점, 미시행 비교 설비가 필요합니다. '
            '이번 후보와 정책 계수는 앱 기본값으로 자동 승격하지 않습니다.')
        md.extend(['', '`activity_reconciliation.csv`: 일별↔월별 대조. `rolling_predictions.csv`: 가용 시점과 예측·관측. '
            '`rolling_exclusions.csv`: 제외 사유. `rolling_scores.csv`: 모든 후보의 MAE·WAPE·오차 범위 비율. '
            '`activity_protocol_snapshot.json`: 비교 전 정한 설계.'])
    return '\n'.join(md), ''.join(html)
