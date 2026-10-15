"""Reproduce the inactive short-term unit-investment UI with real inputs."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.output.parent/'cost-control-temp';tmp.mkdir(exist_ok=True)
    os.environ.update(TEMP=str(tmp.resolve()),TMP=str(tmp.resolve()),
        CLICOMAP_DATA_ROOT=str(ROOT/'clicomap/data'),CLICOMAP_OUTPUT_ROOT=str(tmp.resolve()))
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import current_air,official_forecast
    from clicomap.planning.economics import compare_costs
    current_air.get_api_key=lambda:''
    official_forecast.get_api_key=lambda:''
    app=AppTest.from_file(str(ROOT/'clicomap/app.py'),default_timeout=150)
    app.session_state['planning_active_mode']='short_term';app.run()
    app.number_input(key='short_term_rp_action_amount').set_value(50.).run()
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    def snapshot():
        document=app.session_state['planning_documents']['short_term']
        return dict(input_unit_cost=document['draft']['decision_support']['economics']['representative']['investment_per_tpy'],
            results=compare_costs(document['draft'],document['calculation']))
    before=snapshot()
    app.number_input(key='pw_rep_cost_investment_per_tpy').set_value(1000.).run()
    app.button(key='pw_calculate').click().run()
    after=snapshot()
    assert not app.exception and not app.error
    assert before['input_unit_cost']==10. and after['input_unit_cost']==1000.
    assert before['results']==after['results']
    record=dict(region='11110',mode='short_term',before=before,after=after,
        result='Visible unit initial investment control changes saved input but not short-term costs; capacity is always zero in representative.resolve_costs.',
        scope='Real production-input AppTest; live credential lookup disabled; no product files changed.')
    args.output.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Confirmed: 10 to 1000 leaves short-term calculated costs unchanged.')


if __name__=='__main__':main()
