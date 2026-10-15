"""Pure species and inventory completeness contracts, with no file or UI dependency."""
import math
import pandas as pd

SPECIES = {'NOx': 'nox_tpy', 'SOx': 'sox_tpy', 'PM2.5': 'pm25_tpy',
           'VOC': 'voc_tpy', 'NH3': 'nh3_tpy', 'CO': 'co_tpy',
           'PM10': 'pm10_tpy', 'TSP': 'tsp_tpy', 'BC': 'bc_tpy'}
DETAIL = ('subsector', 'source_type', 'fuel', 'source_id')


def inventory_long(frame):
    """Preserve supplied source identity, units and all nine CAPSS species."""
    required = {'sgg_code', 'year', 'sector'}
    if not required <= set(frame):
        raise ValueError('시군구·연도·배출원 부문이 명시된 배출자료가 필요합니다.')
    identity = ['sgg_code', 'year', 'sector', *[k for k in DETAIL if k in frame]]
    if frame[identity].isna().any().any() or frame.duplicated(identity).any():
        raise ValueError('배출원 식별정보가 누락되거나 중복되었습니다.')
    result = []
    for row in frame.to_dict('records'):
        for species, col in SPECIES.items():
            value = row.get(col)
            if value is not None and not pd.isna(value):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                    raise ValueError('배출량은 유한한 비음수 t/년 또는 결측이어야 합니다.')
                value = float(value)
            else:
                value = None
            result.append({**{k: row[k] for k in identity},
                'source_region': row.get('source_region'), 'pollutant': species,
                'inventory_tpy': value, 'status': 'reported' if value is not None else 'missing',
                'source_file': row.get('source_file'), 'source_sha256': row.get('source_sha256')})
    return pd.DataFrame(result)


def complete_inventory(frame, targets, sectors, column):
    """A complete target x sector matrix, including explicit observed zeros."""
    if not {'sgg_code', 'sector', column} <= set(frame):
        return False
    selected = frame.loc[frame.sgg_code.isin(targets) & frame.sector.isin(sectors)]
    expected = {(str(t), s) for t in targets for s in sectors}
    actual = set(zip(selected.sgg_code.astype(str), selected.sector))
    values = pd.to_numeric(selected[column], errors='coerce')
    return (actual == expected and not selected.duplicated(['sgg_code', 'sector']).any()
            and values.notna().all() and values.ge(0).all()
            and not selected[column].map(lambda v: isinstance(v, bool)).any()
            and values.map(math.isfinite).all())
