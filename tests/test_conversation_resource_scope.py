import pandas as pd
import pytest
from pathlib import Path

from clicomap.dashboard import planning_data as data
from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.conversation import respond


def test_conversation_inventory_never_opens_unneeded_weather_or_edge_tables(tmp_path,monkeypatch):
    monkeypatch.setenv('CLICOMAP_DATA_ROOT',str(tmp_path))
    directory=tmp_path/'processed';directory.mkdir()
    pd.DataFrame({'nox_tpy':[100.]}).to_parquet(directory/'capss_sector_yearly.parquet')
    (directory/'weather_sgg_daily.parquet').write_bytes(b'not a valid parquet')
    (directory/'spatial_edges.parquet').write_bytes(b'not a valid parquet')
    read=pd.read_parquet;opened=[]
    def checked(path,*args,**kwargs):
        path=Path(path)
        opened.append(path.name)
        assert path.name=='capss_sector_yearly.parquet'
        return read(path,*args,**kwargs)
    monkeypatch.setattr(pd,'read_parquet',checked)
    data._load_capss.clear()
    first=data.load_capss();first.loc[0,'nox_tpy']=-999
    assert data.load_capss().nox_tpy.iloc[0]==100.
    assert opened==['capss_sector_yearly.parquet']
    data._load_capss.clear()


@pytest.mark.parametrize('fail_version',[False,True])
def test_missing_or_invalid_inventory_keeps_regions_without_using_stale_capss(monkeypatch,fail_version):
    monkeypatch.setattr(data,'load_geography',lambda:pd.DataFrame(dict(sgg_code=['11680'],sido_name=['서울특별시'],sgg_short_name=['강남구'])))
    def unavailable(*args):raise ValueError('Simulated failed inventory admission')
    monkeypatch.setattr(data,'load_capss',(lambda:pd.DataFrame({'nox_tpy':[999.]})) if fail_version else unavailable)
    monkeypatch.setattr(data,'data_versions',unavailable if fail_version else lambda *a:{})
    resources,errors=ui._resources()
    assert resources['regions']==[dict(code='11680',name='서울특별시 강남구')]
    assert resources['capss'].empty and resources['versions']=={} and errors
    question='서울 강남구에서2027년1월부터1년간 첫해5억원으로 보일러 지원을 단계적으로 검토해줘'
    state=respond(None,question,resources,use_llm=False)
    state=respond(state,'공개 참고 근거로 계획 만들기',resources,use_llm=False)
    assert state['result'] and state['result']['kind']=='pathway',state['clarification']
