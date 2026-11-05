"""Registered before implementing the regional conversational adapter."""


def turn(text, *, pending=None, **expected):
    if pending:
        expected.update(no_result=True, pending=pending)
    return dict(text=text, expected=expected)


def result(text, **fields):
    return turn(text, version='question_forecast_review_v4', **fields)


def cases():
    return [
        dict(id='R01', turns=[
            result('울산 남구2026년1월부터4월까지 PM2.5 예측 오차를 비교해줘', region='31140', horizon=1),
            result('고농도 급상승일만 볼게', subset='onset'),
            result('놓친 날짜를 알려줘', display='decision', decision_view='misses'),
            result('상한이 기준을 넘으면 경보로 볼게', rule='upper'),
            result('오탐 날짜도 보여줘', decision_view='false_alarms'),
        ]),
        dict(id='R02', turns=[
            result('부산 강서구2025년 관측자료가 하루 지연될 때 Timestral PM2.5 포함률은?', region='26440', horizon=2),
            turn('기존 기상 모델로 볼게', pending='availability'),
            result('전날 관측까지 사용할게', reference='selected_weather', horizon=1),
            turn('계산시간도 알려줘', pending='cost'),
            result('비선형 회귀로 볼게', reference='boosted_pm', display='compute_cost'),
        ]),
        dict(id='R03', turns=[
            turn('남구2026년1월부터4월까지 PM2.5 예측 오차는?', no_result=True),
            result('부산 남구야', region='26290'),
            turn('관측농도40인 날 미탐은?', pending='criteria'),
            result('관측농도40이상인 날이야', event_threshold=40., event_operator='ge', display='decision'),
            result('상한 기준으로 볼게', rule='upper'),
        ]),
        dict(id='R04', turns=[
            turn('충남 당진시2026년5월부터10월까지 PM2.5 오차를 알려줘', pending='availability'),
            result('2026년1월부터4월까지로 바꿀게', region='44270'),
            turn('NOx도 같은 조건으로', pending='pollutant'),
            result('PM2.5로 볼게', region='44270'),
        ]),
        dict(id='R05', turns=[
            result('전남 여수시2025년 PM2.5 예측 오차는?', region='46130'),
            turn('2025년1·3·5월만 볼게', pending='date'),
            turn('상한 기준의 미탐을 봐줘', pending='date'),
            result('2025년1월부터5월까지 볼게', rule='upper', display='decision'),
            turn('관측자료가48시간 지연되면?', pending='clock'),
            turn('선형 회귀로 바꿔줘', pending='clock'),
            result('전날 관측까지 사용할게', reference='ridge_pm', horizon=1),
        ]),
        dict(id='R06', turns=[
            result('충남 태안군2025년 PM2.5 예측 오차를 보여줘', region='44825', pairs=360),
            result('관측농도1000초과인 날 포함률은?', focus_n=0),
            result('그 기준의 미탐과 오탐은?', display='decision', event_threshold=1000.),
            result('전체 관측의 평균 오차로 바꿔줘', display='accuracy', subset='all'),
        ]),
        dict(id='R07', turns=[
            result('울산 남구2025년 관측자료가 하루 지연될 때 비선형 회귀 PM2.5 과소예측은?', reference='boosted_pm', horizon=2),
            turn('서울 강남구로 바꿔줘', version='question_forecast_review_v3', region='11680', horizon=2),
            result('다시 울산 남구로 볼게', region='31140', reference='boosted_pm', horizon=2),
        ]),
        dict(id='R08', turns=[
            result('부산 남구2025년 PM2.5 예측 오차를 비교해줘', region='26290'),
            turn('Chronos로 볼게', pending='reference'),
            turn('2026년1월부터4월까지로 바꿔줘', pending='reference'),
            result('Timestral PM 단독으로 볼게', reference='timestral_pm', start='2026-01-01'),
        ]),
        dict(id='R09', turns=[
            result('검증한6개지역 전체2025년 PM2.5 예측 오차를 비교해줘', region='SIX_CASES', pairs=2185),
            result('고농도 급상승일의 미탐은?', subset='onset', display='decision'),
            result('자료가 하루 지연되면?', horizon=2),
            result('그래프로 보여줘', display='accuracy', view='series'),
        ]),
        dict(id='R10', turns=[
            result('울산 남구2026년1월부터4월까지 PM2.5 예측 오차는?', region='31140'),
            turn('90% 확률이면 경보로 볼게', pending='decision'),
            turn('부산 강서구로 바꿔줘', pending='decision'),
            result('확률 대신 상한 기준으로 검토할게', region='26440', rule='upper', display='decision'),
        ]),
        dict(id='R11', turns=[
            result('부산 강서구2026년1월부터4월까지 PM2.5 과소예측은?', region='26440'),
            turn('주말만 볼게', pending='criteria'),
            turn('이틀 전 관측까지 사용할게', pending='criteria'),
            result('전체 관측의 과소예측으로 볼게', subset='all', horizon=2),
        ]),
        dict(id='R12', turns=[
            result('충남 당진시2026년1월부터4월까지 PM2.5 오차는?', region='44270'),
            result('3월만 볼게', start='2026-03-01', end='2026-03-31'),
            result('고농도일 포함률로 볼게', subset='absolute'),
            result('계산시간도 알려줘', display='compute_cost'),
            result('미탐이 얼마나 있어?', display='decision'),
        ]),
    ]
