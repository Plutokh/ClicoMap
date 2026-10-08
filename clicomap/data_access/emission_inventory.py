"""Explicit labelled CAPSS kg/year adapter; frozen research ingestion stays unchanged."""
import pandas as pd
from clicomap.scenarios.emission_inventory import SPECIES, DETAIL, inventory_long, complete_inventory


def detailed_inventory(raw, year, source_file, source_sha256):
    """Explicit Korean kg/year columns -> wide t/year, keeping source detail.

    Requires caller-provided sgg_code (an official, versioned geography join).
    Species labels are NOx/SOx/PM2.5/VOC/NH3/CO/PM10/TSP/BC; no unit guessing.
    """
    required = {'시도', '시군구', '대분류', 'sgg_code'}
    if not required <= set(raw) or type(year) is not int:
        raise ValueError('지역 코드와 명시적 시도·시군구·대분류 kg/년 자료가 필요합니다.')
    if not isinstance(source_file, str) or not source_file.strip() or not isinstance(source_sha256, str) or len(source_sha256) != 64 or any(c not in '0123456789abcdef' for c in source_sha256):
        raise ValueError('원본 파일명과 SHA256을 기록하세요.')
    out = raw.rename(columns={'대분류': 'sector', '중분류': 'subsector', '소분류': 'source_type', '연료': 'fuel'}).copy()
    out['source_region'] = raw['시도'].astype(str) + ' ' + raw['시군구'].astype(str)
    out['sgg_code'] = raw['sgg_code'].astype(str)
    out['year'], out['source_file'], out['source_sha256'] = year, source_file, source_sha256
    for species, col in SPECIES.items():
        # Presence of a blank official column differs from an observed zero.
        aliases = {'PM2.5': ('PM2.5', 'PM-2.5'), 'PM10': ('PM10', 'PM-10'),
                   'VOC': ('VOC', 'VOCs'), 'NH3': ('NH3', 'NH₃')}.get(species, (species,))
        present = [label for label in aliases if label in raw]
        if len(present) > 1:
            raise ValueError('같은 물질의 열 이름이 중복되었습니다.')
        out[col] = pd.to_numeric(raw[present[0]], errors='raise') / 1000 if present else float('nan')
    inventory_long(out)  # Validate before exposing a partly usable table.
    return out[['sgg_code', 'source_region', 'year', 'sector', *[k for k in DETAIL if k in out],
                *SPECIES.values(), 'source_file', 'source_sha256']]


