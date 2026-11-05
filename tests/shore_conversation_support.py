"""Small conversation resources; public technical evidence remains byte-checked."""
import pandas as pd
from clicomap.data_access.shore_power import load_shore_power

QUESTION=('한 선박의 육상전력 전력량1000kWh를 이틀간 공급하는 가정을 비교해줘. '
    '정격축출력800kW, 발전효율90%, 연료밀도0.8504kg/L. '
    '부하25%에서 전력량40%, 부하62.5%에서 전력량60%. '
    '연료1500원/L, 전기200원/kWh, 모든 가격2027년.')


def resources():return dict(regions=[],capss=pd.DataFrame(),versions={},shore=load_shore_power())
