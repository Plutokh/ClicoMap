"""Read-only planning inputs and their identities, independent of UI caches."""
import geopandas as gpd
import pandas as pd
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import fingerprint
from clicomap.scenarios.policy_catalog import CATALOG_VERSION
from clicomap.scenarios.response_curve import RegionalResponseCurve
from clicomap.utils.file_revision import file_revision
from .paths import DataPaths

INPUT_COLUMNS = {'capss_sector_yearly.parquet': None, 'spatial_edges.parquet': None,
                 'weather_sgg_daily.parquet': ['sgg_code', 'date', 'u10_ms', 'v10_ms']}


def read_geography(path):
    geo = gpd.read_file(path)
    geo['sgg_code'] = geo.sgg_code.astype(str)
    if geo.sgg_code.duplicated().any() or (~geo.geometry.is_valid).any():
        raise ValueError('Invalid or duplicate boundary geometries')
    return geo.sort_values('sgg_code').reset_index(drop=True)


def input_revisions(paths: DataPaths):
    return tuple(file_revision(path) for path in
                 [paths.boundary, *(paths.processed / name for name in INPUT_COLUMNS), paths.capss_correction])


def read_tables(revisions):
    from .capss_inventory import read_inventory
    capss = read_inventory(revisions[0], revisions[3] if len(revisions)>3 else None)
    rest = tuple(pd.read_parquet(revision[0], columns=columns) if revision[1] is not None else None
                 for revision, columns in zip(revisions[1:3], list(INPUT_COLUMNS.values())[1:]))
    return capss, *rest


def data_versions(workflow, curve, paths: DataPaths, *, revisions=None):
    if workflow == 'research':
        return {'response_model': curve.bundle['bundle_id'], 'bundle_sha256': fingerprint(curve.bundle),
                'boundary_sha256': curve.bundle['geography']['boundary_sha256'],
                'validation': 'same_emulator_interpolation_only', 'production_enabled': False}
    result = {'response_model': 'uncalibrated_distance_wind_screening', 'ui_calculation_contract': 3,
              'policy_templates': CATALOG_VERSION, 'temporal_profile': 'uniform_calendar_year_v1',
              'calendar': 'explicit_user_dates_no_holiday_inference'}
    for name, revision in zip(['sgg.geojson', *INPUT_COLUMNS], revisions or input_revisions(paths)):
        result[name] = f'{revision[1]}:{revision[2]}' if revision[1] is not None else 'missing'
    from .capss_inventory import version
    current = revisions or input_revisions(paths)
    result['capss_inventory_2020'] = version(current[4] if len(current)>4 else file_revision(paths.capss_correction))
    if paths.policy_targets.exists():
        import hashlib
        result['policy_target_context_sha256'] = hashlib.sha256(paths.policy_targets.read_bytes()).hexdigest()
    return result


def load_planning_inputs(paths: DataPaths, *, workflow='emissions') -> PlanningInputs:
    """Load an isolated product data set for headless service callers.

    File revisions are cache identities, not research provenance hashes. No
    defaults generate mock data, collect sources, or write to these locations.
    """
    before = input_revisions(paths)
    target_before = tuple(file_revision(p) for p in (paths.policy_targets, paths.policy_targets.with_name('manifest.json')))
    curve_revision = file_revision(paths.curve)
    geo = read_geography(paths.boundary)
    curve = RegionalResponseCurve.load(paths.curve) if workflow == 'research' and paths.curve.exists() else None
    capss, edges, weather = read_tables(before[1:]) if workflow != 'research' else (None, None, None)
    from .policy_targets import read_context
    context = read_context(paths.policy_targets) if workflow != 'research' else None
    if before != input_revisions(paths) or curve_revision != file_revision(paths.curve) or target_before != tuple(
            file_revision(p) for p in (paths.policy_targets, paths.policy_targets.with_name('manifest.json'))):
        raise ValueError('자료를 읽는 중 파일이 변경되었습니다. 다시 불러와 주세요.')
    if workflow == 'research' and curve is None:
        raise ValueError('연구용 농도 반응 자료가 준비되지 않았습니다.')
    versions = data_versions(workflow, curve, paths, revisions=before)
    return PlanningInputs(tuple(geo.sgg_code), versions, capss, edges, weather, curve,
                          (*before, curve_revision, *target_before), context)
