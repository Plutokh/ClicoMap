"""Frozen history payloads must survive sampled large-file media storage."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json

import pandas as pd
import pytest

from clicomap.planning.documents import dumps
from clicomap.planning.question_history import assess
from clicomap.reporting.question_history import csv_report, download_artifacts, html_report


@pytest.fixture
def record():
    dates=pd.to_datetime(['2024-01-01','2024-01-02','2025-01-01','2025-01-02'])
    data=dict(observed=pd.DataFrame(dict(sgg_code=['11680']*4,date=dates,pm25=[8.,9.,10.,11.],
        quality_flag=['observed']*4,is_real=[True]*4,is_interpolated=[False]*4,
        timezone=['Asia/Seoul']*4,source_sha256=['a'*64]*4)),
        weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측'})
    return assess(data,dict(question='합성 관측 비교',region='11680',region_name='합성 서울 강남구',
                            start='2025-01-01',days=2))


def test_three_files_keep_exact_serializers_and_frozen_record(record):
    before=deepcopy(record);bundle=download_artifacts(record)
    files={f['format']:f for f in bundle['files']}
    assert files['html']['data']==html_report(record).encode('utf-8')
    assert files['csv']['data']==csv_report(record).encode('utf-8')
    assert files['json']['data']==(dumps(record)+'\n').encode('utf-8')
    assert json.loads(files['json']['data'])==record
    rows=list(csv.DictReader(io.StringIO(files['csv']['data'].decode('utf-8-sig'))))
    assert json.loads(rows[0]['value_json'])==record
    assert record==before
    assert bundle['record_hash']==record['content_hash']
    for extension,file in files.items():
        assert file['sha256']==sha256(file['data']).hexdigest()
        assert file['file_name']==f"question-history-11680-2025-01-01-2025-01-02-{record['content_hash'][:12]}-{file['sha256']}.{extension}"
    record['daily'][0]['pm25']=999.
    assert json.loads(files['json']['data'])==before
    with pytest.raises(ValueError,match='변경'):
        download_artifacts(record)


def test_changed_unsampled_bytes_use_distinct_storage_even_with_same_record(record,monkeypatch):
    from clicomap.reporting import question_history as report
    from streamlit.runtime.media_file_storage import MediaFileKind
    from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
    # Equal-size synthetic renderer payloads differ outside the 64KiB head,
    # middle and tail used by the installed large-file media sampler.
    old='a'*(2*1024*1024)
    new=old[:131072]+'b'+old[131073:]
    monkeypatch.setattr(report,'html_report',lambda doc:old)
    first=download_artifacts(record)['files'][0]
    monkeypatch.setattr(report,'html_report',lambda doc:new)
    second=download_artifacts(record)['files'][0]
    assert len(first['data'])==len(second['data']) and first['data']!=second['data']
    storage=MemoryMediaFileStorage('/media')
    old_id=storage.load_and_get_id(first['data'],first['mime'],MediaFileKind.DOWNLOADABLE,first['file_name'])
    new_id=storage.load_and_get_id(second['data'],second['mime'],MediaFileKind.DOWNLOADABLE,second['file_name'])
    assert old_id!=new_id
    assert storage.get_file(old_id+'.html').content==first['data']
    assert storage.get_file(new_id+'.html').content==second['data']
    assert first['file_name']!=second['file_name']
    assert download_artifacts(record)['record_hash']==record['content_hash']


def test_same_record_repeats_the_same_names_and_bytes(record):
    assert download_artifacts(record)==download_artifacts(json.loads(dumps(record)))
