"""Display the traffic sample, composition assumptions and each numeric substitution."""

from clicomap.planning.lez_window import ARMS, CLASSES, OFFICIAL, REGISTER, RULE, SPECS, assess, city_match, source_data, survey_scope
from .worked_model import EquationValue


KIND = 'lez_window'
METHOD = '같은 교차로에서 규제 시간별 교통량을 합산한 뒤 대상 비중과 순미통과율을 곱합니다. 직접 NOx는 지점과 연결된 구간 길이 및 배출계수로 환산합니다.'


def number(value, precision=2):
    return f'{value:,.{precision}f}'.rstrip('0').rstrip('.') if value % 1 else f'{int(value):,}'


def window_text(windows):
    return ', '.join(f'{a:02d}:00~{b:02d}:00' for a,b in windows)


def next_input(fields,work):
    if not fields.get('place'):
        return ('place',),'어느 시군구에서 제한 시간대를 검토할까요?',[]
    if fields.get('view')=='basis' and not work['share']:
        return ('composition',),'등록 구성으로 통행을 추정할지, 조사한 차종별 통행 비중을 직접 넣을지 알려주세요.',[REGISTER] if city_match(fields['place']) else []
    if not fields.get('base'):
        return ('base',),'기준안의 제한 시간대를 알려주세요.',[OFFICIAL] if city_match(fields['place']) else []
    if not fields.get('peak'):
        return ('peak',),'출퇴근안의 두 시간대를 알려주세요. 예를 들어 아침 7~9시와 저녁 5~7시입니다.',[]
    if not work['counts']:
        keys = tuple(key for key in ('base_count','peak_count') if key not in fields)
        if work['survey_conflict']:
            return keys,'이 교차로는 원문의 표와 본문 수치가 다릅니다. 같은 지점에서 확인한 '+', '.join(SPECS[key][0] for key in keys)+'을 알려주세요.',[]
        if not fields.get('site') and not {'base_count','peak_count'}&fields.keys() and survey_scope(fields['place']):
            return ('site',),'어느 한 교차로의 관측을 쓸까요? 공개 자료를 선택하거나 두 시간대 관측 합계를 알려주세요.',[
                '인계사거리 공개 교통량 적용','동수원사거리 공개 교통량 적용','매산사거리 공개 교통량 적용']
        return keys,'같은 지점에서 확인한 값을 알려주세요. '+', '.join(SPECS[k][0] for k in keys)+'.',[]
    if missing:=tuple(key for key in ('eligible','avoid') if key not in fields):
        return missing,'통행 감소량을 추정하려면 '+', '.join(SPECS[key][0] for key in missing)+'을 %로 알려주세요.',[]
    if fields.get('exception') and work['biz'] is None:
        return ('biz',),'규제로 해당 구간을 피할 통행 중 사업용 비중을 알려주세요.',[REGISTER] if city_match(fields['place']) else []
    if fields.get('view')=='classes' and not work['share']:
        return ('composition',),'같은 지점의 승용·승합·화물·특수 교통 비중을 알려주세요.',[REGISTER] if city_match(fields['place']) else []
    if fields.get('view')=='effects' and (missing:=tuple(key for key in ('length','factor') if key not in fields)):
        return missing,'해당 구간의 직접 NOx 계산에 필요한 값을 알려주세요. '+', '.join(SPECS[key][0] for key in missing)+'.',[]
    return (), '', []


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    source = source_data()
    site = fields.get('site')
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    sources = []
    if site:
        inputs.append(_input('조사 지점',site,basis='공개 보고서의 교차로' if site in source['sites'] else '사용자 입력',source=source['traffic']['url']))
        sources.append(source['traffic'])
    for key,label in ARMS.items():
        if windows:=fields.get(key):
            official = key=='base' and fields.get('official')
            inputs.append(_input(label+' 제한 시간',window_text(windows),basis='계절관리제 공표 시간' if official else '평일 운영 시나리오',
                                 source=RULE['url'] if official else '질문·후속 응답'))
    if fields.get('official'):
        sources.append(RULE)
    for key,(label,unit,_) in SPECS.items():
        if key in fields:
            inputs.append(_input(label,fields[key],unit))
    if work['source']=='survey':
        for key,count in work['counts'].items():
            inputs.append(_input(ARMS[key]+' 시간대 관측 통행량',count,'대',basis='공개 24시간 교차로 관측 합산',source=source['traffic']['url']))
    view = fields.get('view')
    if view=='basis' and city_match(fields.get('place')):
        for label,key in (('전체 등록차량','fleet_total'),('사업용 등록차량','fleet_business')):
            inputs.append(_input(label,work[key],'대',basis='2026년 10월 등록 원장',source=source['registry']['url']))
    if fields.get('register'):
        inputs.append(_input('통행 구성 대용자료','2026년 10월 수원시 등록',basis='선택한 등록 대용값',source=source['registry']['url']))
        if fields.get('exception') and 'biz' not in fields:
            inputs.append(_input('등록 사업용 비중',100*work['biz'],'%',basis='규제 대상 통행에도 같은 비중을 가정',source=source['registry']['url']))
    if (fields.get('register') or view=='basis') and city_match(fields.get('place')):
        sources.append(source['registry'])
    rows = []
    def add(key,label,value,unit,formula,basis='같은 지점의 입력 조건'):
        sign = '≈' if value%1 else '='
        rows.append(dict(key=key,label=label,value=value,unit=unit,formula=f'{formula} {sign} {number(value)} {unit}',basis=basis))

    counts = work['counts']
    for key,count in counts.items():
        label = ARMS[key]
        observed = source['sites'][site]['hourly'] if work['source']=='survey' else None
        part = [observed[h] for h in work['hours'][key]] if observed else []
        components = part if len(part)<=6 else [sum(part[n:n+6]) for n in range(0,len(part),6)]
        formula = ' + '.join(map(number,components)) if components else '같은 지점에서 입력한 시간대 관측 합계'
        add(key+'_count',label+' 시간대 통행량',count,'대',formula,'과거 24시간 영상 관측 표본' if observed else '사용자 관측 입력')
    if counts:
        a,b = (counts[k] for k in ARMS)
        add('window_diff','규제 시간대에서 빠지는 관측 통행',a-b,'대',f'{number(a)} − {number(b)}')
    for key,item in work['estimates'].items():
        label = ARMS[key]; count = counts[key]
        volume = f'{number(count)} × {number(fields["eligible"])}% × {number(fields["avoid"])}%'
        add(key+'_removed',label+(' 예외 적용 전' if fields.get('exception') else ' 구간')+' 통행 감소',
            item['removed'],'대/일',volume,'시간대별 조건부 추정')
        if 'business_loss' in item:
            share_formula = (f'{number(fields["biz"])}%' if 'biz' in fields else
                             f'{work["fleet_business"]:,} ÷ {work["fleet_total"]:,}')
            add(key+'_loss',label+' 사업용 예외로 줄어드는 감소량',item['business_loss'],'대/일',
                f'{number(item["removed"])} × {share_formula}','사업용 비중이 규제 반응 집단에서도 같다고 가정' if 'biz' not in fields else '사용자 입력 비중')
            add(key+'_with_exception',label+' 예외 적용 뒤 통행 감소',item['after_exception'],'대/일',
                f'{number(item["removed"])} − {number(item["business_loss"])}')
        if 'road_after' in item:
            applied = item.get('after_exception',item['removed'])
            add(key+'_road',label+' 도로 전체 24시간 통행 추정',item['road_after'],'대/일',f'{number(work["day_total"])} − {number(applied)}')
        if 'nox' in item:
            applied = item.get('after_exception',item['removed'])
            add(key+'_nox',label+' 구간 직접 NOx 감소',item.get('nox_exception',item['nox']),'kg/일',
                f'{number(applied)} × {number(fields["length"])} × {number(fields["factor"])} ÷ 1,000','같은 길이와 평균 계수를 적용')
    if len(work['estimates'])==2 and (not fields.get('exception') or work['biz'] is not None):
        a,b = [work['estimates'][key].get('after_exception',work['estimates'][key]['removed']) for key in ARMS]
        difference = f'{number(a,6)} − {number(b,6)}'
        add('effect_diff','시간 축소로 줄어드는 현지 통행 감소량',a-b,'대/일',difference)
        for name,share in work['share'].items():
            share_text = f'{number(100*share)}%'
            if work['share_basis'].startswith('등록'):
                share_text = f'{source["fleet"][name]["total"]:,} ÷ {work["fleet_total"]:,}'
            add(name+'_difference',CLASSES[name]+' 시간 축소에 따른 통행 증가 추정',(a-b)*share,'대/일',
                f'({difference}) × {share_text}',work['share_basis'])
    if view=='basis' and city_match(fields.get('place')):
        value = 100*work['fleet_business']/work['fleet_total']
        add('registry','수원시 등록 중 사업용 비중',value,'%',
            f'100 × {number(work["fleet_business"])} ÷ {number(work["fleet_total"])}','등록 통계의 비율')
    priorities = ('base_loss','peak_loss','peak_with_exception','base_removed','peak_removed') if view=='business' else (
        ('base_road','peak_road','effect_diff','car_difference','window_diff') if view=='classes' else
        ('registry','base_count','peak_count') if view=='basis' else
        ('base_nox','peak_nox','effect_diff','base_removed','peak_removed','base_count','peak_count','window_diff'))
    by_key = {row['key']:row for row in rows}
    ordered = [by_key[key] for key in priorities if key in by_key] + [r for r in rows if r['key'] not in priorities]
    shown = ordered[:min(4,len(rows))]
    tables = {'대입식':[{k:row[v] for k,v in (('지표','label'),('대입식','formula'),('근거','basis'))} for row in rows]} if rows else {}
    if work['source']=='survey':
        sample = source['sites'][site]['hourly']
        tables['시간별 관측'] = [{'시작 시각':f'{hour:02d}:00','관측 통행량(대)':sample[hour],
                             '기준안 포함':hour in work['hours']['base'],'출퇴근안 포함':hour in work['hours']['peak']}
                            for hour in range(24)]
    if work['share']:
        estimates = work['estimates']
        tables['차종별 통행과 도로 합계'] = [
            {'차종':label,'구성 비중(%)':100*share,'기준안 시간대 통행 배분':counts.get('base',0)*share if counts else None,
             '출퇴근안 시간대 통행 배분':counts.get('peak',0)*share if counts else None,
             '기준안 적용 뒤 24시간 통행':estimates['base']['road_after']*share if 'road_after' in estimates.get('base',{}) else None,
             '출퇴근안 적용 뒤 24시간 통행':estimates['peak']['road_after']*share if 'road_after' in estimates.get('peak',{}) else None,
             '시간 축소에 따른 통행 증가':(estimates['peak']['road_after']-estimates['base']['road_after'])*share
                                        if all('road_after' in v for v in estimates.values()) and len(estimates)==2 else None}
            for label,share in [('전체',1),*((CLASSES[k],v) for k,v in work['share'].items())]]
    if sources and source['registry'] in sources:
        tables['차종·용도별 등록 원장'] = [{'차종':CLASSES[key],'등록대수':value['total'],'사업용':value['commercial'],
                                        '총 등록 중 비중(%)':100*value['total']/work['fleet_total']} for key,value in source['fleet'].items()]
    summary = (' · '.join(f'{r["label"]} {number(r["value"])} {r["unit"]}' for r in shown[:3])+'.') if shown else METHOD
    if view=='basis':
        summary += ' 등록차가 해당 지점을 통과하는 빈도와 차종별 규제 반응이 같다고 놓는 가정입니다. 시외 유입과 시간대별 차종 차이는 별도 관측이 필요합니다.'
    if work['survey_conflict'] and not counts:
        summary += ' 선택 교차로의 공개 표와 본문이 일치하지 않습니다.'
    limits = ['교차로 관측은 차량 통과 건수입니다. 공개 보고서의 24시간 표본을 평일 정책의 참고값으로 사용하며 날짜별 평균이나 정책 실측 효과는 별도입니다.',
              '직접 NOx는 해당 구간의 조건부 배출 차이입니다. 우회 도로, 전후 시간대 이동, 주변 대기 농도와 노출은 별도 자료가 필요합니다.']
    if fields.get('official'):
        limits.append('수원시 5등급 운행제한 안내의 평일 06~21시만 기준안에 적용했습니다. 토요일·공휴일은 제외이며 대상 통행 비중과 실제 단속 반응은 별도 입력입니다.')
    if work['share'] or fields.get('register') or view=='basis':
        limits.append('차종별 추정은 같은 구성과 반응을 양쪽 시간대에 적용합니다. 등록 통계에는 배출등급별 현장 통행·사업용 예외 반응이 포함되지 않습니다.')
    return _envelope(KIND,'도심 저배출구역 시간대 비교',summary,
        [_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(method=METHOD,source_snapshot={'sources':sources},work=work,proof=shown,scope_pending=not shown),limits,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('시간대별 교통량과 배출 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    values = [EquationValue(row['label'],(number(row['value']) if type(row['value']) in (int,float) else row['value'])
                            +(' '+row['unit'] if row['unit'] else '')) for row in result['inputs']]
    groups = [
        ('대상 지역과 지점',('대상 지역','조사 지점')),
        ('공개 등록 원장',('전체 등록차량','사업용 등록차량')),
        ('제한·관측 시간',('기준안 제한','출퇴근안 제한','기준안 시간대 관측','출퇴근안 시간대 관측')),
        ('규제 대상과 통행 반응',('규제 대상 통행 비중','대상 중 해당','해당 구간을 피할 통행 중 사업용','등록 사업용')),
        ('배출계산',('같은 제한 구간','규제 대상 평균')),
        ('차종 구성',('통행 구성 대용자료','승용 통행','승합 통행','화물 통행','특수 통행')),
    ]
    inputs = [EquationValue(label,' · '.join(parts)) for label,starts in groups
              if (parts:=[v.label+' '+v.expression for v in values if v.label.startswith(starts)])]
    proof = result['document']['proof']
    return (inputs[:5] or [EquationValue('비교 대상',result['title'])],
        [EquationValue(row['label'],row['formula']) for row in proof] or [EquationValue('계산 구조',METHOD)],
        [EquationValue(row['label'],f'{number(row["value"])} {row["unit"]}') for row in proof]
        or [EquationValue('검토 상태','비교 조건 확인 중')])
