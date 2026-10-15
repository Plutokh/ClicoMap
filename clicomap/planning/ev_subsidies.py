"""Versioned EV fiscal assumptions; v1 purchase-cost plans remain replayable."""
from copy import deepcopy

SOURCE = ('2024년 서울시 전기승용차 최대 지원액 예시: 국비 690만원 + 시비 150만원. '
          '지역·차종 평균이나 현재 지급액이 아니며 실제 지급 조건·예산 한도는 미반영. '
          '선택 지역과 차량 구성에 맞는 대당 평균 지원액으로 수정하세요. '
          'https://news.seoul.go.kr/env/archives/557374')
NOTICE = ('전기차는 전환 대수 × (국비 + 지방비 지원금)의 재정 지출을 계산합니다. '
          '차량 추가 구입비·민간 충전비·민간 운영비와 연료비 절감은 제외합니다. '
          '차량 수는 인구비례 추정이며 산업시설 수량·단가는 예시입니다.')
COMPARISON_NOTE = ('지원금은 정부에서 구매자에게 이전되는 지출입니다. '
                   '편익 − 선택 비용은 예산 검토용 참고 차액이며 사회적 순편익이나 정부 수익이 아닙니다. '
                   '산업시설이 포함되면 해당 설치·운영 비용을 함께 합산합니다. 사회적 B/C와 순위는 산출하지 않습니다.')
GAP_FIELD = 'benefit_minus_selected_cost_pv_million_krw'


def defaults():
    return dict(basis='subsidy', national=6.9, local=1.5, source=SOURCE)


def upgrade(profile):
    p = deepcopy(profile)
    p['version'] = 2
    p.setdefault('ev_subsidy', defaults())
    return p


def default_profile():
    from .activity_costs import default_profile as purchase_profile
    return upgrade(purchase_profile())


def uses_subsidy(profile):
    return profile.get('ev_subsidy', {}).get('basis') == 'subsidy'


def notice(profile):
    from .activity_costs import NOTICE as purchase_notice
    return NOTICE if uses_subsidy(profile) else purchase_notice


def has_fiscal_cost(rows):
    return any(row.get('cost_perspective') in ('fiscal', 'mixed') for row in rows)


def cost_label(row):
    if (row or {}).get('basis') == 'compound_public_execution':
        return '공공 집행비'
    return {'fiscal': '전기차 지원 예산', 'mixed': '선택 비용 합계'}.get(
        (row or {}).get('cost_perspective'), '정책 집행 비용')
