"""Inspect CAPSS reference years and the snapshots that a calculation actually used."""

from datetime import date
from math import fsum

import pandas as pd

from clicomap.planning.policy_demo import SERVICES
from clicomap.scenarios.emission_inventory import SPECIES, complete_inventory
from clicomap.scenarios.regional import POLICY_SECTORS

from .worked_model import EquationValue, _n


KIND = 'capss_basis'
METHOD = '시군구와 배출원 범위가 일치하는 CAPSS 연간 산정 소계를 확인하고, 자료연도·공표일·시행연도를 구분합니다.'
SCOPES = {'industrial': ('사업장 부문',POLICY_SECTORS['industrial_control']),
          'road': ('도로이동오염원',POLICY_SECTORS['vehicle_restriction'])}
RELEASES = {
    2022: ('2024-12-16','https://www.air.go.kr/article/view.do?articleId=441&boardId=10&currentPageNo=1&menuId=32'),
    2023: ('2025-12-18','https://air.go.kr/article/view.do?articleId=580&boardId=10&currentPageNo=1&menuId=32'),
}
INDEX = 'https://air.go.kr/article/list.do?boardId=10&menuId=32'
ON_ORIGINAL = '저장 계산의 자료와 기간'


def source_snapshot(result, revision):
    """Reuse the baseline persisted with an integrated comparison."""
    if not result or result.get('kind')!='comparison':
        return None
    doc = result['document']
    request = doc['request']
    engines = {SERVICES[row['policy']]['engine'] for row in request['candidates']}
    scopes = [key for key,eng in (('industrial',{'industrial_control'}),('road',{'vehicle_restriction','ev_transition'})) if engines&eng]
    year = request['base_year']
    versions = doc.get('versions',{})
    joint = versions.get('integrated_inventory',{})
    version = joint if joint.get('year')==year else versions.get(f'capss_inventory_{year}',{})
    return dict(fields=dict(region=request['region'],region_name=request['region_name'],
                            scopes=scopes,base_year=year,application_year=date.fromisoformat(request['start']).year,
                            application_start=request['start'],
                            pollutant=request.get('primary_pollutant','NOx')),
                reference=dict(year=year,years=[year],baseline=doc['baseline'],version=version),
                revision=revision,start=request['start'])


def _scope_rows(fields, reference):
    frame = pd.DataFrame(reference['baseline'])
    region = fields.get('region')
    rows = []
    for scope in fields.get('scopes',[]):
        label,sectors = SCOPES[scope]
        for pollutant,column in SPECIES.items():
            values = [next((row.get(column) for row in reference['baseline'] if row['sector']==sector),None) for sector in sectors]
            total = fsum(values) if not frame.empty and complete_inventory(frame,[region],sectors,column) else None
            rows.append(dict(scope=label,pollutant=pollutant,values=dict(zip(sectors,values)),subtotal=total))
    return rows


def missing(fields, reference, saved):
    if not fields.get('region'):
        return ['region'],'확인할 시도와 시군구를 알려주세요.'
    if not fields.get('scopes'):
        return ['scopes'],'어느 배출원 범위를 볼까요? 예를 들어 사업장 가동조정이나 차량 운행규제입니다.'
    if not reference['baseline']:
        if saved:
            return [],None
        years = ', '.join(str(value) for value in reference['years'])
        return ['base_year'],(f'선택한 지역·부문의 해당 기준연도 자료가 없습니다. 보유 기준연도는 {years}년입니다.'
                              if years else '선택한 지역·부문의 기준 배출자료를 확인하지 못했습니다.')
    if 'application_year' not in fields:
        return ['application_year'],'시행연도를 알려주시면 공표 시점과 연도 차이도 확인할 수 있습니다.'
    release = RELEASES.get(reference['year'])
    if release and fields['application_year']==int(release[0][:4]) and 'application_start' not in fields:
        return ['application_start'],'같은 해에는 정확한 시행일을 알려주시면 공표 순서를 확인할 수 있습니다.'
    return [],None


def build(fields, reference, question, saved):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    year,active = reference['year'],fields.get('application_year')
    pollutant = fields.get('pollutant','NOx')
    release,url = RELEASES.get(year,(None,INDEX)) if reference['baseline'] else (None,INDEX)
    release_year = int(release[:4]) if release else None
    gap = active-year if type(active) is int and year is not None and reference['baseline'] else None
    sources = [dict(title='국가미세먼지정보센터 배출량 공표 원문',url=url)]
    if download:=reference['version'].get('source_url'):
        sources.append(dict(title='계산에 연결한 공개 배출 원본 파일',url=download))
    basis = ON_ORIGINAL if saved else '새 검토의 공개 기준 후보'
    summary = ('배출 기준연도는 CAPSS가 배출을 산정한 해입니다. 공표일은 그 통계를 공개한 날이고, '
               '시행연도는 정책을 적용할 해입니다.')
    inputs, metrics = [], []
    if 'region' in fields:
        inputs.append(_input('대상 지역',fields['region_name']))
    if 'scopes' in fields:
        inputs.append(_input('검토 부문',' · '.join(SCOPES[key][0] for key in fields['scopes'])))
    if reference['baseline']:
        inputs.append(_input('배출 기준연도',year,'년',basis))
        subject = '저장 계산에 사용한 배출자료' if saved else basis
        summary = f'{subject}는 CAPSS {year}년입니다. '+summary
        if release:
            inputs.append(_input('CAPSS 공식 공표일',release,'','공식 원문 게시일',url))
            summary += f' 이 통계는 {release}에 공표됐습니다.'
    start = fields.get('application_start')
    if active is not None:
        inputs.append(_input('정책 시행일' if start else '정책 시행연도',start or active,'' if start else '년',ON_ORIGINAL if saved else '사용자 입력'))
    if gap is not None:
        metrics.append(_metric('시행 − 배출 기준',gap,'년','날짜가 속한 두 연도의 차이'))
        if gap:
            summary += f' {active}년 시행은 배출 기준연도와 {abs(gap)}년 차이입니다.'
        else:
            summary += ' 시행연도와 자료연도가 같습니다.'
        if release and (start and start<release or active<release_year):
            summary += ' 이 통계의 공표는 시행 시점 이후입니다. 과거 시점에 이용 가능했던 근거를 재현하려면 당시 공개본을 확인해야 합니다.'
        elif release and start==release:
            summary += ' 공표일과 시행일이 같습니다. 같은 날 이용 가능 여부에는 정확한 시각이 필요합니다.'
        elif release and start and start>release:
            summary += ' 이 통계의 공표일은 시행일보다 앞섭니다.'
        elif release_year==active:
            summary += ' 공표와 시행이 같은 해이므로 당시 이용 가능 여부는 시행일과 공표일을 비교해야 합니다.'
    scope_rows = _scope_rows(fields,reference)
    selected = [row for row in scope_rows if row['pollutant']==pollutant]
    for row in selected:
        if row['subtotal'] is not None:
            metrics.append(_metric(row['scope']+' '+pollutant+' 기준 배출',row['subtotal'],'t/년','CAPSS 해당 부문 공표 소계'))
    if reference['baseline'] and selected and all(row['subtotal'] is None for row in selected):
        summary += f' 선택한 {pollutant}의 부문별 공표 소계가 불완전합니다.'
    table = [{'부문':row['scope'],'물질':row['pollutant'],
              '공표 소계(t/년)':row['subtotal'],
              '부문별 자료': ' · '.join(f'{sector} {_n(v,5)}' if v is not None else f'{sector} 자료 없음' for sector,v in row['values'].items())}
             for row in scope_rows] if reference['baseline'] else []
    work = dict(gap=gap,release=release,year=year,selected=selected)
    return _envelope(KIND,'배출 기준연도와 정책 시행연도',summary,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
                     ['공표된 연간 배출 산정값입니다. 시군구 부문 합계이므로 특정 사업장의 실제 배출로 해석하려면 굴뚝·공정별 자료가 필요합니다.',
                      '정책 비교는 달리 명시하지 않으면 기준 재고가 유지된다고 두는 조건부 계산입니다. 별도 전망 재고 없이는 시행연도 배출 전망을 제공하지 않습니다.',
                      '공표 배출원의 세부 빈칸과 공표된 0은 구분합니다. 자료가 빠진 부문의 합계는 보류합니다.'],
                     adapter_request=dict(fields=fields,reference=reference,question=question,saved=saved),
                     tables={'배출원과 물질별 공개 소계':table} if table else {})


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('CAPSS 출처 검토와 저장 계산의 값이 일치하지 않습니다.')


def columns(result):
    request = result['adapter_request']
    fields,reference,saved = (request[key] for key in ('fields','reference','saved'))
    work = result['document']['work']
    inputs = [EquationValue(row['label'],f"{row['value']}{row['unit']}") for row in result['inputs'][:5]]
    if saved:
        inputs.append(EquationValue('원래 계산 기록',f"#{saved['revision']}"))
    equations = []
    for row in work['selected']:
        if row['subtotal'] is not None:
            terms = ' + '.join(_n(value) for value in row['values'].values())
            equations.append(EquationValue(row['scope']+' '+row['pollutant'],f"{terms} ≈ {_n(row['subtotal'])} t/년"))
    if work['gap'] is not None:
        equations.append(EquationValue('배출 기준과 시행 사이의 연도 차이',f"{fields['application_year']} − {work['year']} = {work['gap']}년"))
    outputs = [EquationValue(row['label'],f'{_n(row["value"])} {row["unit"]}') for row in result['metrics']]
    if prompt:=missing(fields,reference,saved)[1]:
        outputs.append(EquationValue('확인할 조건',prompt))
    return inputs,equations or [EquationValue('정책 범위에 맞는 공표 소계','같은 지역·연도·물질의 대상 배출원별 값 합산')],outputs
