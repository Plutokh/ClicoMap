"""Build the display-only district geometry from the frozen SGIS TopoJSON."""
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import geopandas as gpd
from pyproj import Transformer
from shapely import get_num_coordinates, make_valid, set_precision, union_all
from shapely.geometry import LineString, MultiPolygon, Polygon, mapping, shape


SOURCE_SHA = '27a4ca34593c1b263c447e9a3e27086f9799620a97235f9af3eceb54e7997791'
SOURCE_URL = 'https://github.com/YangSeungWon/quiz-korea/blob/main/public/data/korea-sigungu.json'
CATALOG = 'https://www.data.go.kr/data/15129688/fileData.do'
DISPLAY_TOLERANCE_M = 22


def _polygons(geometry):
    if isinstance(geometry, Polygon):
        return [geometry]
    return [polygon for part in getattr(geometry,'geoms',()) for polygon in _polygons(part)]


def _read_sgis(payload, tolerance):
    source = json.loads(payload)
    sx, sy = source['transform']['scale']
    dx, dy = source['transform']['translate']
    project = Transformer.from_crs(4326,5179,always_xy=True).transform

    @lru_cache(maxsize=None)
    def arc(index):
        if index < 0:
            return arc(~index)[::-1]
        x = y = 0
        values = []
        for a,b in source['arcs'][index]:
            x += a
            y += b
            values.append(project(x*sx+dx,y*sy+dy))
        if not tolerance:
            return values
        simplified = list(LineString(values).simplify(tolerance).coords)
        return values if values[0] == values[-1] and len(simplified) < 4 else simplified

    def ring(indexes):
        coords = []
        for index in indexes:
            points = arc(index)
            coords.extend(points[1:] if coords else points)
        return coords

    rows = []
    for item in source['objects']['korea-sigungu']['geometries']:
        members = item['arcs'] if item['type'] == 'MultiPolygon' else [item['arcs']]
        geometry = shape({'type':'MultiPolygon','coordinates':[[ring(ids) for ids in part] for part in members]})
        if not geometry.is_valid:
            geometry = MultiPolygon(_polygons(make_valid(geometry)))
        rows.append(dict(sgis_code=item['properties']['SIG_CD'],geometry=geometry))
    return gpd.GeoDataFrame(rows,crs=5179)


def _assign(raw, reference):
    matched = {}
    for row in raw.itertuples():
        neighbors = reference.iloc[reference.sindex.query(row.geometry,predicate='intersects')]
        overlap = neighbors.intersection(row.geometry).area.div(row.geometry.area).nlargest(2)
        if overlap.empty or overlap.iloc[0] < .75 or len(overlap) > 1 and overlap.iloc[1] > .2:
            raise ValueError(f'Ambiguous boundary for SGIS district {row.sgis_code}')
        matched[row.sgis_code] = reference.loc[overlap.index[0],'sgg_code']
    if set(matched.values()) != set(reference.sgg_code):
        raise ValueError('The visualization must cover all registered analysis districts')
    return matched


def _rounded(value):
    if isinstance(value,(list,tuple)):
        return [_rounded(item) for item in value]
    return round(value,6)


def build(raw_path, reference_path, destination):
    content = raw_path.read_bytes()
    if sha256(content).hexdigest() != SOURCE_SHA:
        raise ValueError('Unexpected SGIS source revision')
    reference = gpd.read_file(reference_path).to_crs(5179)
    raw = _read_sgis(content,0)
    codes = _assign(raw,reference)
    simple = _read_sgis(content,DISPLAY_TOLERANCE_M)
    simple['sgg_code'] = simple.sgis_code.map(codes)
    rows = []
    for code, group in simple.groupby('sgg_code'):
        geometry = union_all(group.geometry.array)
        if not geometry.is_valid or geometry.is_empty or geometry.geom_type not in ('Polygon','MultiPolygon'):
            raise ValueError(f'Invalid display geometry for {code}')
        rows.append(dict(sgg_code=code,geometry=geometry))
    result = gpd.GeoDataFrame(rows,crs=5179).to_crs(4326)
    features = []
    for row in result.itertuples():
        geometry = mapping(set_precision(row.geometry,0.000001))
        geometry['coordinates'] = _rounded(geometry['coordinates'])
        rounded = shape(geometry)
        if rounded.is_empty or not rounded.is_valid:
            raise ValueError(f'Coordinate rounding changed topology for {row.sgg_code}')
        features.append(dict(type='Feature',properties={'sgg_code':row.sgg_code},geometry=geometry))
    data = dict(type='FeatureCollection',features=features,
                source=dict(provider='국가데이터처 SGIS',reference_date='2025-06-30',catalog=CATALOG,
                            prepared_source=SOURCE_URL,sha256=SOURCE_SHA,license='공공누리 제1유형',
                            simplification_metres=DISPLAY_TOLERANCE_M,
                            source_features=len(raw),source_to_analysis_codes=codes))
    compact = json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_bytes(gzip.compress(compact,mtime=0))
    print(f'{len(result)} districts; {int(get_num_coordinates(result.geometry.array).sum())} vertices; {destination.stat().st_size} bytes')


if __name__ == '__main__':
    build(*(Path(item) for item in sys.argv[1:]))
