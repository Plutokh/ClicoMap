"""Source-row spatial weights. W[source, receptor], zero diagonal."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import DATA, PROCESSED, boundaries, fingerprint, write_frame, write_json


def build_edges():
    geo = boundaries()
    metric = geo.to_crs(5179)
    centers = metric.geometry.centroid
    dx = centers.x.to_numpy()[None, :] - centers.x.to_numpy()[:, None]
    dy = centers.y.to_numpy()[None, :] - centers.y.to_numpy()[:, None]
    distances = np.hypot(dx, dy) / 1000
    # U/V are true east/north: geodesic bearings, not projected grid north.
    from pyproj import Geod
    ll = centers.to_crs(4326)
    lon1, lon2 = np.broadcast_arrays(ll.x.to_numpy()[:, None], ll.x.to_numpy()[None, :])
    lat1, lat2 = np.broadcast_arrays(ll.y.to_numpy()[:, None], ll.y.to_numpy()[None, :])
    bearing, _, _ = Geod(ellps='WGS84').inv(lon1.ravel(), lat1.ravel(), lon2.ravel(), lat2.ravel())
    adjacent = np.array([[a.intersects(b) for b in metric.geometry] for a in metric.geometry])
    np.fill_diagonal(adjacent, False)
    edges = pd.DataFrame({
        'source_sgg': np.repeat(geo.sgg_code.to_numpy(), len(geo)),
        'receptor_sgg': np.tile(geo.sgg_code.to_numpy(), len(geo)),
        'distance_km': distances.ravel(), 'bearing_deg': bearing,
        'adjacent': adjacent.ravel()})
    edges = edges[edges.source_sgg != edges.receptor_sgg].reset_index(drop=True)
    write_frame(PROCESSED / 'spatial_edges.parquet', edges)
    write_json(PROCESSED / 'spatial_metadata.json', {
        'boundary': fingerprint(DATA / 'static' / 'sgg.geojson'), 'sgg_count': len(geo),
        'orientation': 'W[source, receptor]; spillover = W.T @ source_delta',
        'geometry_crs': 'EPSG:5179', 'wind_bearing': 'WGS84 geodesic',
        'row_normalization': 'sum=1 if neighbors exist, otherwise 0; not a mass transport model'})
    return f'{len(geo)} regions; {len(edges)} directed edges'


def weight_matrix(edges, codes, weather=None, max_km=180.0, decay_km=70.0, calm_ms=0.5):
    if not np.isfinite([max_km, decay_km, calm_ms]).all() or max_km <= 0 or decay_km <= 0 or calm_ms < 0:
        raise ValueError('Distance parameters must be positive')
    codes = list(map(str, codes))
    if len(set(codes)) != len(codes):
        raise ValueError('Duplicate spatial codes')
    index = {c: i for i, c in enumerate(codes)}
    edges = edges[edges.source_sgg.isin(codes) & edges.receptor_sgg.isin(codes)].copy()
    if edges.duplicated(['source_sgg', 'receptor_sgg']).any() or edges.source_sgg.eq(edges.receptor_sgg).any():
        raise ValueError('Spatial edges must be unique, with no self edges')
    if not np.isfinite(edges[['distance_km', 'bearing_deg']].to_numpy()).all() or (edges.distance_km < 0).any():
        raise ValueError('Invalid edge distance or bearing')
    dist = edges.distance_km.to_numpy()
    base = np.exp(-dist / decay_km) * (1 + edges.adjacent.to_numpy().astype(float))
    base[dist > max_km] = 0
    if weather is not None and weather.sgg_code.duplicated().any():
        raise ValueError('Weather must contain at most one date per region')
    lookup = {} if weather is None else weather.set_index('sgg_code')[['u10_ms', 'v10_ms']].to_dict('index')
    matrix = np.zeros((len(codes), len(codes)))
    fallback = []
    for code in codes:
        mask = edges.source_sgg.eq(code).to_numpy()
        weights = base[mask].copy()
        wind = lookup.get(code, {})
        u, v = wind.get('u10_ms', np.nan), wind.get('v10_ms', np.nan)
        missing = not np.isfinite([u, v]).all() or np.hypot(u, v) < calm_ms
        if not missing:
            angle = np.deg2rad(edges.loc[mask, 'bearing_deg'].to_numpy())
            alignment = (u * np.sin(angle) + v * np.cos(angle)) / np.hypot(u, v)
            weights *= np.maximum(alignment, 0)**2
            if weights.sum() == 0:
                weights = base[mask].copy()
                missing = True
        total = weights.sum()
        if total > 0:
            weights /= total
        for receptor, weight in zip(edges.loc[mask, 'receptor_sgg'], weights):
            matrix[index[code], index[receptor]] = weight
        fallback.append({'sgg_code': code, 'weather_fallback': bool(missing), 'isolated': bool(total == 0)})
    return matrix, pd.DataFrame(fallback)


def export_boundaries():
    """EE Table upload supports zipped Shapefile, not a direct GeoJSON upload."""
    import zipfile
    geo = boundaries()
    directory = DATA / 'earth_engine'
    directory.mkdir(parents=True, exist_ok=True)
    # DBF field names <=10 characters. Export script only requires sgg_code.
    geo[['sgg_code', 'sgg_name', 'geometry']].to_file(directory / 'sgg.shp', encoding='UTF-8')
    archive = directory / 'clicomap_sgg.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for suffix in ['.shp', '.shx', '.dbf', '.prj', '.cpg']:
            path = directory / ('sgg' + suffix)
            bundle.write(path, path.name)
    return str(archive)
