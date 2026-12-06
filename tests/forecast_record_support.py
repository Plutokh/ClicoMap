"""Shared actual-replay fixtures for first-screen and conversation checks."""
import pytest

from clicomap.assistant.conversation import respond
from clicomap.reporting.forecast_comparison_record import resolve
from portfolio_support import ADVANCE_OPENING, resources


NOTICE = ('차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
          '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
CANDIDATES = ('공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
              '고농도 최소 9일, 평상시 최대 20일')
WEIGHT = '고농도일 미대응이 평상시 시행보다 2배 더 부담이면 뭐가 나아?'
PAIR = 'Timestral과 비선형 회귀 중 더 정확한 쪽이 더 많이 대응했어?'
PLAIN_OPENING = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응 일정을 비교해줘. '
    '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
    '전날 관측까지, 예측 상한 기준, 예산 2억원. 같은 날 여러 조치 시행. 차량 운행제한 우선. '
    '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
    '분할 지급: 2026-01-01 8천만원, 2026-03-01 1억2천만원')


def ask(state, text, **kwargs):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, text, inputs, today='2026-11-18', **kwargs)


def project(state, **selection):
    return resolve(state['result']['document'], state['forecast_context'], selection=selection)


def funded_state():
    state = None
    for text in (ADVANCE_OPENING+' 환급은 취소 후 3일 뒤.', NOTICE, CANDIDATES,
                 '같은 후보 예보별 비교', '예산을 8억원까지 늘리면 목표를 맞출 수 있어?'):
        state = ask(state, text)
    return state


@pytest.fixture(scope='module')
def weighted():
    return ask(ask(funded_state(), WEIGHT), '최소 충족 예산으로')


@pytest.fixture(scope='module')
def day(weighted):
    return ask(ask(weighted, '4월 4일은 왜 대응하지 않았어?'), '후보 3번')
