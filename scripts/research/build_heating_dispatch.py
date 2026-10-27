"""Freeze new-source exclusions and bind the unchanged domestic certification panel."""
from hashlib import sha256
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/heating_dispatch_2026-10-24'
OUT = ROOT / 'data/heating_dispatch/2026-10-24'
CERTIFICATES = ROOT / 'data/heating_certificates/2026-10-23-v2'
SOURCES = [
    ('kimm_p2h_2026.html', 'collection.json', 'de61a5a67e1c20ae279b6c3ea513a42c49f5b85f90e77291157fe582d500f8fc'),
    ('kimm_p2h_2026.pdf', 'pdf-collection.json', 'b95b533189dac0c23958dfec446bbc8af3d78fe8b2e27c199feaac5101d946f7'),
]


def dump(path, value):
    body = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
    if path.exists() and path.read_bytes() != body:
        raise ValueError('Frozen output differs: ' + str(path))
    path.write_bytes(body)


def build():
    sources = []
    for name, receipt_name, digest in SOURCES:
        p = RAW / name
        if sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError('Original changed: ' + name)
        receipt = json.loads((RAW / receipt_name).read_text('utf-8'))
        sources.append(dict(receipt, id=name, path=p.relative_to(ROOT).as_posix(), sha256=digest,
            title='국내 지역난방 P2H 경제성 분석 (KIMM, 2026)',
            canonical_url='https://doi.org/10.7836/kses.2026.46.2.001',
            reuse_license='CC BY-NC4.0; 원문은 로컬 보존, 사실·계산 적용범위 검토',
            status='연구 시뮬레이션·견적/문헌 입력; 현장 지급·운전 실적 아님'))
    review = dict(schema_version=1, as_of='2026-10-24',
        reused_panel='data/heating_certificates/2026-10-23-v2',
        heatpump_models=11, condition_pairs=44, capacity_role_ambiguous_pairs=1,
        cop_pair_rounding_disagreement_pairs=1,
        new_source_review=[
            dict(id='cost-estimates', source_id='kimm_p2h_2026.pdf', locator='PDF7쪽 본문·Table4',
                installed_cost_krw_mw=620000000, bop_fraction_assumed=.4, annual_om_fraction_assumed=.015,
                actual_installation_paid_krw=None, actual_om_paid_krw=None,
                status='국내 견적·문헌과 저자 가정; 실제 지급액 미확보', adopted_as_model_input=False,
                reason='80°C 공급계의 연구 입력. 현재45/55°C 인증 기종과 현장·설치경계·지급내역 일치 미확정. 자동비용 연결 제외.'),
            dict(id='cop-equation', source_id='kimm_p2h_2026.pdf', locator='PDF5쪽 식(4)·Table2',
                printed_equation='COP(Ta)=1.7+0.9*(1-exp(-0.085*(Ta-15)))',
                literal_diagnostic=dict(air_c=-6., cop=1.7+.9*(1-math.exp(-.085*(-6-15)))),
                status='인쇄식의 문자 그대로 산술 대조; 현장 COP 아님', adopted_as_model_input=False,
                reason='논문 겨울 대표온도에서 인쇄식을 그대로 적용하면 음수가 나옴. 정정·원성능표·저자코드 미확보. 부호 임의수정·곡선 채택 제외.'),
            dict(id='load-weather', source_id='kimm_p2h_2026.pdf', locator='PDF4~5쪽 Table1/2·열수요 설명',
                status='대표 수요비·척도 조정과 대표 기온 입력; 원시 현장 시계열 미확보',
                adopted_as_model_input=False,
                reason='실측 참고 문헌에서1,000세대 규모로 조정한 모델 입력이다. 사용자의 건물 시간별 부하·실제 기상으로 자동 전용하지 않음.'),
        ], limitations=[
            '각 구간 부하는 일정한 유효열출력 kW 가정이다. 구간 평균보다 짧은 피크·분배손실·열등급 충족은 별도 확인해야 한다.',
            '보고 능력·전력쌍을 선택한 시험조건에 일정하게 전용한다. 동일 기종이 같은 듀티로 켜짐/꺼짐을 반복하는 등가 계산이며 실제 인버터 부분부하·기동·열화·사이클 손실은 미확보이다.',
            '조건 간 공급수온·제상 조건이 다르다. 외기온도 보간·실제 날씨 자동매칭·계절COP·축열 최적화를 수행하지 않는다.',
            '능력 역할이 미확정인 조건은 용량·대안 에너지 합계를 미산출로 남긴다. 표시COP와 능력/전력비 불일치는 원문대로 보존하며 표시COP를 수정하지 않는다.',
            '기준 및 보조열원 용량은 명시한 사용자 입력이다. 보일러 HHV효율도 시험 보고값의 일정 전용 가정이며 현장 최대출력·부분부하 검증이 아니다.',
            '부대·대기·펌프·보조열원 전력을 비우면 전체전력·전체 에너지비는 미산출이다. 0 입력도 제외 범위를 명시한 가정이다.',
            '어느 대안이라도 미공급열이 있으면 공급한 에너지의 비용만 표시하고 동일서비스 비용 차이는 미산출로 남긴다. 미공급열을 절감열이나 편익으로 계산하지 않는다.',
            '실제 설치·증분운영 지급액·한계 전력배출·PM2.5·건강·투자 순편익은 미확보다. 새 논문의 견적·문헌 비율을 실제 현장 비용으로 채우지 않는다.',
        ])
    OUT.mkdir(parents=True, exist_ok=True)
    dump(OUT / 'source_review.json', review)
    dump(OUT / 'source_manifest.json', dict(schema_version=1, sources=sources,
        visual_review=dict(source_id='kimm_p2h_2026.pdf', pdf_pages=[5, 7], items=['식4/Table2', 'Table3/4·비용 본문'])))
    dump(OUT / 'audit.json', dict(schema_version=1,
        reused_outputs={n:sha256((CERTIFICATES/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json','audit.json')},
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('source_review.json','source_manifest.json')}))
    print('기존44쌍 불변 연결·새 P2H 원문3개 적용제외 검토 보존')


if __name__ == '__main__':
    build()
