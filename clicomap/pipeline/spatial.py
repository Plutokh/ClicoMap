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
    return PreparedSpatial(edges, codes, max_km, decay_km, calm_ms).weights(weather)


class PreparedSpatial:
    """Validated static edge arrays, reusable across days without retaining matrices."""

    def __init__(self, edges, codes, max_km=180.0, decay_km=70.0, calm_ms=0.5):
        self.codes = list(map(str, codes))
        self.calm_ms = calm_ms
        self.source, self.receptor, self.base, angle = _prepare_edges(
            edges, self.codes, max_km, decay_km, calm_ms)
        self.sin = np.sin(angle)
        self.cos = np.cos(angle)

    def weights(self, weather=None):
        if weather is not None and weather.sgg_code.duplicated().any():
            raise ValueError('Weather must contain at most one date per region')
        n = len(self.codes)
        source, receptor, base = self.source, self.receptor, self.base
        wind = pd.DataFrame(index=self.codes, columns=['u10_ms', 'v10_ms'], dtype=float)
        if weather is not None:
            wind = weather.set_index('sgg_code')[['u10_ms', 'v10_ms']].reindex(self.codes)
        u, v = wind.u10_ms.to_numpy(float), wind.v10_ms.to_numpy(float)
        speed = np.hypot(u, v)
        fallback = ~np.isfinite(u) | ~np.isfinite(v) | (speed < self.calm_ms) | (speed == 0)
        # Nonfinite winds use the distance fallback below.
        with np.errstate(invalid='ignore'):
            alignment = (u[source] * self.sin + v[source] * self.cos) / np.where(speed[source] > 0, speed[source], 1)
        directed = base * np.maximum(alignment, 0)**2
        weights = np.where(fallback[source], base, directed)
        totals = np.bincount(source, weights=weights, minlength=n)
        fallback |= totals == 0
        weights = np.where(fallback[source], base, weights)
        totals = np.bincount(source, weights=weights, minlength=n)
        weights = np.divide(weights, totals[source], out=np.zeros_like(weights), where=totals[source] > 0)
        matrix = np.zeros((n, n))
        matrix[source, receptor] = weights
        quality = pd.DataFrame({'sgg_code': self.codes, 'weather_fallback': fallback, 'isolated': totals == 0})
        return matrix, quality


def _prepare_edges(edges, codes, max_km, decay_km, calm_ms):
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
    source = edges.source_sgg.map(index).to_numpy(dtype=int)
    receptor = edges.receptor_sgg.map(index).to_numpy(dtype=int)
    angle = np.deg2rad(edges.bearing_deg.to_numpy())
    return source, receptor, base, angle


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
