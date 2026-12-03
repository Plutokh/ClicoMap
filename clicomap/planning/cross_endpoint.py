"""Compare two policy budgets without merging incompatible outcomes."""

from math import isfinite

from .policy_workspace import cashflow


POLICIES = {'road': '노면 청소', 'vehicle': '저공해차 지원'}
SCOPES = {'local': '지자체 부담', 'public': '전체 공공 부담', 'project': '사업 전체 지출'}
FOCUSES = {'mass': '직접 배출 감축', 'exposure': '주민 노출', 'cost': '비용 먼저'}
BASE_LABELS = {'years': ('비교 기간','년'), 'discount': ('실질 할인율','%'), 'price_year': ('불변가격 기준연도','년')}
PLAN_LABELS = {
    'initial': ('초기 지출','원'), 'annual': ('연간 지출','원/년'), 'pv': ('비용 현재가치','원'),
    'mass_y': ('연간 직접 감축','kg/년'), 'mass_total': ('기간 누적 직접 감축','kg'),
    'mass_species': ('직접 배출 물질',''), 'delta_exposure': ('연평균 노출 농도 감소','µg/m³'),
    'population': ('평가 인구','명'), 'exposure_species': ('노출 평가 물질',''),
    'benefit': ('입력한 편익 현재가치','원'),
}
MASS_SPECIES = {'PM2.5','PM10','NOx','SOx','VOC','NH3','CO'}
EXPOSURE_SPECIES = {'PM2.5','PM10','NO2','SO2','O3','CO'}
BOUNDARIES = {'mass_boundary','exposure_boundary'}
FLAGS = BOUNDARIES | {'transfer_review','missing_benefits'}


def field_spec(key):
    policy,sep,item=key.partition('_')
    if sep and policy in POLICIES and item in PLAN_LABELS:
        title,unit=PLAN_LABELS[item]
        return POLICIES[policy]+' '+title,unit
    return BASE_LABELS.get(key,(key,''))


def validate(fields):
    for key,value in fields.items():
        policy,_,item=key.partition('_')
        if key in FLAGS:
            if type(value) is not bool or key not in BOUNDARIES and not value:
                raise ValueError('적용할 비교 범위를 확인해 주세요.')
        elif key in ('region','region_name','geo','scope','focus') or policy in POLICIES and item.endswith('_species'):
            allowed={'geo':{'assumed_city','district'},'scope':SCOPES,'focus':FOCUSES,
                     'mass_species':MASS_SPECIES,'exposure_species':EXPOSURE_SPECIES}
            enum=allowed.get(key,allowed.get(item))
            if not isinstance(value,str) or not value.strip() or enum is not None and value not in enum:
                raise ValueError('지역·비용 범위 또는 평가 물질을 확인해 주세요.')
        else:
            if key not in BASE_LABELS and (policy not in POLICIES or item not in PLAN_LABELS):
                raise ValueError('지원되는 정책 비용·성과 입력인지 확인해 주세요.')
            ranged={'years':(1,50),'discount':(0,100),'price_year':(1900,2200),
                    'population':(1,100_000_000),'delta_exposure':(-1e5,1e5),'mass_y':(-1e9,1e9),'mass_total':(-1e12,1e12)}
            low,upper=ranged.get(key,ranged.get(item,(0,1e14)))
            if type(value) not in (int,float) or not isfinite(value) or not low<=value<=upper:
                raise ValueError(field_spec(key)[0]+'의 범위와 단위를 확인해 주세요.')
            if (key in ('years','price_year') or policy in POLICIES and item=='population') and int(value)!=value:
                raise ValueError(field_spec(key)[0]+'은 정수로 알려주세요.')
    for policy,name in POLICIES.items():
        values={key[len(policy)+1:] for key in fields if key.startswith(policy+'_')}
        if 'pv' in values and {'initial','annual'}.intersection(values):
            raise ValueError(name+'의 직접 입력 현재가치와 항목별 지출 중 하나를 선택해 주세요.')
        if {'mass_y','mass_total'} <= values:
            raise ValueError(name+'의 연간 감축량과 기간 누계 중 하나를 선택해 주세요.')


def update(previous,changes):
    """Replace contradictory bases and invalidate figures tied to a changed frame."""
    values={**previous,**changes}
    dirty={key for key in ('years','discount','price_year','scope') if key in changes and key in previous and previous[key]!=changes[key]}
    for policy in POLICIES:
        p=policy+'_'
        direct=p+'pv'
        series={p+'initial',p+'annual'}
        if direct in changes and not series.intersection(changes):
            for key in series:
                values.pop(key,None)
        elif series.intersection(changes) and direct not in changes:
            values.pop(direct,None)
        for field,context in (('pv',dirty),('benefit',dirty-{'scope'}),('mass_total',dirty&{'years'})):
            if context and p+field not in changes:
                values.pop(p+field,None)
        if 'scope' in dirty:
            for field in series:
                if field not in changes:
                    values.pop(field,None)
        for left,right in ((p+'mass_y',p+'mass_total'),(p+'mass_total',p+'mass_y')):
            if left in changes and right not in changes:
                values.pop(right,None)
        for slot,deps in (('mass_species',('mass_y','mass_total')),('exposure_species',('delta_exposure',))):
            key=p+slot
            if key in previous and key in changes and previous[key]!=changes[key]:
                flag=slot.replace('_species','_boundary')
                if flag not in changes:
                    values.pop(flag,None)
                for dep in deps:
                    if p+dep not in changes:
                        values.pop(p+dep,None)
        if p+'population' in changes and p+'population' in previous and previous[p+'population']!=changes[p+'population']:
            if 'exposure_boundary' not in changes:
                values.pop('exposure_boundary',None)
    if 'years' in dirty:
        for flag in BOUNDARIES-changes.keys():
            values.pop(flag,None)
    return values


def funding(fields,values):
    if not {'years','discount','price_year','scope'} <= fields.keys():
        return None
    if 'pv' in values:
        return {'method':'direct','value':values['pv']}
    if not {'initial','annual'} <= values.keys():
        return None
    r=fields['discount']/100
    rows=[dict(year=t,cost_krw=values['initial'] if t==0 else values['annual'],receipts_krw=0,
               evidence='가정',source='사용자가 지정한 비용 범위') for t in range(int(fields['years'])+1)]
    data=cashflow(rows,r,fields['price_year'],'공공 예산' if fields['scope'] in ('local','public') else '민간 사업')
    return {'method':'discounted','value':data['pv_cost_krw'],'rows':data['rows']}


def evaluate(fields):
    validate(fields)
    rows={}
    years=fields.get('years')
    for policy,title in POLICIES.items():
        p=policy+'_'
        values={key[len(p):]:value for key,value in fields.items() if key.startswith(p)}
        cost=funding(fields,values)
        mass,exposure=None,None
        if 'mass_species' in values and years is not None:
            mass=values.get('mass_total',values['mass_y']*years if 'mass_y' in values else None)
        if {'delta_exposure','population','exposure_species'} <= values.keys() and years is not None:
            exposure=values['delta_exposure']*values['population']*years
        metrics={'mass': mass, 'exposure':exposure}
        ratios={key:cost['value']/value if cost and value is not None and value>0 else None for key,value in metrics.items()}
        rows[policy]=dict(title=title,values=values,cost=cost,metrics=metrics,ratios=ratios,
                          benefit=values.get('benefit') if {'years','price_year','discount'} <= fields.keys() else None)
    first,second=rows.values()
    focus=fields.get('focus','mass')
    cost_gap=second['cost']['value']-first['cost']['value'] if first['cost'] and second['cost'] else None
    order=None
    if focus!='cost':
        tag=focus+'_species'
        a,b=(row['values'].get(tag) for row in rows.values())
        if all(row['ratios'][focus] is not None for row in rows.values()):
            if a!=b:
                condition='평가 물질이 달라 효과 단가의 공통 순위는 보류합니다.'
            elif fields.get(focus+'_boundary') is False:
                condition='기준선 또는 평가 경계가 달라 효과 단가의 공통 순위는 보류합니다.'
            elif not fields.get(focus+'_boundary'):
                condition='같은 기준선·평가 경계인지 확인하면 효과 단가를 비교할 수 있습니다.'
            else:
                av,bv=(row['ratios'][focus] for row in rows.values())
                order='equal' if abs(av-bv)<1e-8 else 'road' if av<bv else 'vehicle'
                condition='입력한 공통 지표 및 경계에 한해 효과 단가를 비교했습니다.'
        else:
            condition='효과 단가에는 각 사업의 비교 기간 비용과 양의 감축량이 필요합니다.'
    else:
        condition='비용과 성과를 각 열에 표시합니다.'
    return dict(rows=rows,focus=focus,cost_gap=cost_gap,order=order,condition=condition)
