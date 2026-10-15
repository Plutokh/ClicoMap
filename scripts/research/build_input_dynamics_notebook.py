"""Execute a portable audit companion using the repository's existing runtime.

Jupyter authoring packages are not installed here. Build the documented v4 JSON
shape explicitly, execute each owned Python cell top-to-bottom, and retain rich
table/Plotly outputs. Opening in Jupyter supports the same display calls.
"""
import contextlib
import io
import json
from pathlib import Path
import uuid
import plotly.graph_objects as go
from plotly.utils import PlotlyJSONEncoder

ROOT=Path(__file__).resolve().parents[2]
DEST=ROOT/'notebooks/input_dynamics_2026-10-14.ipynb'
DATA=ROOT/'data/input_dynamics/2026-10-14'


def main():
    result=json.loads((DATA/'evaluation.json').read_text(encoding='utf-8'))
    cells=[]; namespace={}; previews=[]
    def markdown(text):
        cells.append(dict(cell_type='markdown',id=uuid.uuid4().hex[:8],metadata={},source=text.splitlines(keepends=True)))
    def code(source):
        outputs=[]
        def display(value):
            if isinstance(value,go.Figure):
                payload=json.loads(json.dumps(value.to_plotly_json(),cls=PlotlyJSONEncoder))
                outputs.append(dict(output_type='display_data',metadata={},data={'application/vnd.plotly.v1+json':payload,'text/plain':['Plotly figure']}))
                previews.append(value.to_html(full_html=False,include_plotlyjs=True if not previews else False))
            elif hasattr(value,'to_html'):
                outputs.append(dict(output_type='display_data',metadata={},data={'text/html':[value.to_html(index=False)],'text/plain':[value.to_string(index=False)]}))
            else:
                outputs.append(dict(output_type='display_data',metadata={},data={'text/plain':[str(value)]}))
        namespace['display']=display
        capture=io.StringIO()
        with contextlib.redirect_stdout(capture):
            exec(compile(source,str(DEST),'exec'),namespace)
        if capture.getvalue():outputs.append(dict(output_type='stream',name='stdout',text=capture.getvalue().splitlines(keepends=True)))
        cells.append(dict(cell_type='code',id=uuid.uuid4().hex[:8],metadata={},source=source.splitlines(keepends=True),
                          execution_count=sum(c['cell_type']=='code' for c in cells)+1,outputs=outputs))
    summary=result['summaries'][-1]
    markdown('# Regional input dynamics and lag review\n\n## tl;dr\n\n'
        f"2025 chronological benchmark: selected MAE {summary['equal_region_mae']['selected_pretest']:.3f} versus own-history {summary['equal_region_mae']['own_history']:.3f} µg/m³, equal weight across {summary['regions']} regions. "
        f"Selected beat own history in {summary['selected_beats_own_count']} regions. Association is not intervention response; this is not an operational forecast.\n\n"
        '## Context & Methods\n\nThe application also replays 15 real daily event frames with synchronized weather and neighboring observations. This companion inspects the separate long-history input audit.\n\n'
        '### Key Assumptions\n\nLag k compares X(t−k) and Y(t), preserving missing calendar days. Calendar controls fit through 2023. Conditional coefficients use 1, 2, 3–4 and 5–7 day means with calendar-aware HAC. '
        'For test year Y, train through Y−3, select on Y−2, calibrate on Y−1, evaluate on Y. Finalized observations/reanalysis release times are unverified. These years were explored in previous audits.\n\n'
        'Run in the repository with requirements-policy.txt. To recompute all regions: `python scripts/research/audit_input_dynamics.py --output tmp/planning/input-dynamics-review`.\n\n## Data')
    code("from pathlib import Path\nimport json, hashlib\nimport pandas as pd\nimport plotly.graph_objects as go\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())\nDATA=ROOT/'data/input_dynamics/2026-10-14'\nREGION='11110'\nreview=json.loads((DATA/'evaluation.json').read_text(encoding='utf-8'))\nassert review['sources_and_code_unchanged']\nfor relative, expected in review['source_code_sha256'].items():\n    assert hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()==expected,relative\nfor name,meta in review['outputs'].items():\n    assert hashlib.sha256((DATA/name).read_bytes()).hexdigest()==meta['sha256'],name\nquality=pd.read_csv(DATA/'quality_by_region.csv',dtype={'region':str})\ndisplay(quality.head(5))\nprint(review['quality'])")
    markdown('## Results\n\n### Simultaneous relationships and seasonal adjustment\n\nSelected region 11110, daily 2018–2025. The adjusted matrix removes a fitted calendar pattern; it does not guarantee no confounding or stationarity.')
    code("associations=pd.read_parquet(DATA/'associations.parquet',filters=[('region','==',REGION)])\nmatrix=associations.query(\"method=='calendar_adjusted' and lag_days==0\").pivot(index='predictor',columns='target',values='correlation')\nfig=go.Figure(go.Heatmap(z=matrix.values,x=matrix.columns,y=matrix.index,zmin=-1,zmax=1,colorscale='RdBu',reversescale=True))\nfig.update_layout(title='Calendar-adjusted input correlation · region 11110',height=580,margin=dict(l=190,b=160),template='plotly_white')\ndisplay(fig)")
    markdown('### Delayed associations with PM2.5\n\nThe largest correlation at a lag is a diagnostic, not proof that the predictor causes PM2.5 that many days later. Difference-based curves remain in the downloadable audit.')
    code("fig=go.Figure()\nfor field in ['wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c']:\n    rows=associations.query(\"method=='calendar_adjusted' and target=='pm25'\").loc[lambda t:t.predictor.eq(field)].sort_values('lag_days')\n    fig.add_trace(go.Scatter(x=rows.lag_days,y=rows.correlation,name=field,mode='lines+markers',connectgaps=False))\nfig.update_layout(title='X(t−k) versus PM2.5(t) · region 11110',xaxis_title='Lag k (calendar days)',yaxis_title='Correlation',yaxis_range=[-1,1],xaxis_dtick=1,height=430,template='plotly_white',legend=dict(orientation='h',y=-.25))\ndisplay(fig)")
    markdown('### Conditional coefficients and uncertainty\n\nOther weather, past PM and calendar terms are held fixed. 3_4 is the mean of both previous days. These are pointwise approximate 95% HAC intervals, not simultaneous inference, causal effects or source fractions. A physically impossible independent weather change should not be treated as an intervention.')
    code("coeff=pd.read_parquet(DATA/'conditional_pm.parquet',filters=[('region','==',REGION)])\ndisplay(coeff.loc[coeff.hac_days.eq(14),['predictor','lag_block','coefficient','low_95','high_95','n','full_rank','standardized_design_condition']].round(5))")
    markdown('### Chronological performance across regions\n\nEach dot is one region, equal weight. A point below the diagonal has lower selected-model MAE. Both models use the same complete seven-day sample; their samples can differ from previous project benchmarks.')
    code("metrics=pd.read_parquet(DATA/'hindcast_metrics.parquet')\npm=metrics.query(\"test_year==2025 and target=='pm25' and group=='all'\")\ncomparison=pm.pivot(index='region',columns='model',values='mae')\nfig=go.Figure(go.Scatter(x=comparison.own_history,y=comparison.selected_pretest,mode='markers',name='Region',text=comparison.index,marker=dict(size=6,opacity=.65),hovertemplate='Region %{text}<br>Own %{x:.3f}<br>Selected %{y:.3f}<extra></extra>'))\nlimit=float(max(comparison.own_history.max(),comparison.selected_pretest.max())*1.05)\nfig.add_trace(go.Scatter(x=[0,limit],y=[0,limit],mode='lines',name='Equal MAE',line=dict(dash='dash',color='gray')))\nfig.update_layout(title=f'2025 next-day hindcast MAE · {len(comparison)} regions',xaxis_title='Own-history MAE (µg/m³)',yaxis_title='Pretest-selected MAE (µg/m³)',xaxis_range=[0,limit],yaxis_range=[0,limit],height=460,template='plotly_white')\ndisplay(fig)\ndisplay(pd.DataFrame([dict(year=s['test_year'],regions=s['regions'],own_mae=s['equal_region_mae']['own_history'],selected_mae=s['equal_region_mae']['selected_pretest'],selected_beats_own=s['selected_beats_own_count'],median_interval_coverage=s['median_selected_coverage']) for s in review['summaries']]).round(4))")
    markdown('### Comparison with the prior research model\n\nThis same-day comparison is not a controlled lag-only ablation: the earlier protocol selected on 2024 H1; the new protocol selected on 2023. The nationwide result does not justify replacing the earlier model.')
    code("prior=json.loads((DATA/'previous_model_matched.json').read_text(encoding='utf-8'))\nassert hashlib.sha256((DATA/'previous_model_matched.csv').read_bytes()).hexdigest()==prior['table_sha256']\nprint('Paired region-days:',prior['paired_region_days'])\nprint('Equal-region MAE:',prior['region_equal_weight_mae'])\nprint('Regions with lower new MAE:',prior['new_better_regions'])")
    markdown('## Takeaways\n\nUse the regional matrix and lag curves to choose candidate inputs, then judge them on later-year errors and interval coverage. More lags do not automatically improve performance. The new candidate did not beat the prior research model nationwide on the same dates. '
        'Keep policy dose, independent transport/chemistry and operational issue-time data as separate collection requirements. The app retains the original policy-response model and labels unsupported scalar assumptions.\n\n'
        'Detailed Korean interpretation and parameter inventory: `docs/INPUT_DYNAMICS_AND_REPLAY_2026-10-14.md`. Sources and all material limitations are in `data/input_dynamics/2026-10-14/evaluation.json`.')
    for cell in cells:
        assert cell['cell_type'] in ('markdown','code') and cell['id'] and isinstance(cell['source'],list)
        if cell['cell_type']=='code':assert cell['execution_count'] and isinstance(cell['outputs'],list)
    notebook=dict(cells=cells,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version='3.12'),execution=dict(method='sequential owned-cell execution',code_cells=sum(c['cell_type']=='code' for c in cells))),nbformat=4,nbformat_minor=5)
    DEST.write_text(json.dumps(notebook,ensure_ascii=False,indent=1,cls=PlotlyJSONEncoder),encoding='utf-8')
    preview=ROOT/'tmp/planning/history-playback/input-dynamics-notebook.html'; preview.parent.mkdir(parents=True,exist_ok=True)
    preview.write_text('<!doctype html><meta charset="utf-8"><title>Input dynamics notebook figures</title><main style="max-width:1050px;margin:auto">'+''.join(previews)+'</main>',encoding='utf-8')
    print(f'Executed {sum(c["cell_type"]=="code" for c in cells)} code cells; saved {DEST} and {preview}')


if __name__=='__main__':main()
