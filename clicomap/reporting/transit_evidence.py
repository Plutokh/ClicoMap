"""Explain what a public stop-event sample can support in a transit comparison."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from .worked_model import EquationValue


KIND = 'transit_evidence'
TITLE = '성남 버스 운행 표본과 승용차 전환 근거'
TABLE = '2007번 정류장 이벤트 · 평일 표본'
PATH = Path(__file__).resolve().parents[2]/'data/transit_demand/2026-11-22/seongnam-bus-events.json'
SNAPSHOT_SHA = '8868a59b2ff92d80628dc68530c38e5f3d8c17e90be5218a590980dc42c4f8c7'
SOURCES = (
    dict(title='성남시 버스 운행 이력 · 공공데이터포털',url='https://www.data.go.kr/data/15166462/fileData.do'),
    dict(title='국가교통DB · 통행일·수단·환승지·탑승 인원 조사',url='https://www.ktdb.go.kr/www/contents.do?key=15'),
    dict(title='성남시 · 2023년 출퇴근 전세버스 단계적 증차 계획',url='https://snvision.seongnam.go.kr/16753'),
    dict(title='성남시 · 정책실명제 사업내역서 출퇴근 전용 버스 배차 확대',
         url='https://www.seongnam.go.kr/contents/down/11271_34.pdf'),
)


@lru_cache(maxsize=1)
def snapshot():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest()!=SNAPSHOT_SHA:
        raise ValueError('성남 버스 공개 집계의 해시를 확인해 주세요.')
    return json.loads(raw)


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    data = snapshot()
    rows = [{'시간대':label,'분류 기준':data['windows'][label],
             **{event:data['counts'].get(label,{}).get(event) for event in ('정류장 도착','정류장 출발')}}
            for label in data['windows']]
    arrival = sum(row['정류장 도착'] for row in rows if row['정류장 도착'] is not None)
    departure = sum(row['정류장 출발'] for row in rows if row['정류장 출발'] is not None)
    summary = (f"성남 2007번의 2026년 9월 16일 공개 표본에는 정류장 도착 {arrival:,}건과 출발 {departure:,}건이 있습니다. "
               "주말은 표본이 없습니다. 승용차 전환량을 구하려면 같은 기간의 중복 제거 인통행에 이전 이동수단 조사와 차량 탑승 인원을 연결합니다.")
    inputs = [
        _input('관측 노선',data['route']+'번',basis='공개 운행 표본',source=SOURCES[0]['url']),
        _input('기록 시간','2026-09-16 05:54–23:14',basis='공개 운행 표본',source=SOURCES[0]['url']),
        _input('출퇴근 구간',data['windows']['평일 출퇴근'],basis='비교를 위한 시간대 구분'),
        *(_input(row['시간대']+' 정류장 이벤트',f"도착 {row['정류장 도착']:,}건 · 출발 {row['정류장 출발']:,}건",
                 basis='공개 파일 집계',source=SOURCES[0]['url']) for row in rows if row['정류장 도착'] is not None),
    ]
    metrics = [_metric('정류장 도착 이벤트',arrival,'건','공개 표본의 구간 합계'),
               _metric('정류장 출발 이벤트',departure,'건','공개 표본의 구간 합계')]
    tables = {TABLE:rows,'성남시 공표 계획 참고':[
        {'자료':'2023년 출퇴근 전세버스 안내','공표 내용':'광역 8개 노선 · 29대 단계적 증차','성격':'평일 계획'},
        {'자료':'2018년 9월 시작 정책실명제 사업내역','공표 내용':'증차·노선 개편 등 소요예산 736,000,000원','성격':'복합 사업의 공표 예산'},
    ]}
    doc = dict(source_snapshot={'sources':list(SOURCES),'sha256':data['sha256'],'attachment':data['attachment']},
               method='평일 시간대를 나눠 같은 노선의 정류장별 이벤트를 합산하고 인통행·승용차 전환 입력과 구분합니다.')
    notes = [
        f"빈 행 {data['blank_rows']:,}개를 제외한 공개 표본입니다. 정류장 도착과 출발은 각 정류장의 차량 이벤트입니다.",
        '승차 태그는 정류장 이벤트와 별도 자료입니다. 태그로 인통행을 구성할 때 환승의 중복과 집계 기간을 먼저 확인합니다.',
        '계획상의 차량 수와 소요예산은 사업 맥락입니다. 비교 대상의 실제 추가 운행거리, 지출, 승용차 전환을 따로 확인합니다.',
    ]
    return _envelope(KIND,TITLE,summary,metrics,rows,inputs,doc,notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def columns(result):
    sample = result['tables'][TABLE]
    inputs = [EquationValue('공개 표본','2007번 · 2026-09-16 05:54–23:14'),
              EquationValue('시간대',sample[0]['분류 기준']+' · 나머지 평일'),
              EquationValue('주말',sample[-1]['분류 기준'])]
    equations,outputs = [],[]
    for metric,event in zip(result['metrics'],('정류장 도착','정류장 출발'),strict=True):
        total = f"{metric['value']:,} 건"
        parts = ' + '.join(f"{row[event]:,}" for row in sample if row[event] is not None)
        equations.append(EquationValue(metric['label'],parts+' = '+total))
        outputs.append(EquationValue(metric['label'],total))
    return inputs,equations,outputs
