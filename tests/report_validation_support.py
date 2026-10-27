"""Small synthetic record for pre-change formatting compatibility, not field validation."""
import pandas as pd
from clicomap.planning.question_history import assess


def synthetic_record():
    dates=pd.to_datetime(['2024-01-01','2024-01-02','2025-01-01','2025-01-02'])
    data=dict(observed=pd.DataFrame(dict(sgg_code=['11680']*4,date=dates,pm25=[8.,0.,10.,11.],
        quality_flag=['observed']*4,is_real=[True]*4,is_interpolated=[False]*4,
        timezone=['Asia/Seoul']*4,source_sha256=['a'*64]*4)),
        weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측'})
    return assess(data,dict(question='<관측> 비용과 건강편익 검토',region='11680',region_name='합성 서울 강남구',
        start='2025-01-01',days=2,requested_targets=['health','observations','public_cost']))


def public_results(report,doc):
    return {name:getattr(report,name)(doc) for name in ('summary','review_answer','chart_svg','model_daily_rows',
        'model_chart_svg','fragment','html_report','csv_report')}
