"""Read the reviewed nine-species2023 bundle without changing legacy inventories."""
from hashlib import sha256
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
    doc = json.loads(payload)
    if (doc['version'] != VERSION or doc['year'] != 2023 or doc['unit'] != 't/year'
            or doc['species'] != SPECIES):
        raise ValueError('통합평가 배출자료의 연도·물질·단위가 맞지 않습니다.')
    boundary=Path(paths.boundary).read_bytes()
    # Git may check out an otherwise byte-identical map with CRLF or LF. Retain
    # the producing source digest and accept only that line-ending equivalence;
    # changed coordinates, names or other content still fail the digest check.
    lf=boundary.replace(b'\r\n',b'\n')
    digests={sha256(body).hexdigest() for body in (boundary,lf,lf.replace(b'\n',b'\r\n'))}
    if doc['geography_sha256'] not in digests:
        raise ValueError('통합평가 배출자료와 행정경계 판본이 다릅니다.')
    frame = pd.DataFrame(doc['rows'])
    frame['year'] = doc['year']
    frame['source_file'] = doc['source']['path']
    frame['source_sha256'] = doc['source']['sha256']
    # Sea rows stay in the source and national checks, never become a land proxy.
    inventory_long(frame.loc[frame.sgg_code.notna()])
    return dict(inventory=frame, source={k: doc[k] for k in doc if k != 'rows'},
        version=dict(version=VERSION, bundle_sha256=BUNDLE_SHA256, year=2023,
            source_url=doc['source']['url'], source_sha256=doc['source']['sha256'],
            unit='t/year', scope=doc['scope'], physical_inventory_complete=False))
