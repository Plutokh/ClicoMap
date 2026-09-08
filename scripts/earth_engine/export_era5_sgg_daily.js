/** ClicoMap ERA5: KST region/day CSV. Run in Earth Engine Code Editor.
 * Upload clicomap/data/earth_engine/clicomap_sgg.zip as a Shapefile Table first.
 * Daily means use 01:00..24:00 KST samples; precipitation sums the corresponding
 * 24 one-hour intervals ending at those times, matching AirKorea daily labels.
 * Small polygons without valid overlap use their centroid's native grid cell.
 */
var SGG_ASSET = 'projects/REPLACE_WITH_YOUR_PROJECT/assets/clicomap_sgg';
var DRIVE_FOLDER = 'ClicoMap_ERA5_SGG_Daily';
var YEARS = [2024]; // Full: [2018,2019,2020,2021,2022,2023,2024,2025]
var MONTHS = [1]; // Full: [1,2,3,4,5,6,7,8,9,10,11,12]
var TIMEZONE = 'Asia/Seoul';
if (SGG_ASSET.indexOf('REPLACE_WITH_YOUR_PROJECT') !== -1) {
  throw new Error('SGG_ASSET에 업로드한 Table Asset ID를 넣으세요.');
}
var sgg = ee.FeatureCollection(SGG_ASSET).map(function(f) {
  return f.set('sgg_code', ee.String(f.get('sgg_code')));
});
var era5 = ee.ImageCollection('ECMWF/ERA5/HOURLY');
var projection = era5.first().select('temperature_2m').projection();
var meanBands = ['temperature_2m', 'dewpoint_temperature_2m', 'surface_pressure',
  'u_component_of_wind_10m', 'v_component_of_wind_10m', 'boundary_layer_height'];
var outputBands = ['temperature_2m_c', 'dewpoint_temperature_2m_c',
  'surface_pressure_hpa', 'u10_ms', 'v10_ms', 'pblh_m',
  'wind_speed_mean_ms', 'precipitation_mm', 'valid_hours'];

function dailyTable(day) {
  day = ee.Date(day);
  var hourly = era5.filterDate(day.advance(1, 'hour'), day.advance(25, 'hour'));
  var means = hourly.select(meanBands).mean();
  var speed = hourly.map(function(img) {
    return img.select('u_component_of_wind_10m').pow(2)
      .add(img.select('v_component_of_wind_10m').pow(2)).sqrt().rename('wind_speed_mean_ms');
  }).mean();
  var valid = hourly.select(meanBands.concat(['total_precipitation'])).count()
    .reduce(ee.Reducer.min()).rename('valid_hours');
  var image = ee.Image.cat([
    means.select('temperature_2m').subtract(273.15).rename('temperature_2m_c'),
    means.select('dewpoint_temperature_2m').subtract(273.15).rename('dewpoint_temperature_2m_c'),
    means.select('surface_pressure').divide(100).rename('surface_pressure_hpa'),
    means.select('u_component_of_wind_10m').rename('u10_ms'),
    means.select('v_component_of_wind_10m').rename('v10_ms'),
    means.select('boundary_layer_height').rename('pblh_m'), speed,
    hourly.select('total_precipitation').sum().multiply(1000).rename('precipitation_mm'), valid
  ]).setDefaultProjection(projection);
  var zonal = image.reduceRegions({collection: sgg, reducer: ee.Reducer.mean(),
    crs: projection.crs(), crsTransform: projection.transform(), tileScale: 4});
  var points = sgg.map(function(f) { return ee.Feature(f.geometry().centroid(10), {sgg_code: f.get('sgg_code')}); });
  var samples = image.sampleRegions({collection: points, properties: ['sgg_code'],
    projection: projection, tileScale: 4, geometries: false});
  return zonal.map(function(f) {
    var missing = ee.Algorithms.IsEqual(f.get('temperature_2m_c'), null);
    var matches = samples.filter(ee.Filter.eq('sgg_code', f.get('sgg_code')));
    var fallback = ee.Feature(ee.Algorithms.If(matches.size().gt(0), matches.first(), ee.Feature(null)));
    var values = ee.Dictionary(ee.Algorithms.If(missing, fallback.toDictionary(outputBands), f.toDictionary(outputBands)));
    return ee.Feature(null, values).set({sgg_code: f.get('sgg_code'),
      sgg_name: f.get('sgg_name'), date: day.format('YYYY-MM-dd', TIMEZONE),
      timezone: TIMEZONE, hour_count: hourly.size(), source: 'ECMWF/ERA5/HOURLY',
      aggregation: ee.Algorithms.If(missing, 'centroid_grid_fallback', 'native_grid_polygon_mean'),
      boundary_asset: SGG_ASSET, schema_version: '2-kst-hour-ending'});
  });
}

YEARS.forEach(function(year) {
  MONTHS.forEach(function(month) {
    var start = ee.Date.fromYMD(year, month, 1, TIMEZONE);
    var end = start.advance(1, 'month');
    var tables = ee.List.sequence(0, end.difference(start, 'day').subtract(1)).map(function(offset) {
      return dailyTable(start.advance(ee.Number(offset), 'day'));
    });
    var table = ee.FeatureCollection(tables).flatten();
    var name = 'era5_sgg_daily_kst_' + year + '_' + ('0' + month).slice(-2);
    Export.table.toDrive({collection: table, description: name, folder: DRIVE_FOLDER,
      fileNamePrefix: name, fileFormat: 'CSV',
      selectors: ['sgg_code', 'sgg_name', 'date'].concat(outputBands).concat([
        'timezone', 'hour_count', 'source', 'aggregation', 'boundary_asset', 'schema_version'])});
  });
});
Map.centerObject(sgg, 7);
Map.addLayer(sgg.style({color: '2C7FB8', fillColor: '00000000'}), {}, '시군구');
print('시군구 수 (저장소 경계는 250개)', sgg.size());
print('원본 격자', projection);
print('Tasks에서 월별 작업을 실행하세요.', YEARS, MONTHS);
