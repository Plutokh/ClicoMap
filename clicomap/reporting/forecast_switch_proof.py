"""Check a saved ranking switch using exact lines and open adjacent intervals."""
from fractions import Fraction
from itertools import combinations, product

from clicomap.planning.forecast_response_weight import MAX_WEIGHT


def vectors(profile):
    return sorted({(row['missed'], row['ordinary']) for row in profile['rows']})


def boundaries(profiles):
    lines = {line for profile in profiles for line in vectors(profile)}
    points = {Fraction(b-a, m-n) for (m,a),(n,b) in combinations(lines,2) if m != n}
    return sorted({Fraction(0), Fraction(MAX_WEIGHT), *(p for p in points if 0 < p < MAX_WEIGHT)})


def scores(profiles, weight):
    return {profile['key']: max(m*weight+n for m,n in vectors(profile)) for profile in profiles}


def leaders(values):
    floor = min(values.values())
    return [key for key,value in values.items() if value == floor]


def check(profiles, weight, *, expected_below, expected_above, expected_tied=None):
    """Include all affine intersections, not just the reported winning switches."""
    weight = Fraction(weight)
    points = boundaries(profiles)
    if not 0 < weight < MAX_WEIGHT or weight not in points:
        raise ValueError('순위 전환점과 실제 미대응·평상시 대응 계수가 일치하지 않습니다.')
    position = points.index(weight)
    step = max(Fraction(1),weight)/10
    probes = (weight-min(step,(weight-points[position-1])/2),
              weight+min(step,(points[position+1]-weight)/2))
    below, above = [leaders(scores(profiles, probe)) for probe in probes]
    tied = leaders(scores(profiles, weight))
    if (set(below) != set(expected_below) or set(above) != set(expected_above)
            or set(below) == set(above) or expected_tied is not None and set(tied) != set(expected_tied)):
        raise ValueError('전환점 양쪽의 실제 최저 순위와 분석 결과가 다릅니다.')
    by_key = {profile['key']: profile for profile in profiles}
    left = [key for key in below if key not in above] or below
    right = [key for key in above if key not in below] or above
    values = scores(profiles, weight)
    for a,b in product(left,right):
        if a == b:
            continue
        active = [[row for row in by_key[key]['rows'] if row['missed']*weight+row['ordinary'] == values[key]] for key in (a,b)]
        for first,second in product(*active):
            denominator = first['missed']-second['missed']
            if denominator and Fraction(second['ordinary']-first['ordinary'],denominator) == weight:
                return dict(weight=weight, pair=(by_key[a],by_key[b]), witnesses=(first,second),
                    score=values[a], below=below, above=above, tied=tied, probes=probes,
                    probe_scores=[scores(profiles, probe) for probe in probes], boundaries=points)
    raise ValueError('동률을 만드는 활성식과 순위 전환 배수를 대조할 수 없습니다.')


def series(profiles, weights):
    return [[float(max(m*weight+n for m,n in vectors(profile))) for weight in weights] for profile in profiles]
