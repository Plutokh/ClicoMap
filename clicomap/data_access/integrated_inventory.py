"""Read the reviewed nine-species2023 bundle without changing legacy inventories."""
from hashlib import sha256
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import pandas as pd

from .paths import DataPaths
from clicomap.scenarios.emission_inventory import SPECIES, inventory_long

VERSION = 'capss2023_joint_reported_subtotals_v1'
BUNDLE_SHA256 = '970d58edf3878651882eb0098afaa76acdf58464f4867068bf48f8a05dbbc715'


def load_integrated_inventory(paths=None):
    paths = paths or DataPaths.from_environment()
    path = paths.integrated_inventory
    if not path.exists():
        return None
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != BUNDLE_SHA256:
        raise ValueError('통합평가 9종 배출자료의 검수 지문이 다릅니다.')
    # Reuse parsing only after checking the current bytes. File timestamps are
    # not evidence identities; same-size/same-mtime tampering still fails.
    code=tuple(sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),Path(__file__).parents[1]/'scenarios/emission_inventory.py'))
    result=_decoded(payload,VERSION,tuple(SPECIES.items()),code)
    boundary=Path(paths.boundary).read_bytes()
    expected=result['source']['geography_sha256']
    if sha256(boundary).hexdigest()!=expected:
        lf=boundary.replace(b'\r\n',b'\n')
        if expected not in (sha256(lf).hexdigest(),sha256(lf.replace(b'\n',b'\r\n')).hexdigest()):
            raise ValueError('통합평가 배출자료와 행정경계 판본이 다릅니다.')
    return deepcopy(result)


@lru_cache(maxsize=2)
def _decoded(payload,version,species,code_revision):
    doc = json.loads(payload)
    if (doc['version'] != version or doc['year'] != 2023 or doc['unit'] != 't/year'
            or doc['species'] != dict(species)):
        raise ValueError('통합평가 배출자료의 연도·물질·단위가 맞지 않습니다.')
    frame = pd.DataFrame(doc['rows'])
    frame['year'] = doc['year']
    frame['source_file'] = doc['source']['path']
    frame['source_sha256'] = doc['source']['sha256']
    # Sea rows stay in the source and national checks, never become a land proxy.
    inventory_long(frame.loc[frame.sgg_code.notna()])
    return dict(inventory=frame, source={k: doc[k] for k in doc if k != 'rows'},
        version=dict(version=version, bundle_sha256=BUNDLE_SHA256, year=2023,
            source_url=doc['source']['url'], source_sha256=doc['source']['sha256'],
            unit='t/year', scope=doc['scope'], physical_inventory_complete=False))
