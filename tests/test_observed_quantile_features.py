import numpy as np
import pandas as pd
from clicomap.research_validation.observed_quantile_features import features
from clicomap.research_validation.timestral_covariate_inputs import GAS_FIELDS,WEATHER_FIELDS


def test_target_and_future_cannot_change_predictors_or_past_missingness():
    days=pd.date_range('2024-01-01',periods=40)
    gases=pd.DataFrame({field:np.arange(40,dtype=float) for field in GAS_FIELDS},index=days)
    weather=pd.DataFrame({field:-np.arange(40,dtype=float) for field in WEATHER_FIELDS},index=days)
    weather['publication_delay_hours_assumed']=48;weather['publication_time_verified']=False
    gases.loc[days[27],GAS_FIELDS]=np.nan
    before=features(gases,weather,'combined_delay48h');day=days[30]
    gases.loc[day:]=1e6;weather.loc[day:,WEATHER_FIELDS]=1e6
    after=features(gases,weather,'combined_delay48h')
    pd.testing.assert_frame_equal(before.loc[:day],after.loc[:day])
    assert pd.isna(before.loc[day,'no2_ppb_latest']) and before.loc[day,'no2_ppb_previous']==26
    assert before.loc[day,'temperature_c_latest']==-29
