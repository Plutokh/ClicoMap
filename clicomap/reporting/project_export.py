"""CSV views of calculated snapshots; no recalculation or source-data reads."""
import pandas as pd
from clicomap.planning.contracts import CalculationSnapshot
from clicomap.planning.drafts import period_label
from clicomap.planning.policy_goals import comparison_basis
from clicomap.planning.industrial_shutdown import active_shutdowns
from clicomap.planning.industrial_shutdown import sources_json


def regional_results_csv(calculation: CalculationSnapshot, names) -> bytes:
    export = pd.DataFrame(calculation['records'])
    export['region_name'] = export.region.map(names)
    export['evaluation_period'] = period_label(calculation['input'])
    export['calculated_at'] = calculation['calculated_at']
    export['input_hash'] = calculation['input_hash']
    export['model_version'] = calculation['versions']['response_model']
    export['concentration_unit'] = 'µg/m³'
    export['emission_unit'] = calculation['emission_unit']
    export['exposure_index_unit'] = 't/년 상당 (물리적 감축 질량 아님)'
    if (calculation['input']['workflow'] == 'emissions'
            and comparison_basis(calculation['input']) != '세부 가정 기반'):
        export['comparison_basis'] = export.plan.map(lambda plan: comparison_basis(calculation['input'], plan))
    if active_shutdowns(calculation['input']):
        export['shutdown_sources'] = export.plan.map(lambda plan: sources_json(calculation['input'], plan))
    _road_metadata(export, calculation)
    return export.to_csv(index=False).encode('utf-8-sig')


def local_project_series(calculation: CalculationSnapshot) -> pd.DataFrame:
    """Selected-region series only; the saved snapshot is not a full daily ledger."""
    draft = calculation['input']
    frame = pd.DataFrame(calculation['series'])
    local = frame.loc[frame.region.eq(draft['region'])].copy()
    if draft['project_kind'] == 'long_term':
        local['cumulative_reduction_tonnes'] = local.groupby('plan').reduction_tonnes.transform(
            lambda values: values.cumsum(skipna=False))
    return local


def project_series_csv(calculation: CalculationSnapshot) -> bytes:
    frame = local_project_series(calculation)
    if comparison_basis(calculation['input']) != '세부 가정 기반':
        frame['comparison_basis'] = frame.plan.map(lambda plan: comparison_basis(calculation['input'], plan))
    if active_shutdowns(calculation['input']):
        frame['shutdown_sources'] = frame.plan.map(lambda plan: sources_json(calculation['input'], plan))
    _road_metadata(frame, calculation)
    if 'road_analysis' in calculation:
        weights = {r['date']: r['annual_fraction'] for r in calculation['road_analysis']['daily_weights']}
        frame['activity_annual_fraction'] = frame.period.map(weights)
    return frame.to_csv(index=False).encode('utf-8-sig')


def _road_metadata(frame, calculation):
    if 'road_comparison' in calculation['input']:
        from clicomap.planning.road_comparison import SECTOR
        profile = calculation['input']['road_comparison']['profile']
        frame['source_sector'] = SECTOR
        frame['activity_profile_mode'] = profile['mode']
        frame['activity_profile_source'] = profile['source']
