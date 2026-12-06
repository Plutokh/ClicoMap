"""Show measured stock, route allocation, and exact-layer calculation records."""

from decimal import Decimal

from clicomap.data_access.coal_transfer import SOURCE, evidence
from clicomap.planning.coal_transfer import AP42, KICT, MASS_BASIS, SPECS, assess

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'coal_transfer'
TITLE = '저탄장 운반차·컨베이어 이송'
PROJECT = dict(title='한국중부발전 · 보령 저탄장 옥내화 건설사업',
               url='https://www.komipo.co.kr/kor/content/41/main.do?mnCd=FN021304')
GUIDES = {
    'compare':'같은 이송 구간을 기준으로 운반차 주행의 배기관·재비산과 각 경로의 낙하 먼지를 나눠 계산합니다.',
    'outages':'고장으로 컨베이어를 쓸 수 없는 날에는 운반차 용량까지 우회하고, 나머지는 기간 안에 처리하지 못한 물량으로 표시합니다.',
    'inventory':'월 장부의 입고·출고와 기초·기말 재고를 맞춥니다. 동일한 이송 구간의 물량이 확인되면 총변화를 처리량과 톤당 배출 변화로 나눕니다.',
    'identity':'같은 석탄이 직렬로 두 작업을 거치면 순처리량은 한 번만 셉니다. 작업별 낙하 배출은 각각 해당 작업량으로 계산합니다.',
}
LAYERS = {'tail':'배기관','road':'도로 재비산','truck_drop':'운반차 상하차','belt_drop':'컨베이어 낙하'}
STOCK_KEYS = {'opening_t':'기초 재고','receipts_t':'입고','issues_t':'출고','other_receipts_t':'기타 입고',
              'other_issues_t':'기타 출고','closing_t':'공표 기말 재고','balance_residual_t':'계산−공표 잔차'}


def _exact(value):
    return format(Decimal(str(value)).normalize(),',f')


def _proof(fields,work,public):
    rows = {}

    def add(key,label,value,unit,expression,rounded=False):
        shown = n(value)
        sign = '≈' if rounded or float(shown.replace(',',''))!=value else '='
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{expression} {sign} {shown} {unit}')

    if record:=(public or {}).get('record'):
        values = {key:_exact(record[key]) for key in STOCK_KEYS}
        expect = record['closing_t']+record['balance_residual_t']
        expansion = f"{values['opening_t']} + {values['receipts_t']} + {values['other_receipts_t']} − {values['issues_t']} − {values['other_issues_t']}"
        add('closing','수지로 구한 기말 재고',expect,'톤',expansion)
        add('residual','공표 기말 재고와의 잔차',record['balance_residual_t'],'톤',f"{_exact(expect)} − {values['closing_t']}")
    if work['unique'] is not None:
        t = _exact(work['unique'])
        add('unique','중복 제거 순처리량',work['unique'],'톤',f'{t} + {t} − {t}')
    if (down:=work['outage']) and 'count' in down:
        count = down['count']
        add('stop','시나리오 중단 일수',count,'일',f"고장 {len(down['events'])}회 → 중복 제외 {count}일")
        if 'truck' in down:
            normal = _exact(fields['days']-count)
            add('truck','대안 운반차 처리량',down['truck'],'톤',
                f"{normal} × {n(down['normal_truck'])} + {count} × {n(down['fallback_truck'])}",True)
            add('belt','대안 컨베이어 처리량',down['belt'],'톤',
                f"{normal} × ({n(down['daily'])} − {n(down['normal_truck'])})",True)
            add('deferred','기간 내 미처리 물량',down['deferred'],'톤',
                f"{count} × ({n(down['daily'])} − {n(down['fallback_truck'])})",True)
    rates = work['factors']
    if ref:=rates['ap42']:
        add('ap42','개방 낙하 배출계수',rates['truck_drop'],'g/톤',
            f"{ref['k']} × 1.6 × ({ref['wind']:g}/2.2)^1.3 ÷ ({ref['moisture']:g}/2)^1.4")
    if rates['captured']:
        add('capture','컨베이어 잔여 낙하 계수',rates['belt_drop'],'g/톤',
            f"{n(rates['truck_drop'])} × (1 − {_exact(fields['capture'])}/100)",True)
    for base,prefix in (('before','기준'),('after','대안')):
        if arm:=work[base]:
            if arm['distance'] is not None and arm['truck']>0:
                add(base+'_trip',prefix+' 운반차 주행량',arm['distance'],'대·km',
                    f"{_exact(arm['truck'])} ÷ {_exact(fields['payload'])} × {_exact(fields['trip'])}")
            for key,value in arm['layers'].items():
                if value is None or 'species' not in fields:
                    continue
                activity = arm['distance'] if key in ('tail','road') else arm['truck' if key=='truck_drop' else 'belt']
                if activity==0:
                    expression = '0'
                else:
                    expression = f"{_exact(activity)} × {_exact(rates[key])} ÷ 1,000"
                add(base+'_'+key,f"{prefix} {LAYERS[key]} {fields['species']}",value,'kg',expression)
    if work['before'] and work['after'] and 'species' in fields:
        for key,label in LAYERS.items():
            left,right = work['before'],work['after']
            lhs,rhs = left['layers'].get(key),right['layers'].get(key)
            if lhs is not None and rhs is not None:
                formula = f'{n(lhs)} − {n(rhs)}'
                rate = rates[key]
                if key in ('tail','road') and left['distance']!=right['distance']:
                    formula = (f"(({n(left['truck'])} − {n(right['truck'])}) ÷ {n(fields['payload'])} × {n(fields['trip'])}) "
                               f"× {_exact(rate)} ÷ 1,000")
                elif key in ('truck_drop','belt_drop') and rate is not None:
                    route = 'truck' if key=='truck_drop' else 'belt'
                    formula = f"({n(left[route])} − {n(right[route])}) × {rate:.9g} ÷ 1,000"
                add(key,label+' 배출 차이 · '+fields['species'],lhs-rhs,'kg',formula,True)
    if diff:=work['decomposition']:
        terms = {key:format(value,'.10g') if key in ('i0','i1') else n(value) for key,value in diff.items()}
        lhs,rhs = (work[arm]['total_kg'] for arm in ('before','after'))
        add('net','기준−대안 배출 차이',diff['net'],'kg',f'{n(lhs)} − {n(rhs)}',True)
        add('volume','처리량 변화분',diff['quantity'],'kg',f"({terms['t0']} − {terms['t1']}) × ({terms['i0']} + {terms['i1']}) ÷ 2",True)
        add('intensity','톤당 배출 변화분',diff['intensity'],'kg',f"({terms['i0']} − {terms['i1']}) × ({terms['t0']} + {terms['t1']}) ÷ 2",True)
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    is_boryeong = '보령시' in fields.get('place','')
    public = evidence(fields.get('public_basis','인수식'),fields.get('month') if 'public_basis' in fields else None) if (
        is_boryeong and (mode=='inventory' or 'month' in fields or 'public_basis' in fields)) else None
    record = public['record'] if public else None
    work = assess(fields,record)
    rows = _proof(fields,work,public)
    options = {
        'identity':('unique','closing','residual'),
        'inventory':('net','volume','intensity','closing','residual','tail','road'),
        'outages':('truck','belt','deferred','stop'),
        'compare':('tail','road','truck_drop','belt_drop','before_tail','after_tail','before_trip','after_trip','closing','residual'),
    }
    if mode=='compare' and work['outage'] is not None and 'count' in work['outage']:
        options[mode] = ('stop','deferred',*options[mode])
    shown = [rows[key] for key in options[mode] if key in rows][:4]
    summary = GUIDES[mode]
    sources,inputs,tables = [],[],{}
    for key,label in (('place','대상 지역'),('species','대상 물질'),('start','평가 시작일'),('first_stop','첫 고장일')):
        if key in fields:
            inputs.append(_input(label,fields[key]))
    for key,(label,unit,*_) in SPECS.items():
        if key in fields:
            inputs.append(_input(label,fields[key],unit))
    if fields.get('same_mass'):
        inputs.append(_input('전후 물량 조건','같은 계획량'))
    if fields.get('uniform'):
        inputs.append(_input('일별 수요','평가기간 평탄 분배',basis='사용자 시나리오'))
    if fields.get('serial'):
        inputs.append(_input('이송 경계','같은 물량의 직렬 통과',basis='사용자 확인'))
    if is_boryeong:
        sources.append(PROJECT)
    if public:
        basis = fields.get('public_basis','인수식')
        sources.append(SOURCE)
        tables['보령화력 월별 유연탄 장부 · '+basis] = [
            {'월':row['month'],**{label:row[key] for key,label in STOCK_KEYS.items()}} for row in public['series']
        ]
        if record:
            inputs.append(_input('공개 월·질량 기준',record['month']+' '+basis,source=SOURCE['url'],basis=MASS_BASIS[basis]))
            for key,label in STOCK_KEYS.items():
                if key!='balance_residual_t':
                    inputs.append(_input(label,record[key],'톤',source=SOURCE['url'],basis='보령화력 공개 장부'))
            if work['public_applied']:
                inputs.append(_input('경계를 확인한 기준 처리량',work['mass'],'톤',source=SOURCE['url'],
                                     basis='선택 장부 항목 '+STOCK_KEYS[fields['matched_public']]+' · 동일 이송 구간 확인'))
            if mode=='inventory':
                summary = (f"{record['month']} {basis} 장부에서 입고 {n(record['receipts_t'])}톤, 출고 {n(record['issues_t'])}톤, "
                           f"공표 기말 재고 {n(record['closing_t'])}톤을 확인했습니다. 수지 잔차는 {n(record['balance_residual_t'])}톤입니다. "
                           "이송 장비별 물량은 같은 구간의 계근·벨트 기록으로 맞춥니다.")
    if work['unique'] is not None:
        summary = f"앞뒤 작업에 각각 {n(work['unique'])}톤을 기록합니다. 공통 물량을 한 번 빼므로 순처리량은 {n(work['unique'])}톤입니다."
    if ref:=work['factors']['ap42']:
        sources.append(AP42)
        for key,label,unit in (('moisture','인수탄 수분','%'),('silt','인수탄 미사 함량','%')):
            if ref['ref_'+key]:
                inputs.append(_input(label,ref[key],unit,source=AP42['url'],basis='미국 석탄화력 인수탄 참고값'))
    if work['factors']['tail_reference']:
        sources.append(KICT)
        inputs.append(_input('운반차 배기관 참고계수',work['factors']['tail'],'g/km',source=KICT['url'],
                             basis='국내 건설현장 25톤급 경유 덤프트럭'))
    down = work['outage']
    if down and 'count' in down:
        tables['고장 발생일과 적용 중단일'] = [{'고장일':e['first'],'기간 내 중단일':e['days']} for e in down['events']]
        if down['rows']:
            tables['월별 처리·미처리 시나리오'] = [
                {'월':row['month'],'운반차(톤)':row['truck'],'컨베이어(톤)':row['belt'],'미처리(톤)':row['deferred'],'고장일':row['outage']}
                for row in down['rows']
            ]
            summary = (f"고장 {len(down['events'])}회, 중복을 뺀 중단 {down['count']}일입니다. 운반차 {n(down['truck'])}톤, "
                       f"컨베이어 {n(down['belt'])}톤을 처리하며 기한 내 미처리 물량은 {n(down['deferred'])}톤입니다.")
            if down['deferred']>0:
                summary += ' 동일 처리량을 목표로 하면 고장 중 배차 용량이 부족합니다.'
    if work['before'] and work['after']:
        tables['경로별 처리량과 직접 배출'] = [
            {'구분':name,'운반차(톤)':row['truck'],'컨베이어(톤)':row['belt'],'주행(대·km)':row['distance'],
             **{LAYERS[key]+'(kg)':value for key,value in row['layers'].items()}}
            for name,row in (('기준',work['before']),('대안',work['after']))
        ]
        if mode=='compare':
            if 'tail' in rows:
                summary = f"운반차 배기관 {fields['species']}의 기준−대안 차이는 {n(rows['tail']['value'])}kg입니다."
            dust = [key for key in ('road','truck_drop','belt_drop') if key in rows]
            if dust:
                summary += ' ' + ', '.join(f"{LAYERS[key]} {n(rows[key]['value'])}kg" for key in dust)+'의 차이도 계산했습니다.'
            if down and down.get('deferred',0)>0:
                summary += ' 기한 내 미처리 물량이 있어 같은 물량을 처리하는 정책 효과는 별도입니다.'
    if diff:=work['decomposition']:
        tables['총변화 분해'] = [{'구분':rows[key]['label'],'kg':rows[key]['value']} for key in ('net','volume','intensity')]
        if mode=='inventory':
            summary += (f" 배출 차이 {n(diff['net'])}kg 중 처리량 변화분은 {n(diff['quantity'])}kg, "
                        f"톤당 배출 변화분은 {n(diff['intensity'])}kg입니다.")
    elif mode=='inventory' and work['public_applied']:
        summary += f" 선택한 구간의 기준 처리량으로 {n(work['mass'])}톤을 적용했습니다."
    tables['계산 대입식'] = [{'산출 항목':row['label'],'대입식':row['expression']} for row in rows.values()]
    notes = [
        '입고·출고는 장부 항목입니다. 공개 장부의 인수식과 건식, 보령화력과 신보령화력은 서로 분리합니다.',
        '같은 비교 구간의 두 경로를 평가합니다. 발전 굴뚝, 저장 표면 풍식, 전기 생산의 배출은 추가 계수와 관측이 필요합니다.',
        '고장 시 일별 계획량을 일정하게 둡니다. 중단 기간에 넘친 물량은 뒤 날짜로 배정하지 않으며, 처리량 부족에 따른 배출 차이는 톤당 정책 효과와 분리합니다.',
    ]
    if work['factors']['ap42']:
        notes.append('미국 석탄화력의 수분 4.5%와 미사 2.2%는 선택형 대용값입니다. 개방 낙하에 적용하며, 밀폐 후의 잔여 배출은 해당 설비의 계수나 같은 낙하 조건에서의 포집률이 필요합니다.')
    if 'road' not in fields and fields.get('species') in ('PM10','PM2.5') and any(
            arm and arm['truck']>0 for arm in (work['before'],work['after'])):
        notes.append('도로 재비산을 포함한 전체 합계는 같은 구간의 재비산 계수를 입력한 뒤 표시합니다.')
    metrics = [_metric(row['label'],row['value'],row['unit']) for row in shown]
    doc = dict(work=work,public=public,shown=shown,method=GUIDES[mode],
               scope_pending=not metrics,source_snapshot={'sources':sources})
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,doc,notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('석탄 이송 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    shown = result['document']['shown']
    mode = result['adapter_request']['fields']['mode']
    groups = {}
    for row in result['inputs']:
        label = row['label']
        group = ('공개 장부' if row['source']==SOURCE['url'] else '배출 조건' if
                 any(x in label for x in ('계수','수분','미사','포집','풍속','물질')) else
                 '날짜와 우회' if any(x in label for x in ('시작','기간','고장','수요')) else '이송 범위')
        if mode=='outages' and group in ('공개 장부','배출 조건'):
            continue
        value = n(row['value']) if type(row['value']) in (int,float) else row['value']
        suffix = ' (공개 참고)' if '참고값' in row['basis'] or row['source']==KICT['url'] else ''
        groups.setdefault(group,[]).append(f"{label} {value} {row['unit']}".strip()+suffix)
    return ([EquationValue(key,' · '.join(values)) for key,values in groups.items()] or [EquationValue('평가 대상',TITLE)],
            [EquationValue(row['label'],row['expression']) for row in shown] or [EquationValue('수치 계산 보류',GUIDES[mode])],
            [EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in shown] or
            [EquationValue('검토 상태','계산 조건 확인 중')])
