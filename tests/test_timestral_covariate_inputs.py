import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.timestral_covariate_inputs import GAS_FIELDS,WEATHER_FIELDS,observed_inputs


def inputs(delay=0):
    days=pd.date_range('2024-01-01',periods=130)
    gases=pd.DataFrame({field:np.arange(len(days),dtype=float) for field in GAS_FIELDS},index=days)
    weather=pd.DataFrame({field:np.arange(len(days),dtype=float)*-1 for field in WEATHER_FIELDS},index=days)
    weather['publication_delay_hours_assumed']=delay;weather['publication_time_verified']=False
    return gases,weather


def test_covariates_are_past_only_for_every_channel_and_do_not_compress_gaps():
    gases,weather=inputs();target=gases.index[110]
    gases=gases.drop(gases.index[108]);before=observed_inputs(gases,weather,[target],'combined')
    gases.loc[target:]=99999;weather.loc[target:,WEATHER_FIELDS]=99999
    np.testing.assert_array_equal(before,observed_inputs(gases,weather,[target],'combined'))
    assert before.shape==(1,7,96) and before[0,0,-1]==109 and np.isnan(before[0,0,-2]) and before[0,3,-1]==-109


def test_assumed48hour_gas_delay_uses_calendar_days_and_wrong_weather_delay_rejected():
    gases,weather=inputs(48);target=gases.index[110];gases=gases.drop(gases.index[107])
    result=observed_inputs(gases,weather,[target],'combined_delay48h')
    assert np.isnan(result[0,0,-1]) and result[0,0,-2]==106
    with pytest.raises(ValueError,match='Wrong weather'):observed_inputs(gases,weather,[target],'combined')
    assert observed_inputs(gases,weather,[target],'pm_only') is None
