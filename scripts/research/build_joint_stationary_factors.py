"""Freeze visually checked domestic tables; never alter old sources or bundles.

Run with bundled Python/pypdf. Reviewed PDF54/66/70 (CAPSS VII) and PDF79
(KEI2021). These are inventory/research proxies, not new field measurements.
"""
from hashlib import sha256
import json
from pathlib import Path
from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/joint_stationary/2026-10-27'


def main():
    source_paths={
        'capss_manual_vii.pdf':ROOT/'clicomap/data/raw/road_update_2026-10-07/capss_manual_vii.pdf',
        'kei_power_2021.pdf':ROOT/'clicomap/data/raw/power_boundary_2026-10-23/kei_power_2021.pdf',
    }
    sources={}
    for key,path in source_paths.items():
        receipt=json.loads(Path(str(path)+'.source.json').read_text(encoding='utf-8'))
        assert sha256(path.read_bytes()).hexdigest()==receipt['sha256']
        sources[key]=dict(id=key,url=receipt.get('url') or receipt['request_url'],
                          sha256=receipt['sha256'],path=path.relative_to(ROOT).as_posix(),reused=True)
    capss=PdfReader(source_paths['capss_manual_vii.pdf'])
    for page,anchors in [(54,['주거용','1.344','0.051']),
                         (66,['3.7','1.344','0.051','kg','LNG']),
                         (70,['공정로','1.344','0.051'])]:
        text=capss.pages[page-1].extract_text()
        # Extraction uses a mix of kg/㎏ glyphs; values and table labels anchor it.
        assert all(t in text for t in anchors if t!='kg'),page
    kei=PdfReader(source_paths['kei_power_2021.pdf'])
    text=kei.pages[78].extract_text()
    assert all(t in text for t in ['3-10','CO','NH3','0.317','0.288','0.000'])
    fuel={}
    base=dict(NOx=3.7,SOx=.01,**{'PM2.5':.03},VOC=.18,NH3=.051,CO=1.344,PM10=.03,TSP=.03)
    for fid,label,page in [
        ('industrial_lng_boiler','제조업 1·2·3종 LNG 보일러',66),
        ('industrial_lng_furnace','제조업 LNG 공정로',70),
        ('residential_lng_boiler','주거용 1·2·3종 LNG 보일러',54),
    ]:
        fuel[fid]=dict(id=fid,label=label,coefficients=base.copy(),unit='kg/1000m3',controlled=False,
                       source_id='capss_manual_vii.pdf',locator=f'PDF{page}/인쇄{page-28}',
                       edition_year=2025,field_measurement_year=None,
                       basis='국내 인벤토리 편람 계수 전용; 현장 실측 계수 아님')
    keys=['CO','NH3','PM10','PM2.5','VOC','NOx','SOx','TSP']
    numbers=[
        [.101,.000,.014,.011,.015,.462,.317,.015],
        [.103,.000,.014,.011,.016,.253,.326,.015],
        [.098,.000,.012,.010,.012,.185,.183,.012],
        [.107,.000,.008,.006,.013,.156,.128,.008],
        [.288,.009,.007,.007,.039,.263,.002,.007],
        [.280,.009,.006,.006,.038,.267,.002,.006],
        [.217,.008,.005,.005,.030,.131,.002,.005],
        [1.611,.053,.037,.037,.218,.458,.010,.037],
        [.784,.026,.018,.018,.106,.230,.005,.018],
        [.375,.012,.009,.009,.051,.432,.002,.009],
        [.277,.009,.006,.006,.037,.120,.002,.006],
        [.121,.019,.006,.004,.025,.504,.276,.008],
        [.258,.032,.023,.012,.048,1.466,.569,.029],
        [.069,.011,.005,.003,.014,.286,.125,.013],
        [.001,.000,.018,.007,.000,.548,.043,.022],
        [.000,.000,.000,.000,.000,.219,.018,.002],
    ]
    old=json.loads((ROOT/'data/power_boundary/2026-10-23/power_factors.json').read_text(encoding='utf-8'))['factors']
    grid={}
    for index,values in enumerate(numbers):
        previous=next(r for r in old if r['id'].endswith('_'+str(index)) and r['id'].startswith('kei21_'))
        coeff=dict(zip(keys,values,strict=True))
        assert coeff['NOx']==previous['nox_kg_mwh'] and coeff['PM2.5']==previous['pm25_kg_mwh']
        if previous['chp_allocation_unresolved']:continue
        grid[previous['id']]=dict(id=previous['id'],label=previous['label'],fuel=previous['fuel'],
            coefficients=coeff,unit='kg/MWh',activity_year=2018,source_id='kei_power_2021.pdf',
            locator='PDF79/인쇄49 표3-10·각주40~41',rounding_quantum_kg_mwh=.001,
            basis='2018 실적 기반 연구 산정·발전원별 대용 포함; 전국 한계계수 아님')
    payload=dict(schema=1,version='stationary_joint_factors_v1',fuel_factors=fuel,grid_factors=grid,
        sources=sources,bc=dict(coefficient=None,source_id='capss_manual_vii.pdf',locator='PDF325~326/인쇄297~298',
            evidence='BC는 입자상 연소성분. 편람의 해당 부문·연료별 수치 질량분율 미제공. BC⊆PM2.5인 배출 경계 가정 아래 0≤BC≤PM2.5의 부분식별 범위만 계산.'),
        limitations=[
            '8종 계수는 일반 인벤토리·연구 대용값이며 현장·연식·부하·기동별 실측 계수가 아닙니다.',
            'CAPSS 2025 발행은 계수의 현장 측정연도를 뜻하지 않습니다. 각 표의 과거 국내·US EPA 출처가 혼재합니다.',
            '발전소 표의 0.000은 무배출이 아닙니다. 표시 반올림의 비음수 구간만 보존합니다.',
            '반올림·미확보 방지효율·입자상 성분 경계의 범위는 통계적 신뢰구간이 아닙니다. 계수 전용·활동량의 전체 오차를 포함하지 않습니다.',
            'CHP 전력·열 배분 미해결 4개 구간은 제외합니다. 기존2025 실적의 공란을2018 대용값으로 채우지 않습니다.',
            '공통 물질수지는 고정 계수 아래 조건부 계산이며 비선형 대기화학·농도·건강 인과효과가 아닙니다.',
        ])
    OUT.mkdir(parents=True,exist_ok=True)
    data=(json.dumps(payload,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode('utf-8')
    path=OUT/'factors.json'
    if path.exists():assert path.read_bytes()==data,'Frozen output differs'
    else:path.write_bytes(data)
    print(json.dumps(dict(path=str(path),bytes=len(data),sha256=sha256(data).hexdigest(),fuel_count=len(fuel),grid_count=len(grid))))


if __name__=='__main__':main()
