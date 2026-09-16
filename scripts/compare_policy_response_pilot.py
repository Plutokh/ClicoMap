"""Offline reference/alternative comparison in the acquired, bounded pilot scope."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clicomap.scenarios.response_curve import RegionalResponseCurve

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description='충남 Industry 공개 모형의 대표4개월 연구용 비교')
    p.add_argument('--reference-percent',type=float,required=True)
    p.add_argument('--alternative-percent',type=float,required=True)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    m=RegionalResponseCurve.load(ROOT/'clicomap/data/processed/lassocmaq_pilot_v2/response_bundle.json')
    result=m.compare(a.reference_percent/100,a.alternative_percent/100)
    rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:a.output.write_text(rendered+'\n',encoding='utf-8')
    else:print(rendered)
