"""Versioned JSON and calculation snapshots; preserve the v3/v4/v5 wire format."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import base64
import binascii
import json
import math
from .contracts import SCHEMA_VERSION, PlanningRequest, CalculationSnapshot
from .drafts import evaluation_window
from .validation import validate_draft

def fingerprint(value):
    return sha256(dumps(value).encode('utf-8')).hexdigest()


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def make_document(draft, calculation=None, created_at=None):
    return dict(schema_version=SCHEMA_VERSION, application='ClicoMap',
                created_at=created_at or now(), saved_at=now(),
                draft=deepcopy(draft), calculation=deepcopy(calculation))


def migration_source_bytes(document):
    """Recover the original file without changing its bytes or old calculations."""
    source = document.get('migration_source')
    if source is None:
        return None
    try:
        if not isinstance(source, dict) or set(source) != {'raw_base64', 'sha256', 'schema_version'}:
            raise ValueError
        raw = base64.b64decode(source['raw_base64'], validate=True)
        if len(raw) > 8_000_000 or sha256(raw).hexdigest() != source['sha256']:
            raise ValueError
        original = json.loads(raw)
        if (type(source['schema_version']) is not int or source['schema_version'] not in (3, 4, 5)
                or not isinstance(original, dict) or original.get('schema_version') != source['schema_version']):
            raise ValueError
        return raw
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, RecursionError) as exc:
        raise ValueError('이관 원본 기록의 형식 또는 무결성을 확인해 주세요.') from exc


def document_for_save(document):
    """Refresh the saved timestamp while retaining an optional migration archive."""
    result = make_document(document['draft'], document.get('calculation'), document['created_at'])
    if migration_source_bytes(document) is not None:
        result['migration_source'] = deepcopy(document['migration_source'])
    if len(dumps(result).encode('utf-8')) > 8_000_000:
        raise ValueError('원본 기록과 결과를 포함한 계획 파일은 8MB 이하여야 합니다.')
    return result


def parse_document(raw, codes, receptor_ids):
    if len(raw.encode('utf-8') if isinstance(raw, str) else raw) > 8_000_000:
        raise ValueError('계획 파일은 8MB 이하로 선택해 주세요.')
    try:
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError('계획 JSON의 최상위 항목은 객체여야 합니다.')
        legacy = document.get('schema_version') == 3
        if legacy:
            from .migrations import migrate_v3
            document = migrate_v3(document, codes)
        elif document.get('schema_version') not in (4, SCHEMA_VERSION) or document.get('application') != 'ClicoMap':
            raise ValueError('지원하지 않는 파일 버전입니다. ClicoMap 계획 JSON(v5/v4) 또는 이전 설정 JSON(v3)을 선택해 주세요.')
        for key in ('created_at', 'saved_at'):
            datetime.fromisoformat(document[key])
        validate_draft(document['draft'], codes, receptor_ids)
        calculation = document.get('calculation')
        if calculation is not None:
            validate_draft(calculation['input'], codes, receptor_ids)
            if calculation['input']['workflow'] != document['draft']['workflow']:
                raise ValueError('저장된 결과와 계획의 비교 유형이 다릅니다.')
            if not isinstance(calculation['versions'], dict) or not isinstance(calculation['records'], list):
                raise ValueError('저장된 결과의 자료 버전 또는 표가 올바르지 않습니다.')
            if not isinstance(calculation['versions'].get('response_model'), str):
                raise ValueError('저장된 결과의 모델 버전이 없습니다.')
            if not isinstance(calculation.get('conditions'), list) or any(not isinstance(c, str) for c in calculation['conditions']):
                raise ValueError('저장된 결과의 적용 조건을 확인해 주세요.')
            if len(calculation['records']) > 2500 or not isinstance(calculation['calculated_at'], str):
                raise ValueError('저장된 결과의 크기 또는 계산 시각이 올바르지 않습니다.')
            if datetime.fromisoformat(calculation['calculated_at']).tzinfo is None:
                raise ValueError('계산 시각에 시간대 정보가 필요합니다.')
            for row in calculation['records']:
                if not isinstance(row, dict) or row.get('plan') not in ('A', 'B') or row.get('region') not in (receptor_ids if document['draft']['workflow'] == 'research' else codes):
                    raise ValueError('저장된 결과의 대안 또는 지역이 올바르지 않습니다.')
                required = ('delta_pm25', 'guard') if document['draft']['workflow'] == 'research' else ('delta_emission_tpy', 'reference_emission_tpy', 'scenario_emission_tpy', 'neighbor_emission_exposure_tpy', 'weather_fallback_fraction')
                for key in required:
                    if key not in row or (row[key] is not None and (type(row[key]) not in (int, float) or not math.isfinite(row[key]))):
                        raise ValueError('저장된 결과에 필요한 숫자·단위가 없거나 올바르지 않습니다.')
                if document['draft']['workflow'] == 'research' and (row['delta_pm25'] is None or row['guard'] is None or row['guard'] <= 0):
                    raise ValueError('농도 결과와 설계상 차이 기준을 확인해 주세요.')
                if document['draft']['workflow'] == 'emissions' and (type(row.get('targeted')) is not bool or row['weather_fallback_fraction'] is None or not 0 <= row['weather_fallback_fraction'] <= 1 or (row['neighbor_emission_exposure_tpy'] is None and 'multi_species' not in calculation['input'])):
                    raise ValueError('주변 영향 또는 기상 대체 기록을 확인해 주세요.')
            pairs = [(r['plan'], r['region']) for r in calculation['records']]
            expected_plans = ('A', 'B') if calculation['input']['b_enabled'] else ('A',)
            for plan in expected_plans:
                if (plan, calculation['input']['region']) not in pairs:
                    raise ValueError('저장된 내 지역 결과가 누락되었습니다.')
            if len(pairs) != len(set(pairs)) or set(p for p, _ in pairs) != set(expected_plans):
                raise ValueError('저장된 결과에 대안·지역이 중복되거나 계획과 다릅니다.')
            if calculation['input_hash'] != fingerprint(calculation['input']):
                raise ValueError('계산 입력과 저장된 기록이 일치하지 않습니다.')
            if 'decision_evidence' in calculation or 'decision_evidence_hash' in calculation:
                from .decision_evidence import validate_evidence
                evidence = validate_evidence(calculation['decision_evidence'], calculation['input'])
                if calculation.get('decision_evidence_hash') != fingerprint(evidence):
                    raise ValueError('계산 당시 판단 근거와 저장된 기록이 일치하지 않습니다.')
            if calculation['input'].get('project_kind') in ('long_term', 'short_term'):
                from .validation import validate_project_results
                validate_project_results(calculation, evaluation_window(calculation['input']))
            from .impact import validate_saved_impact
            validate_saved_impact(calculation)
            from .road_comparison import validate_saved_analysis
            validate_saved_analysis(calculation)
            from .compound_comparison import validate_saved_analysis as validate_compound_analysis
            validate_compound_analysis(calculation)
            from .decision_review import validate_saved_review
            validate_saved_review(calculation)
            from .multi_species import validate_saved
            validate_saved(calculation)
            from .acute_health import validate_saved as validate_acute
            validate_acute(calculation)
        migration_source_bytes(document)
        dumps(document)  # Reject NaN and Infinity, including inside imported metadata.
        return document, legacy
    except (KeyError, TypeError, OverflowError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError('계획 파일 형식을 읽을 수 없습니다. 원래 JSON 파일을 선택해 주세요.') from exc


def snapshot(draft: PlanningRequest, versions, records, conditions, series=None, *, decision_evidence=None) -> CalculationSnapshot:
    result = dict(input=deepcopy(draft), input_hash=fingerprint(draft), versions=deepcopy(versions),
                calculated_at=now(), records=deepcopy(records), conditions=list(conditions),
                concentration_unit='µg/m³', emission_unit='t/년 상당',
                sign='alternative_minus_reference', policy_effect_validated=False)
    if series is not None:
        result.update(series=deepcopy(series), emission_unit='t over evaluation period',
                      series_resolution='annual' if draft['project_kind'] == 'long_term' else 'daily')
    if decision_evidence is not None:
        from .decision_evidence import validate_evidence
        result['decision_evidence'] = validate_evidence(decision_evidence, draft)
        result['decision_evidence_hash'] = fingerprint(result['decision_evidence'])
    return result


def is_stale(calculation, draft, versions):
    return bool(calculation and (calculation['input_hash'] != fingerprint(draft) or calculation['versions'] != versions))
