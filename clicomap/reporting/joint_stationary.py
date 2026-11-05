"""One reproducible joint record supplies both table and narrative exports."""
import csv
from html import escape
import io
import json

from clicomap.planning.joint_stationary import validate
from clicomap.planning.documents import dumps

DIRECTIONS=dict(reduction_within_bounds='입력 범위 내 감축',increase_within_bounds='입력 범위 내 증가',
                zero_within_boundary='명시한 경계에서 변화0',direction_unresolved='증감 방향 미확정',
                nonnegative_within_bounds='입력 범위 내 증가 없음 (변화0 포함)',
                nonpositive_within_bounds='입력 범위 내 감축 없음 (변화0 포함)',
                missing_required_boundary='필수 경계 확인 필요')


def _rows(doc):
    return [dict(발전원=r['scenario_label'],물질=r['pollutant'],순감축_점값_kg=r['reduction_kg'],
        순감축_하한_kg=None if r['reduction_bounds_kg'] is None else r['reduction_bounds_kg'][0],
        순감축_상한_kg=None if r['reduction_bounds_kg'] is None else r['reduction_bounds_kg'][1],
        판정=DIRECTIONS[r['direction']],방지전_현장잠재_kg=r['onsite_potential_replaced_kg'],
        현장계수근거=r['onsite_factor_source'],상류계수근거=r['grid_factor_source'],
        범위근거=r['bounds_basis'],미확보='; '.join(r['missing'])) for r in doc['species_ledger']]


def rows(doc):
    validate(doc)
    return _rows(doc)


def _csv(result):
    out=io.StringIO(newline='');writer=csv.writer(out)
    writer.writerow(result[0])
    for row in result:
        writer.writerow(json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v for v in row.values())
    return out.getvalue().encode('utf-8-sig')


def _html(doc,result):
    esc=lambda value:escape('확정값 없음' if value is None else str(value),quote=True)
    def table(values):
        keys=sorted(values[0])
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in keys)+'</tr>' for r in values)+'</table>'
    data=json.dumps(doc,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    costs=doc['costs']
    cost_row=dict(정책비_계산횟수=costs['policy_cost_count'],투자보고_원=costs['reported_investment_krw'],
        에너지차액_식재계산_원년=costs['reported_formula_energy_saving_krw_year'],
        실제설치_지급액_원=costs['actual_installation_payment_krw'],실제연간_유지운영비_원=costs['actual_annual_om_krw'],
        순현재비용_원=costs['net_present_cost_krw'],근거=costs['basis'])
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>공동 연소·전기화 평가</title>'
        '<style>body{font:15px/1.7 system-ui;color:#173338;max-width:1400px;margin:32px auto;padding:0 20px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #dbe5e5;padding:8px;text-align:left}th{background:#edf5f4}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'
        '<h1>'+esc(doc['title'])+' · 공동 배출 평가</h1><p>양수는 감축, 음수는 증가. 단위 kg/사례기간. 범위는 입력 경계의 부분식별 결과이며 통계적 신뢰구간이 아닙니다.</p>'
        '<h2>물질별 결과</h2>'+table(result)+'<h2>정책 비용 (한 번 계산)</h2>'+table([cost_row])+
        '<h2>자료·가정과 해석 범위</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in doc['conditions'])+'</ul>'+
        '<p>농도·건강편익과 실제 전체 운영비·정책 인과효과는 이 기록으로 확정하지 않습니다.</p>'+
        '<details><summary>원래 계산과 재현 기록</summary><pre>'+esc(data)+'</pre></details></html>')


def csv_report(doc):
    return _csv(rows(doc))


def html_report(doc):
    return _html(doc,rows(doc))


def exports(doc):
    """Validate the whole nested record once for one UI render's three files."""
    validate(doc)
    detail=_rows(doc)
    return dict(html=_html(doc,detail),csv=_csv(detail),json=dumps(doc),rows=detail)
