"""Opt-in conversion of legacy planning JSON into project documents.

This module deliberately does not write files or alter the supplied byte string.
The source is retained in the converted document so callers can offer a lossless
escape hatch when a legacy plan is not compatible with either project mode.
"""

from copy import deepcopy
from datetime import date
from hashlib import sha256
import base64
import json

from .documents import dumps, parse_document
from .drafts import evaluation_window
from .validation import validate_draft
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.policy_catalog import validate_project_policy

_MAX_DOCUMENT_BYTES = 8_000_000


def _load(raw):
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("계획 파일은 원본 바이트여야 합니다.")
    if len(raw) > _MAX_DOCUMENT_BYTES:
        raise ValueError("계획 파일은 8MB 이하로 선택해 주세요.")
    try:
        source = json.loads(bytes(raw))
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, RecursionError) as exc:
        raise ValueError("계획 파일 형식을 읽을 수 없습니다. 원래 JSON 파일을 선택해 주세요.") from exc
    if not isinstance(source, dict):
        raise ValueError("계획 JSON의 최상위 항목은 객체여야 합니다.")
    schema = source.get("schema_version")
    if type(schema) is not int:
        raise ValueError("지원하지 않는 파일 버전입니다.")
    return source, schema


def _policy_records(draft):
    for package in ("reference", "A", "B"):
        for policy in draft.get("plans", {}).get(package, ()):
            yield package, policy


def _window(draft):
    try:
        start, end = evaluation_window(draft)
    except (KeyError, TypeError, ValueError):
        start, end = draft.get("start"), draft.get("end")
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    return first, last


def _compatibility(document, kind):
    draft = document["draft"]
    if draft['workflow'] != 'emissions' or draft.get('project_kind', 'legacy') != 'legacy':
        return False, '연구 문서 또는 이미 프로젝트인 문서는 원래 유형으로 열어 주세요.'
    window = _window(draft)
    for package, record in _policy_records(draft):
        try:
            validate_project_policy(kind, PolicyScenario(**record))
        except ValueError:
            return False, f'{package}에 이 목적과 맞지 않는 정책이 있습니다. 숨긴 기준·B안도 보존하므로 혼합 계획은 기존 유형으로 열어 주세요.'
    if window is None:
        return False, "평가기간의 시작일과 종료일을 확인할 수 없습니다."
    first, last = window
    days = (last - first).days + 1
    if first > last:
        return False, "평가기간의 시작일이 종료일보다 늦습니다."
    if kind == "long_term":
        if first.day != 1 or first.month != 1 or last.month != 12 or last.day != 31:
            return False, "장기 전환은 완전한 달력연도 기간만 지원합니다."
        if days > 366 * 5:
            return False, "장기 전환 기간은 최대 5개 달력연도입니다."
    else:
        if days > 30:
            return False, "단기 전환은 원본의 30일 이하 기간만 지원합니다."
    return True, "호환되는 정책과 원본 평가기간입니다."


def _candidate(document, kind):
    result = deepcopy(document)
    draft = result["draft"]
    window = _window(draft)
    if window is None:
        raise ValueError("평가기간을 확인할 수 없습니다.")
    first, last = window
    draft["project_kind"] = kind
    # Project engines use multi_year/year for long-term and exact custom dates
    # for short-term. Keep the original start/end values where possible.
    if kind == "long_term":
        draft["period_mode"] = "multi_year"
        # The annual engine derives its window from year/end_year; adjust year
        # only when the legacy date fields cannot otherwise be represented.
        if draft.get("year") != first.year:
            draft["year"] = first.year
        draft["end_year"] = last.year
    else:
        draft["period_mode"] = "custom"
        draft['year'] = first.year
        draft['end_year'] = last.year
    result["schema_version"] = 5
    result["application"] = "ClicoMap"
    result["calculation"] = None
    return result


def _source_metadata(raw, schema):
    payload = bytes(raw)
    return {
        "raw_base64": base64.b64encode(payload).decode("ascii"),
        "sha256": sha256(payload).hexdigest(),
        "schema_version": schema,
    }


def _option(document, kind, codes, receptor_ids, raw, source_schema):
    compatible, reason = _compatibility(document, kind)
    if compatible:
        try:
            candidate = _candidate(document, kind)
            validate_draft(candidate["draft"], codes, receptor_ids)
            candidate["migration_source"] = _source_metadata(raw, source_schema)
            if len(dumps(candidate).encode("utf-8")) > _MAX_DOCUMENT_BYTES:
                return {"available": False, "reason": "변환된 계획 파일이 8MB 제한을 초과합니다."}
        except (KeyError, TypeError, ValueError) as exc:
            return {"available": False, "reason": f"호환성 검증에 실패했습니다: {exc}"}
        return {"available": True, "reason": reason}
    return {"available": False, "reason": reason}


def preview_migration(raw: bytes, codes, receptor_ids) -> dict:
    """Return the normal parsed document and explicit conversion availability."""
    _, schema = _load(raw)
    document, _ = parse_document(bytes(raw), codes, receptor_ids)
    options = {
        kind: (_option(document, kind, codes, receptor_ids, raw, schema) if schema in (3, 4)
               else {'available': False, 'reason': 'v5 계획은 저장된 유형으로 열어 주세요.'})
        for kind in ('long_term', 'short_term')
    }
    return {"document": document, "source_schema": schema, "options": options}


def migrate_project(raw: bytes, kind: str, codes, receptor_ids) -> dict:
    """Convert one explicitly selected legacy document into a v5 project."""
    if kind not in ("long_term", "short_term"):
        raise ValueError("변환 유형은 long_term 또는 short_term이어야 합니다.")
    source, schema = _load(raw)
    if schema not in (3, 4):
        raise ValueError("연구 문서 또는 이미 프로젝트인 문서는 변환할 수 없습니다.")
    document, _ = parse_document(bytes(raw), codes, receptor_ids)
    available, reason = _compatibility(document, kind)
    if not available:
        raise ValueError(reason)
    result = _candidate(document, kind)
    result["migration_source"] = _source_metadata(raw, schema)
    validate_draft(result["draft"], codes, receptor_ids)
    if len(dumps(result).encode("utf-8")) > _MAX_DOCUMENT_BYTES:
        raise ValueError("변환된 계획 파일이 8MB 제한을 초과합니다.")
    return result
