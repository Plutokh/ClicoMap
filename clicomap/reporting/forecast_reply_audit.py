"""Compare external and local forecasts with inspectable dates and provenance."""

from datetime import datetime, timedelta, timezone
from math import fsum

from clicomap.data_access.forecast_reply_archive import LABELS, load, verify_local_sources
from clicomap.planning.forecast_reply_audit import assess

from .worked_model import EquationValue, _matched, _n


KIND = 'forecast_reply_audit'
VERSION = 'forecast_reply_audit_v1'
INTENTS = {'alignment','missing','timing','proof'}
METHODS = ('chatgpt_web','timestral_pm')
UNIT = 'µg/m³'
TABS = {'alignment':'지역·대상일·단위', 'missing':'응답과 결측 처리',
        'timing':'대상일·응답 시각·실행 근거','proof':'같은 문항의 오차'}


def _kst(value):
    utc = datetime.fromisoformat(value)
    return utc.astimezone(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S KST')


def _timing(evidence):
    receipt = evidence['receipt']
    return [
        {'구분':'관측 원장','대상·시각':'각 문항의 대상일 일평균','자료·확인 범위':'pm-daily.parquet · 지역과 대상일로 연결'},
        {'구분':LABELS['chatgpt_web'],'대상·시각':f"전송 {_kst(receipt['sent_at'])} / 수집 {_kst(receipt['observed_at'])}",
         '자료·확인 범위':'최초 답변 원문과 수집 기록 확인 · 내부 모형 버전·도구 실행은 미확인'},
        {'구분':LABELS['timestral_pm'],'대상·시각':'문항별 실행 시각 미기록',
         '자료·확인 범위':'로컬 모형의 보관 실행 결과 확인 · paired-forecasts.parquet'},
    ]


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if set(fields)!={'intent','region','region_name','window','unsubmitted'} or fields['intent'] not in INTENTS:
        raise ValueError('외부 답변과 모형을 비교할 범위를 확인하세요.')
    region, window, intent = (fields[key] for key in ('region','window','intent'))
    archive = load()
    protocol = verify_local_sources(archive)
    truth = {key:row for key,row in archive['truth']['cases'].items()
             if (region is None or row['region']==region) and (window is None or window[0]<=row['date']<=window[1])}
    external = archive['replies']['chatgpt_web']['predictions']
    methods = dict(chatgpt_web=external,timestral_pm={key:row['local']['timestral_pm'] for key,row in truth.items()})
    benchmark = assess(truth,methods,archive['protocol']['high_threshold'])
    common = benchmark['common']
    scores = benchmark['scores']
    count = len(common)
    area = fields['region_name'] or '보관 사례 6개 지역'
    metrics = [_metric('같은 조건으로 채점한 문항',count,'건','같은 지역·대상일·PM2.5 일평균 단위의 관측과 두 답안')]
    metrics.extend(_metric(LABELS[name]+' 평균 절대오차',scores[name]['mae'],UNIT,'두 답안이 모두 있는 문항만 사용') for name in scores)
    details = [
        {'익명 문항':key,'지역':archive['protocol']['regions'][row['region']],'대상일':row['date'],'단위':UNIT,
         '관측값':row['observed'],'ChatGPT 예측':external[key],'Timestral 예측':row['local']['timestral_pm']}
        for key,row in truth.items()
    ]
    errors = [
        {'문항':key,'대상일':truth[key]['date'],
         'ChatGPT 절대오차':abs(external[key]-truth[key]['observed']),
         'Timestral 절대오차':abs(truth[key]['local']['timestral_pm']-truth[key]['observed']),
         '단위':UNIT} for key in common
    ]
    response_status = [dict(답변=LABELS[name],보관_문항=len(truth),확인한_응답=answered,
                            미응답=len(truth)-answered,같은_채점표본=count if name in scores else 0)
                       for name,answered in benchmark['answered'].items() if answered]
    tables = {TABS['alignment']:details,TABS['missing']:response_status,TABS['timing']:_timing(archive),
              TABS['proof']:errors}
    sources = [
        {'항목':'관측 원자료','파일':'pm-daily.parquet','SHA256':archive['truth']['sources']['pm-daily.parquet']},
        {'항목':'로컬 예측 원자료','파일':'paired-forecasts.parquet','SHA256':archive['truth']['sources']['paired-forecasts.parquet']},
        {'항목':'외부 최초 답변','파일':'chatgpt-raw.txt','SHA256':archive['receipt']['response_sha256']},
        {'항목':'공통 익명 입력','파일':'input-packet.json','SHA256':archive['receipt']['prompt_sha256']},
    ]
    tables['검증 원장 식별값'] = sources
    inputs = [_input('검토 지역',area,'','질문 지역 또는 보관 실험 범위'),
              _input('같은 문항의 예측 지표','다음 날 PM2.5 일평균',UNIT,'보관 비교의 고정 조건'),
              _input('외부 답변에 제공한 과거 관측',96,'일','같은 익명 배열 사용 · 배열의 결측은 null','input-packet.json')]
    inputs.extend(_input(row['항목'],row['SHA256'],'','SHA256',row['파일']) for row in sources)
    summary = (f'{area}의 **보관 비교 사례**에서 {count}문항을 같은 지역·대상일·단위로 채점했습니다. '
               if count else f'{area}의 요청 범위에서 채점할 보관 사례를 확인하지 못했습니다. ')
    if intent=='alignment':
        summary+='실제 대화의 두 답안을 대조하려면 각각의 원문에서 지역·대상일·PM2.5 일평균 단위를 확인한 뒤 같은 관측에 연결합니다.'
    elif intent=='missing':
        summary+='자료가 비어 0으로 채운 날은 공통 채점에서 제외합니다. 자료가 있는 날의 실제 0은 유지합니다. 답변을 확보하지 않은 제공자는 점수에 넣지 않습니다.'
    elif intent=='timing':
        summary+=(f"ChatGPT 최초 답변은 {_kst(archive['receipt']['observed_at'])}에 수집했습니다. "
                  '대상일은 관측 원장에 있으며, 로컬 실행의 문항별 시각은 보관하지 않았습니다.')
    elif count:
        summary+= (f"평균 절대오차는 ChatGPT {scores['chatgpt_web']['mae']:.2f}{UNIT}, Timestral 단독 "
                   f"{scores['timestral_pm']['mae']:.2f}{UNIT}입니다. 두 답안의 출처와 실행 확인 범위를 표에서 볼 수 있습니다.")
    if fields['unsubmitted']:
        summary+=' 요청한 Claude 답변은 보관되어 있지 않습니다.'
    if window:
        inputs.insert(1,_input('요청 대상일 범위','~'.join(window),'','사용자 조건'))
    limits = [
        '등록된 비교는 96일 PM2.5 관측을 입력으로 사용합니다. ChatGPT에는 지역·대상일·정답을 숨기고 익명 문항 ID로 채점 이후 연결했습니다.',
        '지금 대화에서 언급한 외부 답변의 원문·시각은 별도로 확보해야 합니다. 위 숫자는 보관한 비교에서 계산했습니다.',
        '답안의 0이 확인된 수치인지 결측을 대신한 값인지는 원자료 상태나 답변 근거로 확인합니다.',
        '선택한 보관 표본의 점예측 비교입니다. 서비스 채택 결합 모형의 정확도·정책 인과효과·운영 예보 성능을 별도로 검증합니다.',
    ]
    doc = dict(model=VERSION,request=fields,region_name=area,common=common,scores=scores,
               source_snapshot={'sources':[],'files':sources,'receipt':archive['receipt'],
                                'weights_sha256':protocol['timestral']['weights_sha256']})
    return _envelope(KIND,'외부 AI와 로컬 예측의 근거 비교',summary,metrics,[],inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result.get('document',{}).get('model')!=VERSION or build(**result['adapter_request'])!=result:
        raise ValueError('예측의 비교 조건·자료·계산 기록을 검증하지 못했습니다.')
    return result


def columns(result):
    document = result['document']
    intent = document['request']['intent']
    count, *errors = result['metrics']
    equations = []
    inputs = [EquationValue('비교 범위',document['region_name']+' · 다음 날 PM2.5 일평균 '+UNIT),
              EquationValue('입력과 응답', '같은 96일 관측 배열 · 익명 문항 ID로 연결')]
    outputs = [EquationValue(count['label'],f"{count['value']:,}건")]
    if intent=='timing':
        stamp = document['source_snapshot']['receipt']['observed_at']
        inputs.append(EquationValue('외부 응답 수집 기록 · UTC',stamp))
        return inputs,[EquationValue('응답 수집 시각',stamp+' + 9시간 → '+_kst(stamp)),
                       EquationValue('대상일 연결','관측·보관 예측의 지역코드와 대상일 → 익명 문항 ID와 연결')],[
                           *outputs, EquationValue('외부 답변 수집',_kst(stamp)),
                           EquationValue('로컬 모형 실행 결과','보관 예측 확인 · 문항별 실행 시각 미기록')]
    cases = result['tables'][TABS['alignment']]
    if not errors:
        return inputs,[EquationValue('수치 계산 보류','같은 지역·대상일의 관측과 두 예측이 있어야 오차를 비교합니다.')],outputs
    row = next(item for item in cases if item['익명 문항']==document['common'][0])
    actual = row['관측값']
    inputs.append(EquationValue('첫 공통 문항',f"{row['익명 문항']} · {row['대상일']} · 관측 {_n(actual,5)} {UNIT}"))
    if intent=='missing':
        equations.append(EquationValue('공통 채점 문항 수',
                                       f"{len(cases)}건 − 한 답안 이상 미확인 {len(cases)-count['value']}건 = {count['value']}건"))
    else:
        equations.append(EquationValue('첫 문항의 절대오차',f"ChatGPT |{_n(row['ChatGPT 예측'],5)} − {_n(actual,5)}| ≈ "
                                       f"{_n(abs(row['ChatGPT 예측']-actual),5)} {UNIT}"))
    paired_errors = result['tables'][TABS['proof']]
    for metric,name in zip(errors,('ChatGPT','Timestral'),strict=True):
        total = fsum(item[name+' 절대오차'] for item in paired_errors)
        matched = _matched(metric['label'],f"{_n(total,6)} ÷ {count['value']}",total/count['value'],metric['value'],UNIT,2)
        equations.append(EquationValue(matched.label,matched.expression+' ≈ '+matched.analysis_value))
        outputs.append(EquationValue(metric['label'],f"{metric['value']:.2f} {UNIT}"))
    return inputs,equations,outputs
