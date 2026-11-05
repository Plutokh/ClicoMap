"""Human-readable export of the bounded regional integration example."""
from html import escape
import csv
import io
import json


def rows(result):
    names={r['id']:r['name'] for r in result['evidence']['regions']}
    return [dict(권역=names[r['region']], 인구65세이상=r['population'],
        인구가중PM25변화_ug_m3=r['delta_pm25_ug_m3'],
        조건부연간회피사망=r['avoided_deaths']['central'],
        역학계수낮음=r['avoided_deaths']['low'], 역학계수높음=r['avoided_deaths']['high'],
        조건부연간편익_백만원2024가격=r['benefit_pv_million_krw']['central']) for r in result['rows']]


def export(result, observations):
    records=rows(result)
    out=io.StringIO();writer=csv.DictWriter(out,fieldnames=list(records[0]));writer.writeheader();writer.writerows(records)
    def table(data):
        return '<table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in data[0])+'</tr>'+''.join(
            '<tr>'+''.join('<td>'+escape(f'{v:,.3f}' if isinstance(v,float) else str(v))+'</td>' for v in row.values())+'</tr>' for row in data)+'</table>'
    evidence=result['evidence']
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>지역 대기·건강 통합평가 근거</title><style>body{font-family:Arial,sans-serif;max-width:1100px;margin:40px auto;line-height:1.7;color:#203044}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:9px;border:1px solid #ccd5df;text-align:left}h1,h2{color:#183d48}.note{padding:18px;background:#fff2db}</style>'
    html+='<h1>지역 대기·건강 통합평가 근거</h1><p>'+escape(evidence['title'])+'</p>'
    html+='<p class="note">공개 화학모형 사례에 국내 건강자료를 이전한 조건부 계산입니다. 사용자가 질문한 신규 정책의 예측 또는 검증된 건강편익이 아닙니다. 2022 기상에서 나온 노출 감소가 2024 인구에 지속된다고 가정합니다.</p>'
    html+='<h2>권역별 조건부 계산</h2>'+table(records)
    html+='<h2>검증 수준</h2><p>원 연구의 462개 측정소 대조 성능을 보존했습니다. 원시 모사·관측 쌍을 확보하지 않아 독립 재검증은 하지 않았습니다. 건강 결과는 인과효과 관측 검증이 아닙니다.</p>'
    html+=table([dict(권역=r['region'],측정소=r['sites'],관측=r['observed_ug_m3'],모사=r['modeled_ug_m3'],NMB=r['nmb_pct'],NME=r['nme_pct'],R=r['r'],문헌기준충족=r['criteria_passed'],더엄격한목표충족=r['goal_passed']) for r in result['validation']])
    html+='<h2>가정·미확보 항목</h2><ul>'+''.join('<li>'+escape(x)+'</li>' for x in evidence['limitations']+result['limits'])+'</ul>'
    html+='<h2>과거 관측</h2><p>2019–2022년 공통 측정소 코드 213개의 설명용 집계. 48개월의 5권역 자료와 원본 지문은 JSON 파일에 포함됩니다. 공식 평균·인과효과가 아닙니다.</p>'
    html+='<h2>출처</h2><ul>'+''.join('<li><a href="'+escape(s['url'],quote=True)+'">'+escape(s.get('title',s['id']))+'</a></li>' for s in evidence['sources']+evidence['reused_sources'])+'</ul></html>'
    return dict(html=html,csv='\ufeff'+out.getvalue(),json=json.dumps(dict(result=result,observations=observations),ensure_ascii=False,indent=2,allow_nan=False))
