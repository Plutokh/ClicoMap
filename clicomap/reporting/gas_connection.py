"""Show residential connection costs, source limits and arithmetic together."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.gas_connection import FIELDS, JECHON, KIND, ORDINANCE_CAP, ORDINANCE_SHARE, assess
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


ORDINANCE = dict(title='제천시 도시가스 공급사업 보조금 지원 조례 · 제5–7조',
                 url='https://www.law.go.kr/LSW/ordinInfoP.do?chrClsCd=010202&gubun=ELIS&ordinSeq=1936785')
SUPPLIER = dict(title='충청에너지서비스 · 공급 검토·시설분담금 통지 절차',
                url='https://www.skens.com/cheongju/content/view.do?cate=service&m1=supplyaskcharge')
METHOD = '신규 가구에 공용 배관비를 배분하고, 단열은 시공 가구와 거주·공실의 난방 수요를 구분합니다.'
LIMITS = ['기존 연결 동수는 가구 수와 단위가 다릅니다. 신규 연결에 드는 주민 부담 배관 견적을 따로 사용합니다.',
          '변경 후 배관이 같다고 명시한 경우에만 같은 공용 고정비를 나눕니다. 공급사의 새 견적은 변경안 금액으로 대입합니다.',
          '시 지원 상한은 확인한 적격 추가 시설분담금에만 적용하는 시나리오입니다. 공급사·지자체의 선정 및 확정액은 별도입니다.',
          '연료비는 사용량 항목만 계산합니다. 가스 기본료·부가세·할인, 다른 연료·전력의 배출과 건강편익은 별도입니다.']


def _row(label,value,unit,term,basis):
    return dict(label=label,value=value,unit=unit,expression=f'{term} = {n(value)} {unit}',basis=basis)


def _cost_rows(f,w):
    construction, split, support = [], [], []
    for key,label,term in (
        ('connection','기준안 가스 연결 주민 공사비',lambda:f"{n(f['shared'])} + {n(f['homes'])} × {n(f['in_home'])}"),
        ('insulation','단열 시공 총공사비',lambda:f"{n(f['insulated'])} × {n(f['ins_capex'])}"),
    ):
        if w[key] is not None:
            construction.append(_row(label,w[key],'원',term(),'신규 구간과 단열 시공의 입력 비용'))
    if w['ins_opex'] is not None and 'gas_opex' in f:
        construction.append(_row('연간 유지관리비 차이 · 단열−배관',w['ins_opex']-f['gas_opex'],'원/년',
                                 f"{n(f['insulated'])} × {n(f['ins_opex'])} − {n(f['gas_opex'])}",'두 사업의 입력 사업 규모에서 연료비 제외'))
    if w['ins_opex'] is not None:
        construction.append(_row('단열 연간 유지관리비',w['ins_opex'],'원/년',
                                 f"{n(f['insulated'])} × {n(f['ins_opex'])}",'단열 시공 가구의 관리비'))
    if 'gas_opex' in f:
        construction.append(_row('공용 배관 연간 유지관리비',f['gas_opex'],'원/년',n(f['gas_opex']),'연료비와 별도인 사용자 입력'))
    if w['split'] is not None:
        split.append(_row('기준안 가구당 공용 배관비',w['split'],'원/가구',f"{n(f['shared'])} ÷ {n(f['homes'])}",'신규 연결 가구 균등 배분'))
    if w['alt_split'] is not None:
        split.append(_row('변경안 가구당 공용 배관비',w['alt_split'],'원/가구',f"{n(w['alt_fixed'])} ÷ {n(f['revised_homes'])}",
                          '변경안 견적 입력' if 'revised_shared' in f else '공용 배관비가 동일하다는 입력 가정'))
    if w['split'] is not None and w['alt_split'] is not None:
        increase = w['alt_split']-w['split']
        split.append(_row('가구당 부담 증감 · 변경−기준',increase,'원/가구',f"{n(w['alt_split'])} − {n(w['split'])}",'양수는 가구당 부담 증가'))
    if 'awarded' in f:
        support.append(_row('가스 연결 확정 시 지원 총액',f['awarded'],'원',n(f['awarded']),'사용자가 알려준 확정 총액'))
    if w['house'] is not None:
        support.append(_row('가스 연결 주민 초기 부담',w['house'],'원',f"{n(w['connection'])} − {n(f['awarded'])}",'공사비 중 입력한 시 지원 차감'))
    if w['ceiling'] is not None:
        support.append(_row('제천 조례 지원 상한 시나리오',w['ceiling'],'원',
                            f"min({n(f['eligible_charge'])} × {n(ORDINANCE_SHARE*100)}%, {n(ORDINANCE_CAP)}) × {n(f['eligible_homes'])}",
                            '적격 분담금과 가구별 산정 단위를 확인한 경우의 상한 추정'))
    if w['house_min'] is not None:
        support.append(_row('조례 상한 가정의 주민 초기 부담 하한',w['house_min'],'원',
                            f"{n(w['connection'])} − {n(w['ceiling'])}",'확정 지원이 없을 때만 표시하는 상한 시나리오'))
    if 'ins_awarded' in f:
        support.append(_row('단열 확정 지원 총액',f['ins_awarded'],'원',n(f['ins_awarded']),'사용자가 알려준 확정 총액'))
    if w['ins_house'] is not None:
        support.append(_row('단열 주민 초기 부담',w['ins_house'],'원',f"{n(w['insulation'])} − {n(f['ins_awarded'])}",'공사비 중 입력한 단열 지원 차감'))
    return construction,split,support


def _heat_rows(f,w):
    stock, heat, fuel = [], [], []
    if w['occupied'] is not None:
        stock.append(_row('난방 수요의 거주 가구',w['occupied'],'가구',f"{n(f['insulated'])} − {n(f['vacant'])}",'공실도 단열 시공 물량에는 남겨 둠'))
    if w['heat'] is not None:
        terms = [f"{n(count)} × {n(f[key])}" for count,key in ((w['occupied'],'occupied_heat'),(f['vacant'],'vacant_heat')) if count]
        heat.append(_row('거주·공실 합산 연간 유효 난방열',w['heat'],'kWh/년',' + '.join(terms) or '0','가구군별 입력값으로 열수요 합산'))
    if w['reduced'] is not None:
        heat.append(_row('단열 연간 유효 난방열 절감',w['reduced'],'kWh/년',f"{n(w['heat'])} × {n(f['loss'])}%",'동일 거주 조건의 모형 감축'))
    if w['ins_saving'] is not None:
        fuel.append(_row('단열만 연간 연료비 절감',w['ins_saving'],'원/년',
                         f"{n(w['reduced'])} ÷ {n(f['old_eta'])}% × {n(f['old_price'])}",'단열 대상의 기존 연료와 효율 유지'))
    if w['gas'] is not None and w['old'] is not None:
        fuel.append(_row('가스 연결만 연간 연료비 절감',w['old']-w['gas'],'원/년',
                         f"{n(w['old'])} − {n(w['heat'])} ÷ {n(f['gas_eta'])}% × 3.6 × {n(f['gas_price'])}",
                         '신규 연결과 단열의 기준안 동일 가구를 명시한 조건'))
    if w['both'] is not None and w['old'] is not None:
        fuel.append(_row('연결·단열 동시 연간 연료비 절감',w['old']-w['both'],'원/년',
                         f"{n(w['old'])} − ({n(w['heat'])} − {n(w['reduced'])}) ÷ {n(f['gas_eta'])}% × 3.6 × {n(f['gas_price'])}",
                         '같은 가구의 열수요 절감과 연료 전환을 한 번씩 적용'))
    return stock,heat,fuel


def build(fields, question, pending=None):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    construction, split, support = _cost_rows(fields,work)
    stock, heat, fuel = _heat_rows(fields,work)
    focus = fields.get('focus','cost')
    groups = {'cost':(construction,split,support,fuel,stock,heat), 'split':(split,construction,support,fuel,stock,heat),
              'vacancy':(stock,heat,fuel,construction,split,support), 'support':(support[:2],fuel[::-1],support[2:],construction,split,stock,heat)}
    rows = [row for group in groups[focus] for row in group]
    rate = fields.get('gas_reference')
    inputs = [_input(label,fields[key],unit,f"{rate['effective_date']} {rate['area']} 공표단가 고정 · 사용량 요금",
                     rate['sources'][1]['url']) if key=='gas_price' and rate
              else _input(label,fields[key],unit) for key,(label,unit) in FIELDS.items() if key in fields]
    sources = [SUPPLIER,ORDINANCE] if fields.get('region')==JECHON else []
    if rate:
        sources.extend(rate['sources'])
    if fields.get('ordinance'):
        inputs.extend((_input('제천 조례 분담금 지원 비율',ORDINANCE_SHARE*100,'%','공표 상한',ORDINANCE['url']),
                       _input('제천 조례 산정 단위 상한',ORDINANCE_CAP,'원','공표 상한',ORDINANCE['url'])))
    if 'revised_homes' in fields and fields.get('same_pipe'):
        inputs.append(_input('변경안 배관 조건','동일 공용 구간과 고정비','', '사용자 시나리오'))
    if fields.get('same_homes'):
        inputs.append(_input('연료비 비교군','기준 신규 연결 가구와 단열 가구가 동일','', '사용자 시나리오'))
    tables = {'숫자를 대입한 식':[{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]} if rows else {}
    metrics = [_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows[:3]]
    summary = ' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or METHOD
    return _envelope(KIND,'공동 도시가스 연결과 주택 단열',summary,metrics,rows,inputs,
                     dict(work=work,pending=pending,scope_pending=not rows,method=METHOD,source_snapshot=dict(sources=sources)),LIMITS,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    seal = fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('공동 도시가스 연결과 단열의 입력·결과가 일치하지 않습니다.')
    return result


def columns(result):
    groups = {}
    scopes = {'비용':('공사비','고정비','유지관리비','단가','지원','상한','분담금'), '난방':('난방열','효율','비교군'), '대상':()}
    for item in result['inputs']:
        label,value,unit = (item[key] for key in ('label','value','unit'))
        group = next(name for name,words in scopes.items() if not words or any(word in label for word in words))
        suffix = ' (공개)' if item['source'].startswith('https://') else ''
        groups.setdefault(group,[]).append(f'{label} {n(value) if type(value) in (int,float) else value}{unit}{suffix}')
    applied = [EquationValue(group,' · '.join(values)) for group,values in groups.items()]
    if not result['metrics']:
        return applied or [EquationValue('검토 범위',result['title'])], [EquationValue('수치 계산 보류',METHOD)], [
            EquationValue('확인할 조건',result['document']['pending'] or '확정 가구·현장 비용 또는 난방 수요')]
    return applied, [EquationValue(r['label'],r['expression']) for r in result['rows'][:3]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']]
