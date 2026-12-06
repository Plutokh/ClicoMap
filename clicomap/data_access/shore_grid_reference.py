"""Selected annual generation scenarios for shore-power emission comparisons."""

from clicomap.planning.grid_loss_reference import LOSS_2025

from .power_actuals import load_power_actuals


SOX_BASIS = {
    'title': '한국중부발전 · 공공데이터포털 이산화황(SOx) 항목 설명',
    'url': 'https://www.data.go.kr/data/15082977/fileData.do?recommendDataYn=Y',
}


def references(*, include_sox=False):
    """Keep generation data and national network loss from separate sources."""
    evidence = load_power_actuals()
    available = {}
    for plant in evidence['plants']['records']:
        value = plant['NOx']['intensity_tonnes_gwh']['value']
        if plant['boundary_review_required'] or plant['year'] != 2025 or value is None:
            continue
        sox = plant['SOx']['intensity_tonnes_gwh']
        if include_sox and (sox['value'] is None or plant['source_id'] != 'komipo_2025_mass.hwpx'):
            continue
        source = evidence['sources'][plant['source_id']]
        available[plant['name']] = {
            'plant': plant['name'],
            'year': plant['year'],
            'generation_g_kwh': value,  # t/GWh = kg/MWh = g/kWh
            'locator': plant['locator'],
            'source_id': source['id'],
            'title': source['title'],
            'url': source['source_page'],
        }
        if include_sox:
            available[plant['name']].update(generation_sox_g_kwh=sox['value'],
                                            sox_source_cell=sox['source_cell'])
    return available
