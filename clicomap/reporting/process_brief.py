"""A printable reference to the numbers and equations of one validated record."""

from collections import Counter
from html import escape
from math import fsum

from .worked_model import EquationValue, _matched, _n


HEADINGS = ('실제 적용값', '숫자를 대입한 식', '분석 화면 결과')
ROW_LIMITS = (5, 6, 5)
CURRENT_ROW_LIMIT = 8


def comparison_candidates(result):
    doc = result['document']
    if result['kind']!='comparison' or doc.get('kind')!='integrated_policy_comparison':
        return ()
    best = set(doc['best_ids'])
    return tuple(sorted((row for row in doc['candidates'] if row['id']!='baseline'),
                        key=lambda row:row['id'] not in best))


def _money(value):
    return f'{_n(value*100,4)}만원' if value is not None else '자료 미확보'


def _comparison_columns(result, candidate, displayed_species):
    from clicomap.planning.integrated_policy import annual_day_fraction, operating_dates, window

    doc = result['document']
    request = doc['request']
    parameters = next(row for row in request['candidates'] if row['id']==candidate['id'])
    primary = doc['primary_pollutant']
    species = list(dict.fromkeys((primary,*displayed_species)))[:2]
    ledger = {row['pollutant']: row for row in doc['species_ledger'] if row['candidate_id']==candidate['id']}
    start,end = window(request)
    short = request['group']=='short'
    duration = parameters['active_days'] if short else request['years']
    units = '일' if short else '년'
    initial,operating,savings = (parameters[key] for key in ('investment','operating','savings'))
    gross = candidate['gross_cost_million']
    net = candidate['net_present_cost_million']
    dates = operating_dates(request,parameters)
    counts = Counter((day.year,366 if day.is_leap_year else 365) for day in dates)
    day_share = ' + '.join(f'{count}/{length}' for (_,length),count in counts.items())
    inputs = [
        EquationValue('사업비 가정',f'초기비 {_money(initial)} · {units} 운영비 {_money(operating)} · {units} 절감액 {_money(savings)}'),
        EquationValue('시행 조건',f'{start}~{end} · 비용 집계 {duration}{units}'),
    ]
    equations = []
    outputs = [EquationValue(f"총지출 · {request['price_year']}년 가격",_money(gross))]
    if gross is None:
        equations.append(EquationValue('총지출', '초기비와 반복 운영비를 모두 확인하면 기간 합계를 산정합니다.'))
    else:
        cost = _matched('총지출',
                        f'{_n(initial*100,4)} + {_n(operating*100,4)} × {duration}',
                        initial*100+(operating*100)*duration,gross*100,'만원',4)
        equations.append(EquationValue(cost.label, cost.expression+' = '+cost.analysis_value))
    outputs.append(EquationValue('순현재비용',_money(net)))
    if request['budget_million'] is not None:
        budget_status = {'pass':'충족','fail':'초과','unknown':'비용 근거 필요'}[candidate['budget_status']]
        outputs.append(EquationValue('총지출 예산 판정',f"한도 {_money(request['budget_million'])} · {budget_status}"))
    if not short:
        inputs.append(EquationValue('비용 계산의 할인율',f"{_n(request['discount_pct'])}% · 순현재비용에 적용"))
    if net is not None:
        factor = duration if short else fsum((1+request['discount_pct']/100)**(-i) for i in range(1,duration+1))
        equation = _matched('순현재비용',f'{_n(initial*100,4)} + ({_n(operating*100,4)} − {_n(savings*100,4)}) × {_n(factor,6)}',
                            (initial+(operating-savings)*factor)*100,net*100,'만원',4)
        equations.append(EquationValue(equation.label,equation.expression+' ≈ '+equation.analysis_value))
    for pollutant in species:
        row = ledger[pollutant]
        entry = parameters['effects'][pollutant]
        stock = row['inventory_tpy']
        value = row['reduction_tonnes']
        ref = row['reference_tonnes']
        kind = row['method']
        if kind in ('rate','shared_activity'):
            rate = entry['reduction_pct']
            label = '공통 활동 감소 가정' if kind=='shared_activity' else '물질별 순감축 가정'
            inventory = f"CAPSS {request['base_year']}년 {_n(stock,6)} t/년" if stock is not None else '공표 소계 미확보'
            inputs.append(EquationValue(pollutant+' 기준과 적용률',f'{inventory} · {label} {_n(rate,6)}%'))
            if ref is not None:
                displaced = _matched(pollutant+'의 기간 기준',f'{_n(stock,6)} × ({day_share})',
                                     stock*annual_day_fraction(dates),ref,'t',6)
                equations.append(EquationValue(displaced.label,displaced.expression+' ≈ '+displaced.analysis_value))
                effect = _matched(pollutant+' 직접 배출 변화',f'{_n(ref,6)} × {_n(rate,6)} ÷ 100',
                                  ref*rate/100,value,'t',6)
                equations.append(EquationValue(effect.label,effect.expression+' ≈ '+effect.analysis_value))
            else:
                equations.append(EquationValue(pollutant+' 직접 배출 변화','공표 기준 배출 소계 확인 필요'))
        elif kind=='activity_factors':
            inputs.append(EquationValue(pollutant+' · 활동량과 계수',f"{len(entry['flows'])}개 흐름 · 같은 기간의 현장과 상류"))
            if value is not None:
                effect = _matched(pollutant+' 직접 배출 변화',f"{_n(ref,6)} − {_n(row['scenario_tonnes'],6)}",
                                  ref-row['scenario_tonnes'],value,'t',6)
                equations.append(EquationValue(effect.label,effect.expression+' ≈ '+effect.analysis_value))
            else:
                equations.append(EquationValue(pollutant+' 직접 배출 변화','기준 또는 대안의 활동량·배출계수 확인 필요'))
        else:
            equations.append(EquationValue(pollutant+' 직접 배출 변화',
                                           '명시한 변화 없음' if kind=='unaffected' else '물질별 직접 효과 근거 필요'))
        outputs.append(EquationValue(pollutant+' 순감축',f'{_n(value,6)} t' if value is not None else '산정 보류'))
    return inputs,equations,outputs


def create(result, revision, columns, *, candidate=None, displayed_species=()):
    """Use the same data in the preview and HTML. No answer generation or new input."""
    doc = result['document']
    request = doc.get('request') or {}
    region = request.get('region_name') or doc.get('region_name')
    title = result['title']
    note = '평가 범위와 자료의 구분은 같은 기록의 모형 구현에서 확인할 수 있습니다.'
    snapshot = doc.get('source_snapshot') or {}
    source_rows = snapshot.get('sources') if isinstance(snapshot,dict) else None
    source_links = dict.fromkeys((item['title'],item['url']) for item in source_rows or ()
                                if isinstance(item,dict) and isinstance(item.get('title'),str)
                                and isinstance(item.get('url'),str) and item['url'].startswith('https://'))
    operand_sources = {row['source'] for row in result.get('inputs',()) if isinstance(row.get('source'),str)}
    sources = tuple(sorted(source_links,key=lambda item:item[1] not in operand_sources))[:2]
    if candidate is not None:
        from .capss_basis import INDEX, RELEASES

        selected = next(row for row in comparison_candidates(result) if row['id']==candidate)
        columns = _comparison_columns(result,selected,displayed_species)
        title = selected['name']
        year = request['base_year']
        note = '집행비와 활동·감축 조건을 각각 입력한 비교입니다. 연간 기준 배출은 사용한 시행일에 균등 배분합니다. 주변 농도·건강 효과는 별도 평가입니다.'
        sources = ((f'CAPSS {year}년 공표 배출량 통계',RELEASES.get(year,('',INDEX))[1]),)
    shown = []
    for rows,limit in zip(columns,ROW_LIMITS,strict=True):
        compact = []
        length = 0
        for row in rows[:limit]:
            needed = len(row.label)+len(row.expression)
            if needed<=155 and length+needed<=410:
                compact.append(row)
                length += needed
        shown.append(compact)
    if any(len(subset)!=len(original) for subset,original in zip(shown,columns,strict=True)):
        note += ' 나머지 항목은 전체 계산 기록에서 확인할 수 있습니다.'
    return dict(title=title,region=region,revision=revision,seal=result['seal'],columns=shown,note=note,sources=sources)


def proof_markup(columns, headings=HEADINGS, *, compact=False):
    rendered = []
    for title,rows in zip(headings,columns,strict=True):
        entries = []
        for row in rows:
            lines = '<br>'.join(escape(line) for line in row.expression.split('\n'))
            entries.append(f'<div><dt>{escape(row.label)}</dt><dd>{lines}</dd></div>')
        rendered.append(f'<section><h4>{escape(title)}</h4><dl>{"".join(entries)}</dl></section>')
    labels = tuple(row.label for row in columns[0])
    aligned = (bool(labels) and len(labels)==len(set(labels))
               and all(tuple(row.label for row in rows)==labels for rows in columns[1:]))
    grid = f' data-aligned style="--cw-proof-rows:{len(labels)+1}"' if aligned else ''
    density = ' data-compact' if compact else ''
    return '<div class="cw-calculation-record" aria-label="계산 기록 한눈에 보기"'+grid+density+'>'+''.join(rendered)+'</div>'


def compact_current_columns(columns):
    """Keep the equations and values keyed to the first visible results together."""
    lists = tuple(list(rows) for rows in columns)
    if not any(len(rows)>CURRENT_ROW_LIMIT for rows in lists):
        return lists
    inputs,equations,outputs = lists
    outputs = outputs[:CURRENT_ROW_LIMIT]
    labels = {row.label for row in outputs}

    def related(rows):
        if len(rows)<=CURRENT_ROW_LIMIT:
            return rows
        return sorted(rows,key=lambda row:row.label not in labels)[:CURRENT_ROW_LIMIT]

    return related(inputs),related(equations),outputs


def identity(report):
    return ' · '.join(filter(None,(report['region'],f"계산 기록 #{report['revision']}",report['seal'][:12])))


def html(report):
    title = escape(report['title'])
    links = ' · '.join(f'<a href="{escape(url,quote=True)}">{escape(label)}</a>' for label,url in report['sources'])
    return f'''<!doctype html>
<html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>회의용 계산 요약 · {title}</title>
<style>
@page {{ size: A4 landscape; margin: 12mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 24px auto; padding: 0 18px; max-width: 1050px; color: #1c2422; background: #fff;
       font: 14px/1.42 system-ui, "Malgun Gothic", sans-serif; }}
header {{ border-bottom: 2px solid #37594e; padding-bottom: 10px; margin-bottom: 16px; }}
h1 {{ margin: 0 0 4px; font-size: 21px; }}
p {{ margin: 0; }}
.cw-calculation-record {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }}
section {{ min-width: 0; border: 1px solid #ccd3cf; padding: 8px; break-inside: avoid; }}
h4 {{ margin: 0; }}
dl {{ margin: 4px 0 0; }}
dl div {{ border-top: 1px solid #e1e5e2; padding: 6px 0; }}
dt {{ font-weight: 650; }}
dd {{ margin: 2px 0 0; overflow-wrap: anywhere; }}
footer {{ margin-top: 12px; font-size: 12px; }}
footer p + p {{ margin-top: 4px; }}
footer a {{ color: #264f44; }}
@media screen and (max-width: 700px) {{ .cw-calculation-record {{ grid-template-columns: 1fr; }} }}
@media print {{ body {{ margin: 0; padding: 0; font-size: 10pt; }} }}
</style>
<header><h1>{title} · 회의용 계산 요약</h1><p>{escape(identity(report))}</p></header>
{proof_markup(report['columns'])}
<footer><p>{escape(report['note'])}</p>{f'<p>{links}</p>' if links else ''}</footer>
</html>'''
