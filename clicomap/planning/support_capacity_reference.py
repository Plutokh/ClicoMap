"""Pure support-case evidence; runtime does not reopen research originals."""
from copy import deepcopy
from clicomap.planning.documents import fingerprint

VERSION='gangnam_support_design_reference_2025_v1'
EXPECTED='b86a213e0532132d6ec750d2bada7c05e1c1f2246e22c4770acf2d124b191e66'
SOURCE_KEYS=('id','title','url','sha256','bytes','original_redistributed')


def minimal_material(material):
    try:
        support=deepcopy(material['catalog']['boiler']['support'])
        matches=[s for s in material['catalog']['sources'] if s['id']==support['source_id']]
        if len(matches)!=1:raise ValueError('A unique reviewed support source is required')
        source={k:matches[0][k] for k in SOURCE_KEYS}
    except (KeyError,TypeError):raise ValueError('Reviewed support case and original-source metadata are required') from None
    packet=dict(version=VERSION,support=support,source=source)
    if fingerprint(packet)!=EXPECTED:raise ValueError('지원금·연도·현장·원문 해시가 검수한2025참고 사업과 다릅니다. 새 근거 버전을 검토해야 합니다.')
    return dict(catalog=dict(boiler=dict(support=support),sources=[source]),versions=dict(support_case=VERSION,reviewed_case_fingerprint=EXPECTED))
