"""Planning defaults and period semantics, independent of UI and file storage."""
from datetime import date, timedelta
from .contracts import PLAN_KEYS

def new_draft(workflow, region, base_year=2023, project_kind=None):
    year = min(max(date.today().year, base_year + 1), base_year + 5)
    kind = project_kind or ('research' if workflow == 'research' else 'legacy')
    draft = dict(name='우리 지역 저감대책 비교', workflow=workflow, region=region,
                project_kind=kind, end_year=year,
                reference_mode='none', plans={key: [] for key in PLAN_KEYS},
                reductions={key: 0.0 for key in PLAN_KEYS}, b_enabled=False,
                year=min(max(date.today().year, base_year + 1), base_year + 5),
                period_mode='annual', start=f'{base_year + 1}-01-01', end=f'{base_year + 1}-12-31',
                base_year=base_year, pollutant='NOx', activity=0.0, factor=0.0,
                background='공통 외부 조건 · 국외 유입량 미추정',
                max_km=180.0, decay_km=70.0, spill=0.35, sensitivity=None,
                input_note='', example=False)
    if kind == 'long_term':
        draft.update(name='우리 지역 장기 저감 계획', period_mode='multi_year', end_year=min(year + 2, base_year + 5))
    elif kind == 'short_term':
        last = date(base_year + 5, 12, 31)
        start = min(max(date.today(), date(base_year + 1, 1, 1)), last - timedelta(days=6))
        draft.update(name='우리 지역 단기 저감 실행', period_mode='custom', year=start.year,
                     start=start.isoformat(), end=(start + timedelta(days=6)).isoformat())
    return draft


def document_mode(draft):
    kind = draft.get('project_kind', 'legacy')
    return kind if kind in ('long_term', 'short_term') else draft['workflow']


def evaluation_window(draft):
    if draft['period_mode'] == 'multi_year':
        return f"{draft['year']}-01-01", f"{draft['end_year']}-12-31"
    if draft['period_mode'] == 'annual':
        return f"{draft['year']}-01-01", f"{draft['year']}-12-31"
    return draft['start'], draft['end']


def period_label(draft):
    if draft['workflow'] == 'research':
        return '공개 모형 대표 4개월 평균'
    start, end = evaluation_window(draft)
    if draft.get('project_kind') in ('long_term', 'short_term'):
        return f'{start} ~ {end} 누적' if draft['project_kind'] == 'long_term' else f'{start} ~ {end} 시행기간'
    return f"{draft['year']}년 연평균" if draft['period_mode'] == 'annual' else f'{start} ~ {end} 평균'


def active_reference(draft):
    return draft['plans']['reference'] if draft['reference_mode'] == 'planned' else []
