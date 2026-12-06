"""Compare one industrial scenario across every district of a municipality."""

from math import fsum, isfinite

from clicomap.data_access.capss_reference import select_group_reference
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.scenarios.regional import POLICY_SECTORS

from .capss_basis import INDEX, RELEASES
from .worked_model import EquationValue, _n


KIND = 'industrial_city'
SECTORS = tuple(POLICY_SECTORS['industrial_control'])
SCOPES = {'all':SECTORS,'manufacturing':('제조업 연소',),'energy':('에너지산업 연소',),'process':('생산공정',)}
LABELS = {key:'산업 3개 부문 전체' if key=='all' else value[0] for key,value in SCOPES.items()}
CHOICES = {key:label+'로 검토' for key,label in LABELS.items()}
GEOGRAPHY = {'경기도 수원시':'https://www.suwon.go.kr/sw-www/www05/www05-01/www05-01-08.jsp'}
SEMS = 'https://capss.air.go.kr/contents/view.do?contentsId=7&menuId=37'
METHOD = '구·부문별 CAPSS 공표 배출을 합하고, 지정한 현재 배출 비중과 추가 순감축률을 적용합니다.'


def inventory(resources, fields):
    districts = fields.get('city',{}).get('districts',[])
    return select_group_reference(resources,[row['code'] for row in districts],SECTORS,fields.get('year'))


def _records(districts, reference):
    sources = reference['source']
    if not sources:
        return {}
    year = reference['year']
    if len(sources)!=len(districts) or year not in reference['years'] or any(s['version']!=sources[0]['version'] for s in sources):
        raise ValueError('모든 구에 동일한 CAPSS 기준연도와 판본이 필요합니다.')
    records = {}
    for district,source in zip(districts,sources):
        for cell in source['baseline']:
            key = str(cell['sgg_code']),cell['sector']
            if key in records or key[0]!=district['code'] or key[1] not in SECTORS or cell['year']!=year:
                raise ValueError('구·부문·연도별 자료가 중복되거나 일치하지 않습니다.')
            records[key] = cell
    return records


def _params(fields):
    keys = ('coverage','net','direct')
    for key in keys:
        if key in fields and (type(fields[key]) not in (int,float) or not isfinite(fields[key]) or not 0<=fields[key]<=100):
            raise ValueError('대상 배출 비중과 추가 순감축률은 0~100% 범위여야 합니다.')
    if 'direct' in fields and fields.keys()&{'coverage','net'}:
        raise ValueError('부문 전체에 대한 순감축률 또는 대상 비중과 대상 순감축률 중 하나만 알려주세요.')
    if 'scope' not in fields:
        return None
    if 'direct' in fields:
        return fields['direct']/100
    if {'coverage','net'}<=fields.keys():
        return fields['coverage']/100*fields['net']/100
    return None


def assess(fields, reference):
    city = fields.get('city',{})
    districts = city.get('districts',[])
    if city and (len(districts)<2 or len({row['code'] for row in districts})!=len(districts)):
        raise ValueError('서로 다른 두 구 이상이 있는 도시의 행정구 목록이 필요합니다.')
    scope = fields.get('scope','all')
    pollutant = fields.get('pollutant','NOx')
    years = fields.get('years',1)
    if type(years) is not int or not 1<=years<=10:
        raise ValueError('같은 조건이 유지되는 평가기간은 1~10년 정수로 알려주세요.')
    fraction = _params(fields)
    records = _records(districts,reference)
    key = SPECIES[pollutant]
    available = {sector:sum(records.get((d['code'],sector),{}).get(key) is not None for d in districts) for sector in SECTORS}
    rows = []
    for district in districts:
        values = {}
        blank = {}
        for sector in SCOPES[scope]:
            cell = records.get((district['code'],sector),{})
            value = cell.get(key)
            if value is not None and (type(value) not in (int,float) or not isfinite(value) or value<0):
                raise ValueError('배출 공표값은 0 이상이거나 결측이어야 합니다.')
            values[sector] = value
            blank[sector] = cell.get(key+'_blank_cells')
        kept = [value for value in values.values() if value is not None]
        subtotal = fsum(kept) if kept else None
        complete = len(kept)==len(values)
        effect = subtotal*fraction*years if subtotal is not None and fraction is not None else None
        rows.append(dict(district=district['name'],values=values,blank=blank,subtotal=subtotal,
                         complete=complete,effect=effect,known=len(kept)))
    covered = [row['subtotal'] for row in rows if row['subtotal'] is not None]
    total_cells = len(districts)*len(SCOPES[scope])
    cells_found = sum(row['known'] for row in rows)
    observed = fsum(covered) if covered else None
    complete = total_cells>0 and cells_found==total_cells
    return dict(scope=scope,years=years,pollutant=pollutant,reported=observed,complete=complete,rows=rows,
                total_effect=observed*fraction*years if observed is not None and fraction is not None else None,
                available=available,rate=fraction,counts=[cells_found,total_cells])


def missing(fields, reference, work):
    if 'city' not in fields:
        return ['city'],'구별 합계를 확인할 시도와 도시를 알려주세요.',[]
    if not reference['source']:
        years = ', '.join(str(year) for year in reference['years'])
        return ['year'],(f'이 도시의 모든 구에 공통인 CAPSS 자료는 {years}년입니다. 어느 연도를 사용할까요?'
                         if years else '모든 구에 공통으로 쓰는 CAPSS 원장을 확인해야 합니다.'),[]
    if 'scope' not in fields:
        options = [CHOICES[k] for k in ('manufacturing','energy','process') if work['available'][SCOPES[k][0]]]
        return ['scope'],'방지시설을 검토할 배출 부문을 골라주세요.',[*options,CHOICES['all']]
    if work['reported'] is None:
        return ['scope'],'선택한 부문·물질에 공개값이 없습니다. 다른 부문이나 물질을 확인할 수 있습니다.',[]
    if work['rate'] is None:
        keys = [key for key in ('coverage','net') if key not in fields]
        return keys,'현재 배출 중 대상 비중과 대상 배출의 추가 순감축률을 알려주세요. 전체 부문의 순감축률을 직접 입력해도 됩니다.',[]
    return [],None,[]


def shown(value):
    return f'{value:.4g}' if 0<abs(value)<1 else _n(value)


def build(fields,reference,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields,reference)
    city = fields.get('city',{}).get('name','시 전체')
    scope = LABELS[work['scope']]
    pollutant = work['pollutant']
    year = reference['year']
    found,expected = work['counts']
    summary = f'{city}의 구별 공표 소계와 같은 기준의 시 합계를 확인합니다.'
    inputs = [_input('대상 도시',city)] if 'city' in fields else []
    metrics, table = [],[]
    if reference['source']:
        inputs.extend([_input('공통 배출 기준연도',year,'년','CAPSS 공표 산정 소계'),
                       _input('배출원 범위',scope,'','사용자 선택' if 'scope' in fields else '산업 범위 미리보기'),
                       _input('표시 물질',pollutant,'','사용자 선택' if 'pollutant' in fields else '미리보기 기본 물질')])
        summary = (f'{city} CAPSS {year}년 {scope} {pollutant}의 구·부문별 공표값은 '
                   f'{expected}개 중 {found}개 확인했습니다.')
        common = [name for name,num in work['available'].items() if num==len(work['rows'])]
        if 'scope' not in fields and common:
            summary += f" 모든 구에 공표값이 있는 부문은 {', '.join(common)}입니다."
    if work['reported'] is not None:
        label = '시 전체 · 선택 부문 기준 배출' if work['complete'] else '확인한 구·부문 기준 배출 부분합'
        metrics.append(_metric(label,work['reported'],'t/년','CAPSS 공표 소계'))
        summary += f" {label}은 {shown(work['reported'])}t/년입니다."
        if not work['complete']:
            summary += ' 전체 합계는 자료가 빠진 구 또는 부문을 확인할 때까지 보류합니다.'
    if work['rate'] is not None:
        for key,label in (('direct','부문 전체 순감축률'),('coverage','현재 배출 중 대상 비중'),('net','대상 배출의 추가 순감축률')):
            if key in fields:
                inputs.append(_input(label,fields[key],'%','사용자 시나리오'))
        inputs.append(_input('동일 조건 유지 평가기간',work['years'],'년','사용자 입력' if 'years' in fields else '연간 추정'))
        if work['total_effect'] is not None:
            label = '시 전체 · 선택 부문 조건부 감축' if work['complete'] else '확인한 구·부문의 조건부 감축'
            unit = 't/년' if work['years']==1 else f't/{work["years"]}년'
            metrics.insert(0,_metric(label,work['total_effect'],unit,'공표 배출량과 사용자가 지정한 가정'))
            summary = f"{city} {scope} {pollutant}의 {label}은 {shown(work['total_effect'])}{unit}입니다. "+summary
    if reference['source']:
        for row in work['rows']:
            table.append({'구':row['district'],**{key+'(t/년)':value for key,value in row['values'].items()},
                          '확인 소계(t/년)':row['subtotal'],'도시 합산 조건':'선택 범위 모두 확인' if row['complete'] else '선택 범위 일부 결측',
                          '조건부 감축(t)':row['effect'],
                          '공표 상세 빈칸':', '.join(f'{name} {count}개' for name,count in row['blank'].items() if count is not None) or '미표기'})
    url = RELEASES.get(year,(None,INDEX))[1]
    sources = [dict(title='국가미세먼지정보센터 CAPSS 공표 자료',url=url),
               dict(title='사업장 조사 및 방지시설 운영자료 항목',url=SEMS)]
    if reference['source'] and (file:=reference['source'][0]['version'].get('source_url')):
        sources.append(dict(title='계산 원장',url=file))
    if city in GEOGRAPHY:
        sources.append(dict(title='수원시 행정구역',url=GEOGRAPHY[city]))
    return _envelope(KIND,'시 전체 산업 방지시설 직접 배출 비교',summary,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
                     ['CAPSS는 기존 방지시설이 반영된 연간 공표 배출입니다. 대상 비중은 배출량 기준이며, 추가 순감축률에는 기존 방지 후 배출에서 더 줄어드는 비율을 입력합니다.',
                      '가정은 선택한 물질·부문의 각 구에 동일하게 적용합니다. 다년 총량은 같은 배출과 효과가 매년 유지된다고 둔 조건부 합계입니다.',
                      '공표되지 않은 부문과 기록된 0을 구분합니다. 대기농도·건강·실제 설치 효과에는 사업장 가동·농도·유량 자료가 필요합니다.'],
                     adapter_request=dict(fields=fields,reference=reference,question=question),tables={'구별 공표 배출과 감축 기여':table} if table else {})


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('도시·구별 저장 값과 과거 계산이 일치하지 않습니다.')


def columns(result):
    fields,reference = (result['adapter_request'][key] for key in ('fields','reference'))
    work = result['document']['work']
    city = fields.get('city',{}).get('name','시 전체')
    inputs = [EquationValue(city,f"{LABELS[work['scope']]} · {work['pollutant']}")]
    if reference['source']:
        count,total = work['counts']
        inputs.append(EquationValue('CAPSS 공표 기준',f"CAPSS {reference['year']}년 · {len(work['rows'])}개 구 · {count}/{total}개 자료"))
    rows = work['rows']
    if rows and reference['source']:
        values = ' · '.join(f"{row['district']} {shown(row['subtotal'])}t" if row['subtotal'] is not None else
                            f"{row['district']} 공표값 없음" for row in rows[:5])
        inputs.append(EquationValue('구별 공표 소계(t/년)',values+(' · 전체 표 참조' if len(rows)>5 else '')))
    steps,outputs = [],[]
    if (reported:=work['reported']) is not None:
        terms = [shown(row['subtotal']) for row in rows if row['subtotal'] is not None]
        expression = ' + '.join(terms[:5])+(' + 나머지 구' if len(terms)>5 else '')
        steps.append(EquationValue('도시 합계' if work['complete'] else '공개 확인분만 합산',f'{expression} ≈ {shown(reported)}t/년'))
    if work['rate'] is not None and work['total_effect'] is not None:
        factor = _n(fields['direct'])+'%' if 'direct' in fields else f"{_n(fields['coverage'])}% × {_n(fields['net'])}%"
        inputs.append(EquationValue('사용자 가정',f"{factor} · {work['years']}년"))
        steps.append(EquationValue('조건부 감축',f"{shown(reported)}t/년 × {factor} × {work['years']}년 ≈ {shown(work['total_effect'])}t"))
        contributions = [f"{row['district']} {shown(row['effect'])}t" for row in rows if row['effect'] is not None]
        outputs.append(EquationValue('구별 감축 기여',' · '.join(contributions[:5])+(' · 전체 표 참조' if len(contributions)>5 else '')))
    outputs[0:0] = [EquationValue(row['label'],f"{shown(row['value'])} {row['unit']}") for row in result['metrics']]
    if prompt:=missing(fields,reference,work)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return inputs, steps or [EquationValue('구·부문 합산','같은 판본과 연도의 물질별 공표값을 모아 합산합니다.')], outputs
