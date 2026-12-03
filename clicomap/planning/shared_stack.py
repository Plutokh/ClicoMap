"""Mass balance for two controls on partially shared baseline emissions."""

from math import fsum, isclose, isfinite

from clicomap.scenarios.emission_inventory import SPECIES


LABELS={
    'baseline':('기준 배출량','kg'), 'upper':('기준 배출량 상한','kg'), 'days':('공통 평가 기간','일'),
    'shared':('두 조치의 공통 대상','%'), 'a_only':('방지시설만의 대상','%'), 'b_only':('연료 전환만의 대상','%'),
    'a_scope':('방지시설의 전체 대상','%'), 'b_scope':('연료 전환의 전체 대상','%'),
    'a_eff':('방지시설 단독 감축률','%'), 'b_eff':('연료 전환 단독 감축률','%'),
    'a_after_b':('연료 전환 후 방지시설 감축률','%'), 'b_after_a':('방지시설 후 연료 전환 감축률','%'),
    'a_window':('방지시설 단독 기간의 기준 배출 비중','%'), 'b_window':('연료 전환 단독 기간의 기준 배출 비중','%'),
}
PERCENT=set(LABELS)-{'baseline','upper','days'}
OPERATIONS={'joint':'두 조치 병행', 'single':'평가기간 동안 한 조치만', 'alternating':'동시 가동 없이 교대', 'unresolved':'가동 제한 확인 중'}
NAMES={'a':'방지시설','b':'연료 전환'}
ORDERS={'ab':'방지시설 → 연료 전환','ba':'연료 전환 → 방지시설'}
CORE={'shared','a_eff','b_eff'}
SCOPE_FIELDS={'a_only','b_only','a_scope','b_scope'}
PHYSICAL=CORE|SCOPE_FIELDS|{'baseline','upper','a_after_b','b_after_a','a_window','b_window','baseline_source','upper_source',
                           'efficiency_source','window_basis_time','uniform_emissions'}
MASS_CONTEXT={'baseline','upper','baseline_source','upper_source','a_window','b_window','window_basis_time','uniform_emissions'}


def coverage(fields):
    """Partition the baseline, with inclusive and exclusive shares explicitly distinguished."""
    values={key:fields.get(key) for key in ('shared','a_only','b_only','a_scope','b_scope')}
    shared=values['shared']
    if shared is None:
        return None
    if (values['a_only'] is not None and values['a_scope'] is not None
            or values['b_only'] is not None and values['b_scope'] is not None):
        raise ValueError('대상 비중을 서로 겹치지 않는 몫 또는 공통 몫을 포함한 전체 대상 중 하나로 적어 주세요.')
    a=values['a_only'] if values['a_scope'] is None else values['a_scope']-shared
    b=values['b_only'] if values['b_scope'] is None else values['b_scope']-shared
    if any(item is not None and item<0 for item in (a,b)):
        raise ValueError('공통 대상 비중은 어느 조치의 전체 대상 비중보다 클 수 없습니다.')
    used=fsum(item for item in (shared,a,b) if item is not None)
    if used>100 and not isclose(used,100,rel_tol=0,abs_tol=1e-10):
        raise ValueError('공통과 두 단독 대상은 서로 겹치지 않는 몫이며 합계가 100%를 넘을 수 없습니다.')
    if a is None or b is None:
        return None
    return dict(shared=shared/100,a=a/100,b=b/100,unaffected=max(0.,100-used)/100)


def validate(fields):
    for key,value in fields.items():
        if key in LABELS:
            high=100 if key in PERCENT else 3660 if key=='days' else 1e12
            low=1 if key=='days' else 0
            if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high or key=='days' and int(value)!=value:
                raise ValueError(LABELS[key][0]+'의 값과 단위를 확인해 주세요.')
        elif key=='species' and value not in SPECIES:
            raise ValueError('CAPSS에 포함된 직접 배출 물질을 하나 알려주세요.')
        elif key=='operation' and value not in OPERATIONS or key=='order' and value not in ORDERS:
            raise ValueError('병행 또는 단독 가동 방식과 적용 순서를 확인해 주세요.')
        elif key=='scope' and value not in ('annual','period'):
            raise ValueError('기준 배출량의 평가 기간을 확인해 주세요.')
        elif key in ('same_throughput','review_evidence','compare_orders','uniform_emissions','window_basis_time') and type(value) is not bool:
            raise ValueError('원료 처리량과 적용 범위가 같은지 다시 확인해 주세요.')
    if {'baseline','upper'}<=fields.keys() and fields['baseline']>fields['upper']:
        raise ValueError('입력한 기준 배출량이 상한보다 큽니다. 같은 배출구·물질·기간과 단위인지 확인해 주세요.')
    if fields.get('a_window',0)+fields.get('b_window',0)>100+1e-10:
        raise ValueError('교대 운전의 서로 겹치지 않는 기준 배출 비중 합계는 100% 이하여야 합니다.')
    return coverage(fields)


def update(previous,changes):
    values={**previous,**changes}
    stale=set()
    if 'species' in changes and previous.get('species') and changes['species']!=previous['species']:
        stale|=PHYSICAL
    if any(key in previous and key in changes and previous[key]!=changes[key] for key in ('scope','days')):
        stale|=MASS_CONTEXT
    if changes.get('scope')=='annual':
        values.pop('days',None)
    if changes.get('operation') in ('joint','single','unresolved') and previous.get('operation')!=changes['operation']:
        stale|={'a_window','b_window','uniform_emissions','window_basis_time'}
    if 'window_basis_time' in changes and 'window_basis_time' in previous and changes['window_basis_time']!=previous['window_basis_time']:
        stale|={'a_window','b_window'}
    if values.pop('reuse_default_rates',False):
        stale|={'a_after_b','b_after_a'}
    for a,b in (('a_only','a_scope'),('b_only','b_scope')):
        if a in changes and b not in changes:
            stale.add(b)
        if b in changes and a not in changes:
            stale.add(a)
    for key,source in (('baseline','baseline_source'),('upper','upper_source'),('a_eff','efficiency_source'),
                       ('b_eff','efficiency_source'),('a_after_b','efficiency_source'),('b_after_a','efficiency_source')):
        if key in changes and previous.get(key)!=changes[key]:
            stale.add(source)
    for key in stale-changes.keys():
        values.pop(key,None)
    return values


def mode_questions(fields):
    mode=fields.get('operation','joint')
    if mode=='unresolved':
        return ['평가기간 동안 한 조치만 선택할까요, 두 조치를 동시에 돌리지 않고 교대로 가동할까요?']
    if mode=='alternating' and fields.get('window_basis_time') and fields.get('uniform_emissions') is not True:
        return ['교대 운전의 시간 비중을 쓰려면 기준 배출이 시간에 고르게 발생한다는 가정을 확인해 주세요. 배출이 시간대별로 다르면 각 시간대의 기준 배출량 비중이 필요합니다.']
    if mode=='alternating' and not {'a_window','b_window'}<=fields.keys():
        return ['각 조치가 단독 가동하는 시간대에 기준 배출량의 몇 %가 발생하는지 알려주세요. 시간 비중만 있으면 기준 배출이 시간에 고르게 발생하는지 먼저 확인해야 합니다.']
    return []


def _joint(segments,first,second,effect,after):
    shared=segments['shared']
    initial=shared*effect[first]
    remainder=shared-initial
    following=remainder*after
    gains={first:fsum((segments[first]*effect[first],initial)),second:fsum((segments[second]*effect[second],following))}
    return dict(removed=fsum(gains.values()), attributed=gains,first=first,second=second,first_shared=initial,
                remaining_shared=remainder,second_shared=following,second_rate=after)


def assess(fields):
    shares=validate(fields)
    common=mode_questions(fields)
    missing=[]
    if 'region' not in fields:
        missing.append('배출원이 있는 지역(시도·시군구)을 알려주세요.')
    if 'species' not in fields:
        missing.append('비교할 직접 배출 물질을 하나 알려주세요. 예를 들어 PM10 또는 NOx입니다.')
    if fields.get('scope')!='annual' and 'days' not in fields:
        missing.append('배출량이 연간 합계인지, 같은 평가 기간 며칠의 합계인지 알려주세요.')
    if 'baseline' not in fields and 'upper' not in fields:
        missing.append('두 조치 적용 전 배출량 또는 그 상한을 kg이나 톤으로 알려주세요.')
    if shares is None:
        missing.append('공통 대상, 방지시설만 대상, 연료 전환만 대상이 각각 기준 배출의 몇 %인지 알려주세요.')
    if not {'a_eff','b_eff'}<=fields.keys():
        missing.append('방지시설과 연료 전환 각각의 물질별 단독 감축률을 알려주세요.')
    if fields.get('same_throughput') is not True:
        note='원료 처리량이 달라 보입니다. 같은 처리량 조건의 기준 배출과 감축률을 알려주세요.' if fields.get('same_throughput') is False else '기준과 대안에서 원료 처리량이 같은지도 확인해 주세요.'
        missing.append(note)
    if missing:
        return dict(questions=[*common,*missing],computed=False)

    cap_only='baseline' not in fields
    mass=fields['upper'] if cap_only else fields['baseline']
    mass_segments={key:value*mass for key,value in shares.items()}
    effect={key:fields[key+'_eff']/100 for key in NAMES}
    standalone={key:fsum((mass_segments[key],mass_segments['shared']))*effect[key] for key in NAMES}
    joint={order:_joint(mass_segments,*order,effect,fields.get(order[1]+'_after_'+order[0],effect[order[1]]*100)/100)
           for order in ORDERS}
    for row in joint.values():
        row['remaining']=max(0.,mass-row['removed'])
        row['difference_from_sum']=fsum((*standalone.values(),-row['removed']))
    mode=fields.get('operation','joint')
    order=fields.get('order','ab')
    best=max(standalone.values())
    if mode=='joint':
        applied=joint[order]['removed']
        attributed=joint[order]['attributed']
        name=ORDERS[order]
    elif mode=='single':
        winners=[key for key,val in standalone.items() if val==best]
        applied=best
        attributed={key:best if key==winners[0] else 0. for key in NAMES} if len(winners)==1 else None
        name=NAMES[winners[0]]+' 단독' if len(winners)==1 else '두 단독안 동률'
    elif mode=='alternating' and not common:
        attributed={key:standalone[key]*fields[key+'_window']/100 for key in NAMES}
        applied=fsum(attributed.values())
        name='시간대별 단독 가동 합계'
    else:
        applied=attributed=None
        name='운영 방식 확인 필요'
    return dict(questions=common,computed=True,standalone=standalone,joint=joint,shares=shares,segments=mass_segments,
                baseline=mass,cap_only=cap_only,order=order,operation=mode,applied=applied,attributed=attributed,selection=name,
                remaining=max(0.,mass-applied) if applied is not None else None)
