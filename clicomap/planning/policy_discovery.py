"""Bounded, multi-policy discovery and missing-data plans. No numerical estimates."""
from copy import deepcopy
import re


def _normal(text):
    return re.sub(r'\s+', '',text).casefold()


def discover(text, catalog):
    if not isinstance(text,str) or len(text)>4000:
        raise ValueError('정책 검색어는 4,000자 이내여야 합니다.')
    query=_normal(text)
    if not query:
        return []
    return [deepcopy(row) for row in catalog['entries']
            if any(_normal(alias) in query for alias in row['aliases'])]


def research_plan(text, entries, catalog):
    if not isinstance(text,str) or not text.strip() or len(text)>4000:
        raise ValueError('정책 설명을 1~4,000자로 입력하세요.')
    allowed={r['id']:r for r in catalog['entries']}
    if not entries or any(r['id'] not in allowed or r!=allowed[r['id']] for r in entries):
        raise ValueError('검토한 정책 목록에서 경로를 선택하세요.')
    return dict(schema=1,kind='policy_research_plan',question=text,
                status='needs_local_data_and_model_validation',quantitative_effect_available=False,
                pathways=deepcopy(entries),common_inputs=deepcopy(catalog['common_inputs']),
                interpretation=deepcopy(catalog['interpretation']),
                package_rule='동일 배출원·기준선·기간 원장으로 중복 제거 후 결합; 효과·비용 단순 합산 금지')
