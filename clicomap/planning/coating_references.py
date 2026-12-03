"""Scope-limited public references for coating material balance and thermal oxidation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    command: str
    percent: int
    title: str
    url: str
    scope: str


RELEASE = Reference(
    '도료 사용량·함유량의 부피 기준은 같고 회수·잔류가 없다고 보고 전량 방출 참고값 적용',
    100, '미국 EPA AP-42 §4.2.2.1.2 · 도장 물질수지',
    'https://www.epa.gov/sites/default/files/2020-10/documents/c4s02_2a.pdf',
    '방지 전 도료 함유 VOC의 잠재 배출분율. 별도 세정·희석 용제의 사용분은 포함하지 않습니다.',
)
UNCONTROLLED_COATING = dict(
    id='epa_ap42_uncontrolled_surface_coating', airborne_pct=RELEASE.percent,
    title=RELEASE.title, locator='§4.2.2.1, 표 4.2.2.1-1 각주 a', url=RELEASE.url,
    basis='방지·회수 없는 표면 도장에 한해 도료에 함유된 VOC가 전량 배출된다고 보는 물질수지 가정. '+RELEASE.scope,
)
DESTRUCTION = Reference(
    '비할로겐 VOC 직화 열산화장치의 EPA 설계 조건을 가정해 98% 참고값 적용',
    98, '미국 EPA-CICA EPA-452/F-03-022 · 직화 열산화장치 설계',
    'https://www.epa.gov/sites/default/files/2020-11/documents/fthermal.pdf',
    '약 870°C·0.75초·적절한 혼합의 비할로겐 직화 설계 예시. 유입 VOC가 약 2,000ppm(v) 미만이면 적용하지 않습니다. 포집률과 가동률은 별도입니다.',
)
REFERENCES = {'release_reference': RELEASE, 'destruction_reference': DESTRUCTION}


def applied(fields):
    """Fill only compatible missing values. Explicit values, including zero, win."""
    rows = {}
    if fields.get('release_reference'):
        for side in ('base', 'coating'):
            prefix = side + '_'
            if (prefix+'release_pct' not in fields and prefix+'generated_kg_y' not in fields
                    and all(prefix+key in fields for key in ('volume_l', 'content_g_l'))):
                rows[prefix+'release_pct'] = RELEASE
    if fields.get('destruction_reference') and 'destruction_pct' not in fields:
        rows['destruction_pct'] = DESTRUCTION
    return rows


def resolved(fields):
    return {**fields, **{key: item.percent for key, item in applied(fields).items()}}
