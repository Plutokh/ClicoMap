"""Concise answer with full frozen coverage and history behind a disclosure."""
from .cohort_question import fragment as full_fragment


def summary(record):
    return '\n\n'.join([record['context']['label'],*record['answer_overview']['paragraphs']])


def fragment(record):
    return '<details><summary>요청 항목별 답변·관측 근거</summary>'+full_fragment(record)+'</details>'
