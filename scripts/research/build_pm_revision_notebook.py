"""Execute notebook cells with the project's installed, local Plotly runtime."""
import contextlib
import hashlib
import html
import io
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pandas as pd
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder
from clicomap.data_access.paths import REPOSITORY


def main():
    cells=[];previews=[];scope={'__name__':'__notebook__'};figures=0
    def markdown(text):
        cells.append(dict(cell_type='markdown',id=hashlib.sha256(text.encode()).hexdigest()[:8],metadata={},source=text.splitlines(True)))
        rendered=[]
        for line in text.splitlines():
            if not line:continue
            level=len(line)-len(line.lstrip('#'))
            tag=f'h{level}' if level and line[level:level+1]==' ' else 'p'
            rendered.append(f'<{tag}>'+html.escape(line[level:].strip() if tag!='p' else line)+f'</{tag}>')
        previews.append('<section>'+''.join(rendered)+'</section>')
    def code(text):
        outputs=[]
        def display(value):
            nonlocal figures
            if isinstance(value,pd.DataFrame):
                data={'text/html':value.to_html(index=False,escape=True),'text/plain':value.to_string(index=False)}
                previews.append('<div class="table">'+data['text/html']+'</div>')
            elif isinstance(value,go.Figure):
                rendered=value.to_html(full_html=False,include_plotlyjs=True if figures==0 else False)
                data={'application/vnd.plotly.v1+json':value.to_plotly_json(),'text/html':rendered}
                previews.append(rendered);figures+=1
            else:data={'text/plain':str(value)}
            outputs.append(dict(output_type='display_data',data=data,metadata={}))
        scope['display']=display
        captured=io.StringIO()
        with contextlib.redirect_stdout(captured):exec(compile(text,'<pm-revision-notebook>','exec'),scope)
        if captured.getvalue():outputs.insert(0,dict(output_type='stream',name='stdout',text=captured.getvalue().splitlines(True)))
        cells.append(dict(cell_type='code',id=hashlib.sha256(text.encode()).hexdigest()[:8],metadata={},source=text.splitlines(True),
            execution_count=sum(c['cell_type']=='code' for c in cells)+1,outputs=outputs))
    markdown('# PM2.5 큰 오차 진단과 모델 보완\n\n## tl;dr\n\n전날 시간대별 농도·가스·고정 주변 농도·분포 시차와 지역 회귀·비선형 후보를 비교합니다. '
        '지역별 이전 상반기의 오차로만 선택합니다. 2025년 지역 동일 가중 MAE는 4.977 → 4.266 µg/m³(14.28% 감소), 고농도 날짜는 6.04% 감소했습니다. '
        '명목 90% 범위의 실제 포함률은 83.13%입니다. 종로구 2023-01-07 급등일은 오히려 악화됐고, 별도 보관 v4의 동일 날짜 MAE 3.408이 이번 후보보다 작았습니다. '
        '이미 검토한 과거 자료의 시간 분리 재평가이며 미사용 미래자료 검증·정책 인과효과가 아닙니다.')
    code("from pathlib import Path\nimport json,hashlib\nimport numpy as np\nimport pandas as pd\nimport plotly.graph_objects as go\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())\nDATA=ROOT/'data/pm_model_revision/2026-10-14'\nREGION='11110'\nYEAR=2025\nreview=json.loads((DATA/'evaluation.json').read_text(encoding='utf-8'))\nfor name,item in review['outputs'].items():\n    assert hashlib.sha256((DATA/name).read_bytes()).hexdigest()==item['sha256']\npredictions=pd.read_parquet(DATA/'predictions.parquet')\nevents=pd.read_csv(DATA/'event_predictions.csv',dtype={'sgg_code':str},parse_dates=['date'])\nassociations=pd.read_parquet(DATA/'associations.parquet',filters=[('region','==',REGION)])\nsummary=next(s for s in review['summaries'] if s['test_year']==YEAR)\ndisplay(pd.DataFrame([{k:s[k] for k in ['test_year','region_count','paired_days','old_mae','new_mae','improvement_percent','old_interval_coverage','new_interval_coverage']} for s in review['summaries']]).round(4))")
    markdown('## Context & Methods\n\n### Key Assumptions\n\nY−2년까지 학습 → Y−1년 상반기 선택·재적합 → 하반기 잔차 보정 → Y년 평가입니다. '
        '대상일·전일 PM 결측은 제외합니다. 회귀는 학습 중앙값, 트리는 학습한 분기로 다른 입력 결측을 처리합니다. 시간별 원장의 날짜는 관측일+1입니다. '
        '당시 발표 시점의 이용 가능성은 미검증입니다. 1·2·3–4·5–7일 묶음과 후보 사양은 분석 설계이며 물리 상수가 아닙니다. 전국은 지역 동일 가중입니다. '
        '2023·2025를 이미 살펴봤고 후보 추가도 했으므로 새 미사용 자료의 성능으로 주장하지 않습니다.')
    markdown('## Data\n\nAirKorea 일평균·시간별 관측, ERA5 재분석 기상, 고정 경계를 사용합니다. 원본과 동결 모형은 보존했습니다. '
        '4개 원본 시간별 책에서 270 지역·일을 다시 집계했습니다. 평균 계산은 별도로 작성하고 지역 매핑은 기존 동결 mapper를 재사용했습니다.')
    code("raw=json.loads((DATA/'raw_intraday_check.json').read_text(encoding='utf-8'))\ndisplay(pd.DataFrame([{'검사 지역·일':raw['region_days'],'변수':key,'최대 절대 차이':value} for key,value in raw['max_abs_difference'].items()]))\ndisplay(pd.DataFrame([{'자료':key,'경로':item['path'],'SHA256':item['sha256']} for key,item in review['input_hashes'].items()]))")
    markdown('## Results\n\n### 1. 큰 오차 사례의 실측과 개선 전후\n\n공고일은 날짜 표지이며 예측의 정책 입력이 아닙니다. 옅은 배경은 직전·직후 3일입니다. 남은 오차도 보존하며 차이를 정책효과로 해석하지 않습니다.')
    code("case=events.loc[events.sgg_code.eq(REGION)&events.date.between('2022-12-31','2023-01-14')].sort_values('date')\nfig=go.Figure()\nfor key,label,color,dash in [('observed','실측','#176e87','solid'),('baseline','기존','#bd7c30','dash'),('revision','보완','#6b65b9','dot')]:\n    fig.add_trace(go.Scatter(x=case.date,y=case[key],name=label,mode='lines+markers',line=dict(color=color,dash=dash),connectgaps=False))\nfig.add_vrect(x0='2023-01-03 12:00',x1='2023-01-06 12:00',fillcolor='#6a9bc3',opacity=.12,line_width=0)\nfig.add_vrect(x0='2023-01-07 12:00',x1='2023-01-10 12:00',fillcolor='#ae83ba',opacity=.12,line_width=0)\nfig.add_vline(x='2023-01-07',line_color='#777777')\nfig.update_layout(title='종로구 · 2023년 1월 7일 전후 · 하루 앞 과거 재현',yaxis_title='PM2.5 (µg/m³)',yaxis_rangemode='tozero',height=390,template='plotly_white',legend_orientation='h')\nfig.update_xaxes(tickvals=case.date.iloc[[0,7,14]],tickformat='%m-%d')\ndisplay(fig)\nfocus=case.loc[case.date.eq('2023-01-07')].copy()\nfocus['기존 오차']=focus.observed-focus.baseline\nfocus['보완 오차']=focus.observed-focus.revision\ndisplay(focus[['date','observed','baseline','revision','기존 오차','보완 오차','selected_model']].round(3))")
    markdown('### 2. 놓친 전날 시간대별 상태\n\n초반·늦은 농도는 모두 예측 대상일의 전날입니다. 원자료 시각 01–06 / 19–24 구간이며 참여 측정소는 다를 수 있습니다. 입력 누락을 확인했지만 날짜별 오차 전체의 원인 기여율로 해석하지 않습니다.')
    code("fig=go.Figure()\nfor key,label,color in [('pm_lag_1','전날 일평균','#777777'),('state_pm_early6_lag1','전날 초반 6시간','#bd7c30'),('state_pm_late6_lag1','전날 늦은 6시간','#176e87')]:\n    fig.add_trace(go.Scatter(x=case.date,y=case[key],name=label,mode='lines+markers',line=dict(color=color),connectgaps=False))\nfig.update_layout(title='예측 대상일에 입력한 전날 농도',yaxis_title='PM2.5 (µg/m³)',yaxis_rangemode='tozero',height=380,template='plotly_white',legend_orientation='h')\nfig.update_xaxes(tickvals=case.date.iloc[[0,7,14]],tickformat='%m-%d');display(fig)\ndisplay(focus[['date','pm_lag_1','state_pm_early6_lag1','state_pm_late6_lag1','late6_minus_prior_daily','neighbor_pm25@1']].round(3))")
    markdown('### 3. 변수 간 시간차 관계\n\n2018~2023년 종로구의 계절·추세·요일 보정 후 관계입니다. k=0은 사후 같은 날 관계이며 예측 입력에 넣지 않습니다. 최대 상관의 시차가 원인의 전달 지연을 뜻하지 않습니다. '
        '조건부 계수는 다른 입력·달력을 함께 통제한 탐색적 관계입니다. 95% 달력 14일 HAC 범위에 다중 비교 보정은 적용하지 않았습니다.')
    code("fig=go.Figure()\nfor field,label,color in [('late_pm25','늦은 6시간 PM2.5','#176e87'),('co_ppm','CO','#bd7c30'),('neighbor_pm25','주변 PM2.5','#6b65b9'),('wind_speed_mean_ms','풍속','#b36b86')]:\n    rows=associations.loc[associations.method.eq('calendar_adjusted')&associations.predictor.eq(field)&associations.target.eq('pm25')].sort_values('lag_days')\n    fig.add_trace(go.Scatter(x=rows.lag_days,y=rows.correlation,mode='lines+markers',name=label,line=dict(color=color),customdata=rows.n,hovertemplate='k=%{x}일 · r=%{y:.3f} · 유효 %{customdata}쌍<extra></extra>',connectgaps=False))\nfig.update_layout(title='종로구 · 2018~2023년 · 달력 보정 후 시간차 관계',xaxis_title='X(t−k)와 PM2.5(t) · 달력 시차 k (일)',yaxis_title='상관계수',yaxis_range=[-1,1],xaxis_dtick=1,height=380,template='plotly_white',legend_orientation='h');display(fig)\ncoeff=pd.read_parquet(DATA/'conditional_lags.parquet',filters=[('region','==',REGION)])\ndisplay(coeff.loc[coeff.predictor.isin(['late_pm25','co_ppm','neighbor_pm25']),['predictor','lag_block','coefficient','low_95','high_95','n']].round(4))")
    markdown('### 4. 전국 같은 날짜의 개선 전후\n\n점 하나가 한 지역입니다. 대각선 아래이면 보완 MAE가 작습니다. 날짜별 모든 지역을 함께 묶은 7·14·28일 블록 재표집은 공간 동반 변화를 유지하지만 시간적 안정성을 가정합니다.')
    code("yearly=predictions.loc[predictions.test_year.eq(YEAR)].copy()\nyearly['old_loss']=(yearly.observed-yearly.baseline).abs()\nyearly['new_loss']=(yearly.observed-yearly.revision).abs()\nregional=yearly.groupby('sgg_code')[['old_loss','new_loss']].mean()\nassert np.isclose(regional.old_loss.mean(),summary['old_mae'],rtol=0,atol=1e-12)\nassert np.isclose(regional.new_loss.mean(),summary['new_mae'],rtol=0,atol=1e-12)\nfig=go.Figure(go.Scatter(x=regional.old_loss,y=regional.new_loss,mode='markers',text=regional.index,name='지역',marker=dict(color='#176e87',size=6,opacity=.65)))\nlimit=float(max(regional.max())*1.05)\nfig.add_trace(go.Scatter(x=[0,limit],y=[0,limit],mode='lines',name='동일 MAE',line=dict(color='#777777',dash='dash')))\nfig.update_layout(title=f'{YEAR}년 · {len(regional)}개 지역 · 같은 {len(yearly):,} 지역·일',xaxis_title='기존 MAE (µg/m³)',yaxis_title='보완 MAE (µg/m³)',xaxis_range=[0,limit],yaxis_range=[0,limit],height=480,template='plotly_white');display(fig)\ndisplay(pd.DataFrame(summary['paired_gain_intervals']).round(4))\ndisplay(pd.DataFrame([{'범위':'전체','기존 MAE':summary['old_mae'],'보완 MAE':summary['new_mae']},{'범위':'학습 고농도 경계 초과','기존 MAE':summary['high_training_p80']['old_mae'],'보완 MAE':summary['high_training_p80']['new_mae']}]).round(3))")
    markdown('### 5. 추가 입력군과 남은 불확실성\n\n동일한 31잎 비선형 사양의 일별 입력 → 시간대별 추세 → 가스·주변·시차 묶음을 비교합니다. 묶음 개선을 변수별 원인 기여율로 나누거나 더하지 않습니다. '
        '다른 후보도 이전 상반기에서만 선택했습니다. 보관된 v4는 학습·선택·보정 절차가 달라 시차 정보만의 통제 실험이 아닙니다.')
    code("ablations=pd.read_csv(DATA/'ablations.csv');display(ablations.loc[ablations.test_year.eq(YEAR)].round(4))\ncontrasts=pd.read_csv(DATA/'error_contrasts.csv');display(contrasts.loc[contrasts.test_year.eq(YEAR),['label','availability','old_large_error','flag_rate','valid_region_days']].round(4))\nref=review['archived_v4_reference'];display(pd.DataFrame([{'추가 참고':key,'같은 날짜 MAE':value} for key,value in ref['equal_region_mae'].items()]).round(4))\nprint('2025 명목90% 범위 실제 포함률:',round(summary['old_interval_coverage']*100,2),'→',round(summary['new_interval_coverage']*100,2),'%')")
    markdown('## Takeaways\n\n전날 시간대별 상태·가스·주변·기상 시차가 빠진 예측 정보를 보완합니다. 기온−이슬점, 늦은−초반처럼 중복되는 파생값은 선형 조건부 식에서 제외했습니다. '
        '개선·악화 지역과 고농도 오차, 범위 실제 포함률을 모두 남겼습니다. 종로구 급등일 실측101.25·기존49.96·보완44.27은 남은 실패 사례입니다. '
        '보관 v4보다 정확한 프로젝트 최상위 모형으로 부르지 않습니다. 외부 유입·황사·2차 생성·당일 기상·정책 이행·모형 오차를 원인 기여율로 분리하지 못합니다. '
        '예측에 당일 실현 기상을 넣어 성능을 높이지 않았습니다. 당시 이용 가능한 다음 날 기상 예보와 새 기간 자료의 검증이 필요합니다.\n\n'
        '재현: build_pm_revision.py → refine_pm_revision.py → analyze_pm_revision.py의 associations/package → 이 빌더. '
        '입력·코드·원장 해시는 evaluation.json에 있습니다. nbformat/nbclient 미설치 환경에서 기존 프로젝트 방식으로 소유 코드셀을 순차 실행하고 표·Plotly 출력을 저장했습니다.')
    notebook=dict(cells=cells,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),language_info=dict(name='python',version='.'.join(map(str,sys.version_info[:3]))),
        execution=dict(method='sequential owned-cell execution; nbformat/nbclient unavailable',code_cells=sum(c['cell_type']=='code' for c in cells))),nbformat=4,nbformat_minor=5)
    for cell in cells:
        assert cell['id'] and isinstance(cell['source'],list)
        if cell['cell_type']=='code':assert cell['execution_count'] and isinstance(cell['outputs'],list)
    destination=REPOSITORY/'notebooks/PM_MODEL_REVISION_2026-10-15.ipynb';destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(notebook,ensure_ascii=False,indent=1,cls=PlotlyJSONEncoder),encoding='utf-8')
    preview=REPOSITORY/'tmp/planning/model-revision/notebook.html'
    preview.write_text('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PM 모델 오차·보완 분석 노트북</title><style>body{font:15px/1.7 system-ui;color:#222;background:#fff;max-width:1100px;margin:30px auto;padding:0 20px}.table{overflow:auto;margin:14px 0}table{border-collapse:collapse;font-size:12px}td,th{padding:5px;border:1px solid #ddd}section{margin:20px 0}</style>'+''.join(previews)+'</html>',encoding='utf-8')
    print(f'Executed {notebook["metadata"]["execution"]["code_cells"]} code cells; saved {destination}')


if __name__=='__main__':main()
