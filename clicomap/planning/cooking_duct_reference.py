"""Reference mass at the duct boundary of a charcoal-grilling study."""

SOURCE = {'title':'박성규 외(2015) · 고기구이 대기오염물질 배출 특성 · 표 3',
          'url':'https://www.jccr.re.kr/_PR/view/?aidx=5787&bidx=460'}
# Measured at the exhaust duct of a chamber with six hoods, white charcoal and a wire grill.
# Each factor is g of the selected particle size per kg of raw meat cooked.
SPECIES = {'PM25':'PM2.5', 'PM10':'PM10'}
MEATS = {
    'beef': ('소 생구이', 2.52, 2.85),
    'beef_gut': ('소 내장구이', 42.61, 44.06),
    'pork': ('돼지 생구이', 7.82, 8.19),
    'marinated_pork': ('돼지 양념구이', 4.15, 4.72),
    'duck': ('오리 생구이', 1.26, 1.51),
    'chicken': ('닭 생구이', 10.82, 11.26),
}


def calculate(fields, sites):
    """Apply reference factors to annual raw meat mass at a comparable duct boundary."""
    if fields.get('cooking_method') != 'charcoal' or fields.get('meat_kind') not in MEATS:
        return None
    meat, *factors = MEATS[fields['meat_kind']]
    mass, per_site = (fields.get(key) for key in ('annual_meat_kg','site_annual_meat_kg'))
    if mass is None:
        if per_site is None or sites is None:
            return None
        mass = per_site * sites
    rows = []
    for pollutant, factor in zip(SPECIES, factors, strict=True):
        inlet = mass*factor/1000
        old, new = (fields.get(key) if fields.get('pollutant') == pollutant else None
                    for key in ('old_pct','new_pct'))
        rows.append(dict(id=pollutant, factor=factor, inlet=inlet,
                         before=None if old is None else inlet*(1-old/100),
                         after=None if new is None else inlet*(1-new/100),
                         change=None if None in (old,new) else inlet*(new-old)/100))
    return dict(meat=meat, mass=mass, per_site=per_site, sites=sites, rows=rows)
