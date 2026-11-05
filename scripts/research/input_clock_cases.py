"""Declared before integration: availability is a calculation input, not prose."""
RELEASE='관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘'
def t(text,version=None,**expect):return dict(text=text,version=version,expect=expect)
def f(key,*turns):return dict(id=key,turns=list(turns))
CASES=[
f('C01',t('서울 전체25구2025년 관측자료가 하루 지연될 때 Timestral PM 단독 예측 오차는?','v3',horizon=2,reference='timestral_pm'),
  t('고농도인 날은 얼마나 과소예측했어?','v3',horizon=2,subset='absolute',measure='underprediction'),
  t('2026년1월부터4월까지는?','v3',horizon=2,start='2026-01-01'),t('그래프로 보여줘','v3',horizon=2,view='series')),
f('C02',t('서울 강남구2025년 PM2.5 예측 오차를 비교해줘','v2'),t('전날 관측자료가 없고 하루 늦게 들어오면 포함률은?'),
  t('Timestral PM 단독으로 볼게','v3',horizon=2,reference='timestral_pm'),t(RELEASE,'v3',horizon=1,reference='timestral_pm')),
f('C03',t('서울 송파구2026년1월부터4월까지 관측자료가 지연될 때 PM2.5 예측 포함률은?'),
  t('비선형 회귀로 볼게'),t('24시간 늦어요','v3',horizon=2,reference='boosted_pm'),t('관측농도35이상인 날만','v3',horizon=2,operator='ge')),
f('C04',t('서울 강남구2025년 관측자료가48시간 지연될 때 Timestral PM 단독 오차는?'),t('2026년1월부터4월까지는?'),
  t('비선형 회귀로 볼게'),t('하루 지연으로 바꿀게','v3',horizon=2,reference='boosted_pm',start='2026-01-01')),
f('C05',t('서울 노원구2025년 관측자료가 하루 지연되고 주말만 PM2.5 포함률을 비교해줘'),
  t('선형 회귀로 볼게'),t('전체 관측의 평균 오차로 바꿔줘','v3',horizon=2,reference='ridge_pm',subset='all')),
f('C06',t('서울 금천구2025년 관측자료가 하루 지연될 때 관측농도35인 날 Timestral PM 단독 과소예측은?'),
  t('비선형 회귀로 볼게'),t('관측농도35이상인 날이야','v3',horizon=2,reference='boosted_pm',operator='ge',measure='underprediction')),
f('C07',t('서울 서초구2025년 관측자료가 하루 지연될 때 Chronos 예측 오차는?'),t('2026년1월부터4월까지는?'),
  t('그래프로 보여줘'),t('Timestral PM 단독으로 볼게','v3',horizon=2,start='2026-01-01',view='series')),
f('C08',t('서울 강남구2025년1·3·5월만 관측자료가 하루 지연될 때 PM2.5 예측 오차는?'),
  t('선형 회귀로 볼게'),t('2025년1월부터5월까지 연속 기간으로 볼게','v3',horizon=2,reference='ridge_pm',start='2025-01-01',end='2025-05-31')),
f('C09',t('서울 강남구2026년5월부터10월까지 관측자료가 하루 지연될 때 Timestral PM 단독의 고농도일 포함률은?','v3',horizon=2,subset='absolute'),
  t('관측농도50이상인 날은?','v3',horizon=2,operator='ge',threshold=50.,selected_n=0),
  t('관측농도35초과로 급상승한 날만','v3',horizon=2,subset='onset',operator='gt')),
f('C10',t('서울 강남구2025년 관측자료가 하루 지연될 때 PM2.5 예측 오차는?','v3',horizon=2),
  t('관측자료 지연 조건을 해제하지 말아줘','v3',horizon=2),t(RELEASE,'v3',horizon=1),t('이틀 전 관측까지만 사용할게','v3',horizon=2)),
f('C11',t('서울 마포구2025년 관측자료가 하루 지연될 때 PM2.5 예측 정확도를 비교해줘','v3',horizon=2),
  t('기존 기상 선택 모델로 볼게'),t('2026년1월부터4월까지는?'),t('최신 관측 유지로 볼게','v3',horizon=2,reference='persistence')),
f('C12',t('서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원해줘'),
  t('공개 참고 근거로 계획 만들기','pathway'),
  t('서울 강남구2025년 관측자료가 하루 지연될 때 Timestral PM 단독 PM2.5 예측 정확도는?','v3',horizon=2),
  t('이전 정책 검토로 돌아가기',restored=True)),
]
