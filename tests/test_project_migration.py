"""Opt-in migration preserves original evidence and rejects ambiguous projects."""
import base64
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

import pytest

from clicomap.planning.documents import dumps, make_document, parse_document, migration_source_bytes
from clicomap.planning.drafts import new_draft, evaluation_window
from clicomap.planning.project_migration import preview_migration, migrate_project
from clicomap.scenarios.regional import PolicyScenario

CODES = ['11110', '11140']


def legacy(kind='long_term'):
    draft = new_draft('emissions', CODES[0])
    draft.update(year=2025, end_year=2025, input_note='실제 근거 없는 가정', activity=2.,
                 factor=-1., sensitivity=[0.1, 0.2, 0.3])
    if kind == 'short_term':
        draft.update(period_mode='custom', start='2025-01-01', end='2025-01-07')
        policy = PolicyScenario('industrial_control', (CODES[0],), draft['start'], draft['end'], 20.,
                                effect_mode='temporary', active_dates=('2025-01-01', '2025-01-03'))
    else:
        policy = PolicyScenario('ev_transition', (CODES[0],), '2025-01-01', '2025-12-31', 20.)
    draft['plans'] = {key: [asdict(policy)] for key in ('reference', 'A', 'B')}
    document = make_document(draft)
    document['schema_version'] = 4
    return json.loads(dumps(document))


@pytest.mark.parametrize('kind', ['long_term', 'short_term'])
def test_opt_in_preserves_hidden_packages_assumptions_and_exact_raw(kind):
    source = legacy(kind)
    source['draft'].pop('project_kind')
    source['draft'].pop('end_year')
    raw = ('\ufeff' + json.dumps(source, ensure_ascii=False) + '\r\n').encode('utf-8')
    preview = preview_migration(raw, CODES, [])
    assert preview['document'] == source
    assert preview['options'][kind]['available']
    converted = migrate_project(raw, kind, CODES, [])
    assert converted['calculation'] is None
    assert converted['schema_version'] == 5
    assert migration_source_bytes(converted) == raw
    assert evaluation_window(converted['draft']) == evaluation_window(source['draft'])
    for key in set(source['draft']) - {'project_kind', 'end_year', 'period_mode', 'year'}:
        assert converted['draft'][key] == source['draft'][key]
    reopened, _ = parse_document(dumps(converted), CODES, [])
    assert reopened == converted
    assert converted['draft']['plans']['B'] and not converted['draft']['b_enabled']
    assert converted['draft']['plans']['reference'] and converted['draft']['reference_mode'] == 'none'


def test_historical_default_effect_is_not_rewritten_or_misclassified():
    source = legacy()
    for records in source['draft']['plans'].values():
        records[0].pop('effect_mode')
    result = migrate_project(dumps(source).encode(), 'long_term', CODES, [])
    assert result['draft']['plans'] == source['draft']['plans']


@pytest.mark.parametrize('package', ['reference', 'A', 'B'])
def test_mixed_policies_including_hidden_packages_remain_compatibility_open(package):
    source = legacy()
    source['draft']['plans'][package] = legacy('short_term')['draft']['plans']['A']
    raw = dumps(source).encode()
    preview = preview_migration(raw, CODES, [])
    assert preview['document'] == source
    assert not any(o['available'] for o in preview['options'].values())
    with pytest.raises(ValueError):
        migrate_project(raw, 'long_term', CODES, [])


def test_partial_year_is_not_silently_expanded():
    source = legacy()
    source['draft'].update(period_mode='custom', start='2025-02-01', end='2025-12-31')
    assert not preview_migration(dumps(source).encode(), CODES, [])['options']['long_term']['available']


def test_v3_preserves_old_calculation_and_manual_parameters_in_raw_archive():
    source = dict(schema_version=3, policies=legacy('short_term')['draft']['plans']['A'],
                  reference_policies=[], base_year=2023, evaluation_date='2025-01-01',
                  evaluation_period={'start': '2025-01-01', 'end': '2025-01-07'}, pollutant='NOx',
                  calculation={'old_result': 123}, sensitivity=[.1, .2, .3],
                  reference_pathway={'activity_growth_pct': 2., 'emission_factor_growth_pct': -1.})
    raw = json.dumps(source, ensure_ascii=False).encode()
    result = migrate_project(raw, 'short_term', CODES, [])
    assert json.loads(migration_source_bytes(result)) == source
    assert result['draft']['activity'] == 2.
    assert result['draft']['sensitivity'] == [.1, .2, .3]
    assert result['calculation'] is None


def test_research_and_existing_project_offer_only_compatibility_open():
    for workflow, kind, code in [('research', 'research', '11'), ('emissions', 'long_term', CODES[0])]:
        for schema in (4, 5):
            source = make_document(new_draft(workflow, code, project_kind=kind))
            source['schema_version'] = schema
            preview = preview_migration(dumps(source).encode(), CODES, ['11'])
            assert preview['document'] == source
            assert not any(o['available'] for o in preview['options'].values())


@pytest.mark.parametrize('raw', [b'{}', b'[]', b'not JSON', b'[' * 2000, b' ' * 8_000_001],
                         ids=['empty', 'array', 'invalid', 'recursive', 'oversized'])
def test_malformed_and_oversized_sources_fail_without_side_effects(raw):
    with pytest.raises(ValueError):
        preview_migration(raw, CODES, [])


def test_archive_expansion_cannot_generate_an_unopenable_file():
    source = legacy()
    source['extra_metadata'] = 'a' * 3_500_000
    raw = dumps(source).encode()
    assert len(raw) < 8_000_000
    assert not preview_migration(raw, CODES, [])['options']['long_term']['available']
    with pytest.raises(ValueError, match='8MB'):
        migrate_project(raw, 'long_term', CODES, [])
