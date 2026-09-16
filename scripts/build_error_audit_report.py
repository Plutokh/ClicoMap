"""Produce an executed companion notebook and a source-backed audit report."""
import contextlib
import io
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from clicomap.pipeline.common import ROOT, fingerprint, write_json, write_frame

OUT=ROOT/'clicomap/data/models/error_audit_v1'


def table(frame):
    def fmt(v):
        if isinstance(v,(float,np.floating)):
            return f'{v:.2f}' if np.isfinite(v) else '—'
        if isinstance(v,pd.Timestamp):
            return v.strftime('%Y-%m-%d')
        return str(v)
    lines=['| '+' | '.join(map(str,frame.columns))+' |','| '+' | '.join(['---']*len(frame.columns))+' |']
    lines += ['| '+' | '.join(fmt(v) for v in row)+' |' for row in frame.itertuples(index=False,name=None)]
    return '\n'.join(lines)


def notebook():
    cells=[{'cell_type':'markdown','metadata':{},'source':[
        '# 큰 예측오차와 관측 정답 감사\n',
        '기존 2023~2025년 연구 재현 결과만 사용한다. 새 계절 정답은 열지 않는다. '
        '전체 원시 XLSX 검사는 scripts/audit_prediction_errors.py에 있으며, '
        '이 노트북은 저장된 근거를 다시 계산한다. 원시 내보내기는 도시대기·비음수 정제 후 값이다.\n',
        '급상승 분류는 실제 정답을 보고 나눈 사후 진단이며 운영 중 사전 판별을 뜻하지 않는다.\n']}]
    codes=[
        "from pathlib import Path\nimport json\nimport numpy as np\nimport pandas as pd\n"
        "ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/models/error_audit_v1').exists())\n"
        "OUT=ROOT/'clicomap/data/models/error_audit_v1'\n"
        "done=json.loads((OUT/'audit_complete.json').read_text(encoding='utf-8'))\n"
        "x=pd.read_parquet(OUT/'region_day_audit.parquet')\n"
        "assert not x.duplicated(['sgg_code','date']).any()\n"
        "np.testing.assert_allclose(x.pm25,x.recomputed,atol=1e-10,rtol=0,equal_nan=True)\n"
        "print({k:v for k,v in done.items() if k!='code'})\n",
        "rows=[]\nfor year,g in x.loc[x.pm25.notna()].groupby('year'):\n"
        "    err=g.prediction-g.pm25\n    big=err.abs().ge(20)\n"
        "    rise=(g.pm25-g.pm_mean_01_20).ge(20)\n"
        "    rows.append({'year':year,'n':len(g),'large_n':int(big.sum()),'large_sse_share':float((err[big]**2).sum()/(err**2).sum()),'rise_n':int(rise.sum()),'rise_rmse':float(np.sqrt((err[rise]**2).mean()))})\n"
        "print(pd.DataFrame(rows).to_string(index=False))\n",
        "hourly=pd.concat([pd.read_parquet(p) for p in sorted((OUT/'hourly').glob('*.parquet'))],ignore_index=True)\n"
        "assert not hourly.duplicated(['station_code','date','hour']).any()\n"
        "stations=hourly.groupby(['sgg_code','station_code','date']).pm25.agg(['mean','count']).reset_index()\n"
        "stations.loc[stations['count']<18,'mean']=np.nan\n"
        "region=stations.groupby(['sgg_code','date'])['mean'].mean().rename('hourly_rebuilt').reset_index()\n"
        "matched=x.loc[x.date.isin(hourly.date)].merge(region,on=['sgg_code','date'],how='left',validate='one_to_one')\n"
        "np.testing.assert_allclose(matched.pm25,matched.hourly_rebuilt,atol=1e-10,rtol=0,equal_nan=True)\n"
        "print('Hourly exports independently reaggregated:',len(matched),'region-days; exact label agreement')\n",
        "peak=hourly.loc[hourly.date.eq('2025-03-26') & hourly.sgg_code.isin(['47170','47900'])]\n"
        "print(peak.groupby(['sgg_code','station_code']).pm25.agg(['count','mean','min','max']).to_string())\n"
        "print('Hours >=150 per station:')\n"
        "print(peak.assign(high=peak.pm25.ge(150)).groupby(['sgg_code','station_code']).high.sum().to_string())\n",
        "events=pd.read_parquet(OUT/'events.parquet')\n"
        "large=pd.read_parquet(OUT/'large_errors.parquet')\n"
        "np.testing.assert_allclose(events.set_index('event_id').sse.sort_index(),large.groupby('event_id').squared_error.sum().sort_index(),rtol=0,atol=1e-8)\n"
        "print(pd.read_parquet(OUT/'event_context.parquet')[['event_id','start','end','n','regions','year_sse_share','median_actual','median_cams','median_prediction']].to_string(index=False))\n"
    ]
    namespace={}
    for i,code in enumerate(codes,1):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(code,f'<audit-notebook-cell-{i}>','exec'),namespace)
        cells.append({'cell_type':'code','metadata':{},'source':code.splitlines(keepends=True),'execution_count':i,
            'outputs':[{'output_type':'stream','name':'stdout','text':output.getvalue().splitlines(keepends=True)}]})
    path=ROOT/'docs/notebooks/ERROR_AUDIT_2026-09-13.ipynb'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps({'cells':cells,'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},'language_info':{'name':'python','version':sys.version.split()[0]}},'nbformat':4,'nbformat_minor':4},ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def build():
    done=json.loads((OUT/'audit_complete.json').read_text(encoding='utf-8'))
    summary=json.loads((OUT/'summary.json').read_text(encoding='utf-8'))
    signals=json.loads((OUT/'signal_diagnostics.json').read_text(encoding='utf-8'))
    context=pd.read_parquet(OUT/'event_context.parquet')
    detail=pd.read_parquet(OUT/'selected_event_detail.parquet')
    stations=pd.read_parquet(OUT/'raw_station_days.parquet')
    all_rows=pd.read_parquet(OUT/'region_day_audit.parquet')
    selected=stations.loc[stations.in_extreme_event]
    eligible=selected.loc[selected.eligible]
    missing_hour_days=eligible.loc[eligible.valid_hours.lt(24)]
    peaks=all_rows.nlargest(10,'abs_error')[['date','region','sgg_code','pm25','prediction','cams_pm25_forecast','pm_mean_01_20','station_n','neighbor_pm25_median']]
    peak_stations=stations.loc[stations.date.eq('2025-03-26') & stations.sgg_code.isin(['47170','47900'])]
    quality={'selected_station_days':len(selected),'eligible_selected_station_days':len(eligible),
        'eligible_selected_station_days_with_missing_hours':len(missing_hour_days),
        'selected_single_station_region_days':int(detail.station_n.eq(1).sum()),
        'pooled_vs_fixed_abs_difference_max':float(detail.pooled_minus_fixed.abs().max()),
        'pooled_vs_fixed_abs_difference_median':float(detail.pooled_minus_fixed.abs().median()),
        'median_vs_fixed_abs_difference_max':float(detail.station_median_minus_fixed.abs().max()),
        'without_highest_station_changes_gt20':int(detail.highest_station_influence.gt(20).sum()),
        'selected_event_max_station_range':float(detail.station_range.max())}
    write_json(OUT/'quality_sensitivity.json',quality)
    year_table=pd.DataFrame([{'연도':y,'유효 지역·일':v['n'],'큰 오차 건수':v['threshold_sensitivity']['20']['rows'],
        '큰 오차 비율(%)':v['large_error_rate']*100,'제곱오차 기여(%)':v['threshold_sensitivity']['20']['sse_share']*100,
        '과소/과대':f"{v['large_underprediction_rows']}/{v['large_overprediction_rows']}"} for y,v in summary['years'].items()])
    rise_table=pd.DataFrame([{'연도':y,'전체 RMSE':summary['years'][y]['rmse'],
        '급상승 건수':summary['strata'][y+'_rapid_rise']['n'],
        '급상승 RMSE':summary['strata'][y+'_rapid_rise']['rmse'],
        '급상승 편향':summary['strata'][y+'_rapid_rise']['bias'],
        '급상승 95% 포함률(%)':summary['strata'][y+'_rapid_rise']['coverage95']*100} for y in summary['years']])
    event_table=context[['event_id','start','end','n','regions','year_sse_share','median_actual','median_cams','median_prediction']].copy()
    event_table.year_sse_share*=100
    event_table.columns=['사건','시작','끝','큰 오차 지역·일','지역 수','연간 제곱오차 기여(%)','실측 중앙값','CAMS 중앙값','모델 중앙값']
    peak_table=peaks.drop(columns='sgg_code').copy()
    peak_table.columns=['날짜','지역','실측','모델','CAMS','전날 01~20시','측정소 수','근접 5지역 중앙값']
    station_table=peak_stations[['sgg_code','station_code','valid_hours','pm25','hourly_max','hours_ge150','consecutive_hours_ge150','pm25_gt_pm10_hours']].copy()
    station_table.columns=['지역 코드','측정소','유효 시간','일평균','시간 최고','150 이상 시간','150 이상 연속 시간','PM2.5>PM10 시간']
    report=f'''# 큰 예측오차와 관측 정답 감사 — 2026-09-13

## 결론

검사한 원본에서는 지역 정답을 만드는 중복·매핑·평균 계산 오류가 발견되지 않았다. 주요 문제는 실제 고농도와 급상승을 과소예측하는 데 있다. 다만 관측의 기기 정확성·교정 상태·실제 당시 잠정값까지 인증한 것은 아니다. 단일 측정소와 일부 시간 결측에 따른 대표성 문제는 별도로 남는다.

2023~2025년 저장 예측 274,000행 중 유효 정답 267,946행을 진단했다. 전체 36개월 측정소 일평균을 재집계했고, 상위 9개 사건이 걸친 **{done['raw_month_count']}개 월 원시 XLSX {done['raw_rows_audited']:,}행**을 다시 읽었다. 그 월의 전국 **{done['raw_region_days_recomputed']:,}개 지역·일**을 원본에서 재계산한 최대 정답 차이는 **{done['max_raw_label_difference']}**였다. 모델 재학습·정답 삭제·독립 검증은 수행하지 않았다.

## 범위와 선정 방식

- 기준 예측: `season_calibration_v1/static_2023~2025.parquet`의 CAMS 점모델과 정적 95% 구간. 2023/2024 개발, 2025 재사용 진단이다.
- 큰 오차: 절대오차 ≥20 µg/m³. 10/20/30 기준 민감도도 `summary.json`에 기록했다. 이 기준은 탐색용이며 운영 경보 기준이 아니다.
- 사건: 큰 오차가 난 지역·일 중 같은/접경 지역과 같은/연속 날짜로 연결되는 묶음. 물리적으로 같은 원인이라는 판정이 아니며, 군도 등 비접경 지역은 갈라질 수 있다. 연도별 제곱오차 합 상위 3개 사건을 원시 검수 대상으로 삼았다.
- 이웃: 고정 시군구 경계 중심점 기준 근접 5개 지역. 실제 최근접 측정소나 바람 방향을 뜻하지 않는다. 거리와 관측 가능 이웃 수를 행별 저장했다.
- 대상일 ERA5 풍속·혼합층·강수는 사후 진단에만 사용했다. 풍속 <2 m/s, 혼합층 <500 m의 정체 근사 표시는 인과 판정이 아니다.
- 정답: 도시대기망, 01~24시 KST, 측정소별 유효 관측 ≥18시간의 일평균을 같은 지역에서 동일 가중 평균. 면적 평균·인구 가중 평균은 아니다.

## 1. 소수의 큰 오차가 차지하는 비중

{table(year_table)}

2025년 상위 10개 오차 행만으로 제곱오차의 {summary['years']['2025']['top10_rows_sse_share']*100:.2f}%를 차지한다. 수치는 이상치를 제거했을 때의 개선 성능이 아니다. 전체 행을 유지한 상태에서 실패 기여를 분해한 것이다.

## 2. 주요 사건 9개

{table(event_table)}

표의 농도 중앙값과 제곱오차 기여는 해당 사건에서 큰 오차 기준을 충족한 지역·일만의 값이다. 사건 전 기간·전국 평균으로 해석하면 안 된다.

확인한 사건 맥락:

- 2025-03-22~28: 경북 산불과 시공간적으로 겹친다. [3월 26일 정부 상황자료](https://www.opm.go.kr/opm/news/press-release.do?articleNo=158666&attachNo=146775&mode=download)는 22일 의성 발화 및 강한 서풍에 따른 안동·청송·영양·영덕 방향 확산을 설명한다. 개별 측정소의 산불 기여율은 이번 자료만으로 정량 확정하지 않았다.
- 2023-04-06~07: [환경부 당시 보도자료](https://www.mcee.go.kr/home/web/board/read.do?boardId=1593035&boardMasterId=939&menuId=10598)는 대전·충남·호남의 전일 잔류와 국외 유입이 겹친 고농도 상황을 설명한다. 검색 색인 본문으로 확인했으며 원문 직접 열람은 실패했다. 이 사건을 단순히 '황사'라고 분류하지 않는다.
- 2024-02-01~03: [전북 보건환경연구원 발표](https://www.jeonbuk.go.kr/newsroom/board/view.jeonbuk?boardId=BBS_0000090&dataSid=538989)는 2월 1일 국외 유입과 전일 잔류 축적을 설명한다. 검색 색인에서 확인한 내용이며 전국 모든 사건 행의 원인으로 확대하지 않는다.
- 2023년 1월 사건은 [부산시 비상저감조치 발표](https://www.busan.go.kr/nbtnewsBU/1552493), 2025년 1월 사건은 [예산군 공식 공지](https://www.yesan.go.kr/bbs/BBSMSTR_000000000046/view.do?nttId=B000000160546To3fY4)와 시기가 겹친다. 이 공지는 고농도 발생의 보조 근거다.
- 나머지 사건은 관측 상승·공간 동시성까지 확인한 상태다. 구체적인 배출원·국외 유입·황사 비중은 미확정으로 남긴다.

## 3. 가장 큰 오차의 원시 관측 근거

{table(peak_table)}

2025-03-26 안동·예천의 원시 측정소별 상세:

{table(station_table)}

유효 시간과 지속시간으로 한 시간의 단발 이상치인지 확인했다. 여러 지역의 동시 고농도, 안동·예천 측정소 간 비교, 당시 산불 기록을 합쳐 판단해야 한다. 이 날짜의 안동과 예천은 각각 유효 측정소가 하나이므로 지역 전체를 대표하는 정도의 불확실성이 남는다.

2023-04-06 영광군 측정소 336461은 21개 유효 시간 평균 129.14, 시간 최고 234, 100 이상 13시간이다. 01~03시 PM2.5가 빠져 저농도 시간의 결측이 평균을 높였을 가능성은 있다. 관측된 합을 24로 나누는 극단적 0 대체 민감도에서도 113.0으로 예측 35.53을 크게 웃돈다. 이는 결측값 추정이나 정답 수정이 아니다. 해당 시간대 PM10은 존재하지만 그 값으로 PM2.5를 채우지 않았다.

## 4. 관측 품질과 평균 산정

- 36개월 측정소 캐시에서 키 중복과 18시간 미달값 유입을 검사했고 모든 지역 정답을 재현했다.
- 선택한 원시 월에서 도시대기망 내 시간 키 중복 **{done['urban_duplicate_rows']}건**, 미매핑 행 **{done['unmapped_urban_rows']}건**. 여러 망에 중복 등장한 측정소는 전체 중복으로 따로 계수하고 도시대기망만 선택했다.
- 선정 사건의 유효 측정소·일 {len(eligible):,}개 중 **{len(missing_hour_days):,}개**는 18~23시간만 존재한다. 규칙을 통과했더라도 누락 시간의 농도가 다르면 일평균이 달라질 수 있다.
- 선정 사건 {len(detail):,}개 지역·일 중 **{quality['selected_single_station_region_days']:,}개**는 유효 측정소가 하나다. 전체 분포에서는 측정소가 하나라고 항상 오차가 더 크지는 않았으므로, 일괄 제외 근거로 사용하지 않는다.
- 동일 측정소 가중 평균과 유효 관측 시간을 모두 합친 평균의 차이는 중앙값 **{quality['pooled_vs_fixed_abs_difference_median']:.3f}**, 최대 **{quality['pooled_vs_fixed_abs_difference_max']:.3f} µg/m³**. 후자는 현재 정의와 다른 추정량이므로 계산 버그로 부르지 않는다.
- 가장 높은 측정소 하나를 제외하면 평균이 20 이상 바뀌는 사건 행 **{quality['without_highest_station_changes_gt20']}개**. 측정소 제외 결과는 영향도 진단용이다.
- PM2.5가 PM10보다 큰 시간도 따로 기록했다. 기기별 측정오차·결측·시간 집계 차이의 가능성이 있어 이 조건만으로 값을 삭제하지 않는다. 기관의 측정기 교정·정도관리 이력은 확보하지 못했다.

## 5. 급상승을 놓치는 공통 약점

급상승은 대상일 실제 평균이 전날 01~20시 관측 평균보다 20 이상 높은 경우다. 실제 정답으로 나눈 사후 진단이며, 발행 전에 이 집단을 정확히 골라낼 수 있다는 뜻이 아니다.

{table(rise_table)}

2025년 큰 오차 600개 중 직전 관측 평균이 없는 것은 **{signals['2025']['large_error_rows_cutoff_missing']}개**뿐이다. 결측 입력만 해결해도 이 문제가 사라질 것으로 볼 수 없다. 2025년 실제 농도가 해당 모델 학습자료 최대치 {signals['2025']['train_target_max']:.3f}를 넘은 행은 {signals['2025']['test_rows_above_train_max']}개다. 학습 범위를 벗어난 산불 강도와 일반 급상승 실패를 나누어 다뤄야 한다.

두 가지 오차 경로를 구분한다.

1. **입력 예보부터 낮은 경우:** 산불 사건 중앙값 실측 103.58, CAMS 29.02, 모델 45.31. 새로운 배출·이동 정보를 검토할 근거다.
2. **이미 존재하는 신호를 최종 모델이 약하게 반영한 경우:** 2025-12-07 사건 중앙값 실측 52.26, CAMS 51.66, 모델 24.90. 이 사건의 큰 오차 77행 모두 CAMS 원값이 최종 모델보다 실측에 가까웠다. 또 2025-03-27 안동은 전날 01~20시 관측 평균이 이미 255.40인데 실제 248.00에 대해 모델은 54.02였다. 새 입력 부족만이 아니라 높은 관측 상태를 다음 날 예측에 반영하는 방식도 점검해야 한다.

다만 CAMS를 항상 더 따라가도록 바꾸는 것은 근거가 부족하다. 발행 입력으로 정의할 수 있는 `CAMS−전날 관측 ≥20` 집단 전체에서 2025년 RMSE는 최종 모델 **{signals['2025']['signal_cams_minus_cutoff_ge20']['model_rmse']:.2f}**, CAMS 원값 **{signals['2025']['signal_cams_minus_cutoff_ge20']['cams_rmse']:.2f}**다. CAMS의 거짓 상승 신호를 줄이는 기존 보정도 유용하다. 알려진 실패 사건만 보고 결합 가중치를 바꾸지 않았다.

## 판정과 다음 개선 작업

| 발견 | 심각도·근거의 확실성 | 필요한 대응 |
|---|---|---|
| 주요 사건의 큰 과소예측과 구간 누락 | 높음·수치 근거 높음 | 급상승/수송/산불을 나눠 입력과 모델 비교 실험 설계 |
| 일부 사건에서 CAMS 상승 신호의 과도한 약화 | 높음·해당 사건의 수치 근거 높음 | 개발자료에서 실패 신호와 거짓 상승 신호를 함께 분석; 새 보류 평가 전 후보 고정 |
| 단일 측정소·18~23시간 평균의 대표성 | 중간·존재 근거 높음, 실제 편향 크기 미확정 | 측정소 수·유효시간 표시, 기관 품질 기록을 이용한 표적 확인 |
| 극단 관측의 기기 교정 상태 | 미확정 | 기관 정도관리 이력 없이는 참값 인증·오류 단정 모두 불가 |

다음 실험은 **기존 고농도 관측·CAMS 상승 신호를 과하게 낮추는 경우의 원인 분석**과, 발행 시각에 확보 가능한 주변 지역 농도 변화·수송 기상 예보를 통한 **급상승 신호 보강**을 나누어 설계해야 한다. 높은 전날 농도를 무조건 유지하는 방식도 급하강일의 과대예측을 키울 수 있으므로 함께 평가한다. 산불 사례에는 배출과 이동 경로 정보가 추가로 필요하다. 정적·적응형 봄 검증 모델은 그대로 보존하고, 이번 이미 본 사건으로 새 모델의 독립 성능을 주장하지 않는다.

## 재현 파일

- `scripts/audit_prediction_errors.py`: 원시 9개월·측정소 36개월·사건 추출. 완료된 감사 폴더는 덮어쓰지 않는다.
- `scripts/summarize_error_audit.py`: 입력 신호·급변·학습 범위의 추가 진단.
- `docs/notebooks/ERROR_AUDIT_2026-09-13.ipynb`: 실행 결과가 포함된 근거 재검산 노트북.
- `clicomap/data/models/error_audit_v1/`: 사건 목록, 지역·일 전체, 선택 사건 상세, 원시 시간별 부분집합, 집계·정답 비교·원본 SHA256 기록.
- 새 의미 검증 테스트 3개: 공간/시간 사건 분리와 결측 시간의 연속 고농도 계산. 기존 모델 학습 코드는 수정하지 않았다.
'''
    (ROOT/'docs/ERROR_AUDIT_2026-09-13.md').write_text(report,encoding='utf-8')
    path=notebook()
    write_json(OUT/'report_checks.json',{'notebook_cells_executed':5,'notebook':fingerprint(path),
        'report':fingerprint(ROOT/'docs/ERROR_AUDIT_2026-09-13.md'),'builder':fingerprint(__file__),
        'completed_at':pd.Timestamp.now(tz='UTC').isoformat()})
    print(json.dumps({'report':'docs/ERROR_AUDIT_2026-09-13.md','notebook_cells_executed':5,'quality':quality},ensure_ascii=True),flush=True)


if __name__=='__main__':
    build()
