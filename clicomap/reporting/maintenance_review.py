"""Present agreed costs, missing-day sensitivity, and affordability side by side."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.maintenance_review import COHORT, INPUTS, KIND, SAMPLING, SUPPORT, assess, missing
from clicomap.reporting.calculation_record import EquationValue


TITLES = {'dropout':'공동 정비 참여 이탈의 비용·정지일',
          'sampling':'점검표 유무별 배출자료 대표성',
          'access':'소규모 업체 정비 지원의 최소 보장'}
METHODS = {
    'dropout':'같은 남은 업체를 기준으로 이탈 전후 개월의 비용과 정지일을 합합니다. 단지 전체 비용과 업체당 부담을 구분합니다.',
    'sampling':'같은 전체 가동 업체·일을 점검표 유무로 나누고 각 평균에 업체·일수 비중을 곱합니다.',
    'access':'적격 업체 수에 최소 보장액을 곱해 필요한 유보액을 계산하고 공공예산과 업체당 상한을 각각 확인합니다.',
}
SOURCES = {
    'dropout':[dict(title='국가미세먼지정보센터 · 대기배출시설 운영기록 항목',
                    url='https://www.air.go.kr/contents/view.do?contentsId=7&menuId=37')],
    'sampling':[dict(title='미국 EPA QA/G-5S · 층화와 표본 대표성',
                     url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=20011HKB.txt'),
                dict(title='국가미세먼지정보센터 · 소규모사업장 운영기록·자가측정',
                     url='https://sems.air.go.kr/docs/popup/file/45AsortBplcTispBmsnFile3.pdf#page=3')],
    'access':[dict(title='구미시 소규모 사업장 방지시설 설치 지원 공고(2024년)',
                   url='https://www.gumi.go.kr/portal/saeol/gosi/view.do?mid=0401040000&notAncmtMgtNo=58122')],
}
LABELS = {
    'remaining':('이탈 후 남는 업체','곳'),
    'old_per_firm':('이탈 없을 때 남은 업체당 부담','원/곳'),
    'new_per_firm':('이탈 반영 후 남은 업체당 부담','원/곳'),
    'cost_difference':('남은 업체당 부담 차이','원/곳'),
    'old_program':('이탈 없을 때 단지 전체 비용','원'),
    'new_program':('이탈 반영 후 단지 전체 비용','원'),
    'old_downtime':('이탈 없을 때 남은 업체당 정지일','일/곳'),
    'new_downtime':('이탈 반영 후 남은 업체당 정지일','일/곳'),
    'downtime_difference':('남은 업체당 정지일 차이','일/곳'),
    'cohort_downtime_difference':('남은 업체의 정지일 차이 합계','곳·일'),
    'coverage':('점검표가 있는 가동일의 비중','%'),
    'weighted':('전체 가동일 가중 평균','kg/곳·일'),
    'bias':('점검표 있는 날 평균 − 전체 평균','kg/곳·일'),
    'weighted_range':('전체 가동일 가중 평균 범위','kg/곳·일'),
    'bias_range':('점검표 평균과 전체 평균의 차이 범위','kg/곳·일'),
    'reserve':('최소 보장에 필요한 유보액','원'),
    'affordable':('상한 확인 전 예산상 가능 업체','곳'),
    'covered':('현재 공공예산으로 최소 보장 가능한 업체','곳'),
    'shortfall':('최소 보장 예산 부족액','원'),
}


def n(value):
    return f'{0 if abs(value)<0.0000005 else value:,.6f}'.rstrip('0').rstrip('.')


def formatted(value):
    return '~'.join(map(n,value)) if isinstance(value,list) else n(value)


def _summary(mode,work):
    if mode=='dropout':
        text = METHODS[mode]
        if 'remaining' in work:
            text = f"중도 이탈 후 남는 업체는 {n(work['remaining'])}곳입니다."
        if 'cost_difference' in work:
            text += (f" 남은 업체당 부담은 {n(work['old_per_firm'])}원에서 {n(work['new_per_firm'])}원으로, "
                     f"단지 전체 비용은 {n(work['old_program'])}원에서 {n(work['new_program'])}원으로 바뀝니다.")
        if 'downtime_difference' in work:
            text += f" 남은 업체당 설비 정지일은 {n(work['old_downtime'])}일에서 {n(work['new_downtime'])}일로 바뀝니다."
        return text
    if mode=='sampling':
        text = ('점검표가 있는 날만 고르면 점검이 집중되는 업체·계절·부하 상태가 더 크게 반영될 수 있습니다. '
                '점검표 없는 날의 배출을 확인해야 차이의 방향을 판단할 수 있습니다.')
        if 'coverage' in work:
            text = f"가동 업체·일 중 {n(work['coverage'])}%에 점검표가 있습니다. "+text
        if 'bias' in work:
            text = f"전체 가중 평균은 {n(work['weighted'])}kg/곳·일입니다."
            if abs(work['bias'])<1e-9:
                text += ' 점검표 있는 날의 평균과 같습니다.'
            else:
                text += f" 점검표 있는 날만 보면 그보다 {n(abs(work['bias']))}kg/곳·일 "+('낮습니다.' if work['bias']<0 else '높습니다.')
        if 'weighted_range' in work:
            lo,hi = work['bias_range']
            first = f"가동 업체·일 중 {n(work['coverage'])}%에 점검표가 있습니다."
            text = f" 적용한 비점검일 평균 범위에서 전체 평균은 {formatted(work['weighted_range'])}kg/곳·일입니다."
            if hi<0 or lo>0:
                text += ' 이 범위에서는 점검표가 있는 날만 고르면 평균이 '+('낮게' if hi<0 else '높게')+' 나옵니다.'
            else:
                text += ' 이 범위 안에서 차이의 방향은 비점검일 평균에 따라 달라집니다.'
            text = first+text
        return text
    text = '적격 소규모 업체에 업체당 최소 금액을 먼저 유보하는 안을 계산합니다.'
    if 'reserve' in work:
        text += f" 전 업체 최소 보장에 {n(work['reserve'])}원이 필요합니다."
    if 'covered' in work:
        text += f" 현재 조건에서는 {n(work['covered'])}곳까지 최소액을 보장할 수 있습니다."
    if 'affordable' in work:
        text += f" 예산으로는 {n(work['affordable'])}곳까지 가능하며 업체당 상한을 확인해야 합니다."
    if work.get('cap_conflict'):
        text += ' 업체당 상한이 최소 보장액보다 낮아 현 기준으로는 보장액을 집행할 수 없습니다.'
    if work.get('shortfall'):
        text += f" 최소액 기준 예산은 {n(work['shortfall'])}원 부족합니다."
    return text


def build(fields,question):
    fields = deepcopy(fields)
    mode = fields['mode']
    work = assess(fields)
    keys = {'dropout':COHORT,'sampling':SAMPLING,'access':SUPPORT}[mode]
    inputs = [_input(INPUTS[key][0],fields[key],INPUTS[key][1],
                     '사용자 제공 범위 가정' if key in ('unchecked_low','unchecked_high') else '사용자 입력(미검증)')
              for key in keys if key in fields]
    place = fields.get('place',{}).get('name') or fields.get('region_name')
    if place:
        inputs.insert(0,_input('대상 지역',place,'','사용자 지정 범위'))
    for key,label in (('keep_fixed','이탈 전후 공동 고정비 유지'),('equal_share','활성 참여 업체끼리 고정비 균등 분담'),
                      ('matched','같은 업체·기간의 중복 없는 기록')):
        if fields.get(key) and (mode=='sampling')==(key=='matched') and mode!='access':
            inputs.append(_input(label,'확인','','사용자가 확인한 적용 범위'))
    if mode=='sampling' and fields.get('species'):
        inputs.append(_input('대상 배출물질',fields['species']))
    metrics = [_metric(label,formatted(work[key]) if isinstance(work[key],list) else work[key],unit,
                       '사용자 입력의 범위 시나리오' if isinstance(work[key],list) else '입력 조건의 계산')
               for key,(label,unit) in LABELS.items() if key in work]
    limitations = {
        'dropout':[
            '남은 업체는 같은 업체를 두 시나리오에서 비교합니다. 이탈은 지정 개월 완료 직후 한 번 적용합니다.',
            '공통 변동비는 활동 중인 업체 수에 비례합니다. 위약금·이탈 업체의 후속 부담은 포함하지 않으며 계약 금액은 사용자가 입력합니다.',
            '설비 정지일은 동일 범위의 업체당 월평균 입력입니다. 참가 업체 수에서 정지일이나 대기 배출을 자동 추정하지 않습니다.',
        ],
        'sampling':[
            '같은 업체·기간의 가동일을 점검표 있음과 없음으로 나눕니다. 각 집단 평균의 대표성은 별도로 확인해야 합니다.',
            '비점검일 범위는 민감도 가정입니다. 행정 점검의 인과효과나 통계적 신뢰구간을 뜻하지 않습니다.',
            '운영기록·계측 품질을 대조하고 필요할 때 업체, 계절, 부하·정지 상태별로 층화해 표본을 수집합니다.',
        ],
        'access':[
            '적격 업체 수와 업체당 최소 보장액은 사용자 설계값입니다. 유보 가능 수는 신청·사업 선정·실제 지급 대수와 구분합니다.',
            '공개 공고는 설치 지원의 별도 사례입니다. 정비비 보장액·정비 예산을 공고 수치로 채우지 않습니다.',
            '보장 조건은 금액의 접근성만 평가합니다. 지원 효과, 자부담 지급 능력, 법적 자격은 별도로 확인할 항목입니다.',
        ],
    }[mode]
    values = [{'항목':metric['label'],'값':metric['value'],'단위':metric['unit']} for metric in metrics]
    stages = _months(fields,work) if mode=='dropout' else []
    tables = {'계산 원장':values} if values else {}
    if stages:
        tables['월별 부담·정지일'] = stages
    return _envelope(KIND,TITLES[mode],_summary(mode,work),metrics,[],inputs,
                     dict(work=work,method=METHODS[mode],source_snapshot={'sources':SOURCES[mode]},monthly=stages,mode=mode),
                     limitations,adapter_request={'fields':fields,'question':question},tables=tables)


def _months(fields,work):
    if 'before_months' not in work:
        return []
    rows = []
    for month in range(1,int(fields['months'])+1):
        after = month>work['before_months']
        rows.append({'월차':month,'참여 업체':work['remaining'] if after else fields['business_count'],
                     '남은 업체의 부담 (원/곳)':work.get('new_per_month' if after else 'old_per_month'),
                     '남은 업체의 정지일 (일/곳)':fields.get('down_after' if after else 'down_before')})
    return rows


def validate_result(result):
    data = result['adapter_request']
    if build(data['fields'],data['question'])!=result:
        raise ValueError('공동 정비 계산이 원래 조건과 일치하지 않습니다.')


def columns(result):
    f = result['adapter_request']['fields']
    w = result['document']['work']
    rows = []

    def add(key,given,formula):
        label,unit = LABELS[key]
        output = f'{formatted(w[key])} {unit}'
        rows.append((EquationValue(label,given),EquationValue(label,formula+' = '+output),EquationValue(label,output)))

    if f['mode']=='dropout' and 'remaining' in w:
        count,exits = n(f['business_count']),n(f['exits'])
        add('remaining',f'처음 참여 {count}곳 · 이탈 {exits}곳',f'{count} − {exits}')
        if 'after_months' in w:
            before,after = n(w['before_months']),n(w['after_months'])
            if 'cost_difference' in w:
                fixed,remaining,var = n(f['fixed']),n(w['remaining']),n(f['variable'])
                fixed_post = n(f.get('fixed_after',f['fixed']) if w['after_months'] else f['fixed'])
                add('old_per_firm',f'고정비 {fixed}원/월 · 분담 {count}곳 · 변동비 {var}원/곳·월',
                    f"{f['months']} × ({fixed} ÷ {count} + {var})")
                add('new_per_firm',f'{before}개월 전원 · {after}개월 {remaining}곳 · 이후 고정비 {fixed_post}원/월',
                    f'{before} × ({fixed} ÷ {count} + {var}) + {after} × ({fixed_post} ÷ {remaining} + {var})')
                add('cost_difference','이탈 후 남아 있는 같은 업체',f"{n(w['new_per_firm'])} − {n(w['old_per_firm'])}")
            if 'downtime_difference' in w:
                rate = n(f['down_before'])
                rate_post = n(f.get('down_after',f['down_before']) if w['after_months'] else f['down_before'])
                add('downtime_difference',f'같은 업체당 월평균 정지 {rate}일 → {rate_post}일',
                    f'({before} × {rate} + {after} × {rate_post}) − ({f["months"]} × {rate})')
                add('cohort_downtime_difference',f"{n(w['remaining'])}곳 · 업체당 정지일 차이",
                    f"{n(w['remaining'])} × {n(w['downtime_difference'])}")
            if 'new_program' in w:
                fixed_post = n(f.get('fixed_after',f['fixed']) if w['after_months'] else f['fixed'])
                add('new_program',f'이탈 전후 계약 고정비와 전체 활동 업체 변동비',
                    f'{before} × ({n(f["fixed"])} + {count} × {n(f["variable"])}) + {after} × ({fixed_post} + {n(w["remaining"])} × {n(f["variable"])})')
    if f['mode']=='sampling' and 'coverage' in w:
        checked,unchecked = n(w['checked']),n(w['unchecked'])
        given = f'점검표 있음 {checked}곳·일 · 없음 {unchecked}곳·일'
        add('coverage',given,f'100 × {checked} ÷ ({checked} + {unchecked})')
        mu = n(f.get('checked_mean',0))
        if 'weighted' in w:
            add('weighted',given,f"({checked} × {mu} + {unchecked} × {n(f.get('unchecked_mean',0))}) ÷ ({checked} + {unchecked})")
        if 'bias' in w:
            add('bias','점검표 있는 날만 선택했을 때의 평균 차이',f"{mu} − {n(w['weighted'])}")
        if 'weighted_range' in w:
            interval = f"{n(f['unchecked_low'])}~{n(f['unchecked_high'])}"
            add('weighted_range',f'비점검일 평균 {interval} kg/곳·일 가정',
                f'({checked} × {mu} + {unchecked} × [{interval}]) ÷ ({checked} + {unchecked})')
            add('bias_range','점검표 평균에서 전체 평균의 상한·하한을 뺀 범위',f"{mu} − [{formatted(w['weighted_range'])}]")
    if f['mode']=='access' and 'reserve' in w:
        count,floor = n(f['eligible']),n(f['floor'])
        add('reserve',f'적격 {count}곳 · 최소액 {floor}원/곳',f'{count} × {floor}')
        if 'covered' in w:
            budget = n(f['budget'])
            add('covered','업체당 상한 제약과 공공예산',
                f"상한 {n(f['limit_krw'])} < 하한 {floor} → 보장 불가" if w.get('cap_conflict') else f'min({count}, ⌊{budget} ÷ {floor}⌋)')
        if 'affordable' in w:
            add('affordable','공공예산 기준 · 업체당 상한 미확인',f"min({count}, ⌊{n(f['budget'])} ÷ {floor}⌋)")
        if 'shortfall' in w:
            budget = n(f['budget'])
            add('shortfall',f'필요 유보액 {n(w["reserve"])}원 · 공공예산 {budget}원',f'max(0, {n(w["reserve"])} − {budget})')
    if (prompt:=missing(f)[1]) or not rows:
        rows.append((EquationValue('확인한 범위',' · '.join(f"{x['label']} {x['value']}{x['unit']}" for x in result['inputs']) or '입력 확인 중'),
                     EquationValue('계산 범위',METHODS[f['mode']]),EquationValue('추가 입력' if prompt else '검토 범위',prompt or result['summary'])))
    return tuple(list(col) for col in zip(*rows))


def summary_columns(result,record):
    return tuple(column[:5] for column in record)
