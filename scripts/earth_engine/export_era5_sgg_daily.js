/**
 * ClicoMap — ERA5 시간자료를 대한민국 시군구별 일 단위 CSV로 내보내기
 *
 * 실행 위치: https://code.earthengine.google.com/
 *
 * 사전 준비
 * 1. Earth Engine Assets > NEW > Table upload에서 아래 GeoJSON을 올린다.
 *    clicomap/data/static/sgg.geojson
 * 2. 업로드된 Asset ID를 SGG_ASSET에 붙여 넣는다.
 *    예: projects/ee-your-account/assets/clicomap_sgg
 * 3. Run을 누른 뒤 Tasks 탭에서 연도별 Export 작업을 각각 Run한다.
 *
 * 출력: 연도별 CSV 8개 (2018~2025), 행 = 시군구 × 일
 * 단위: temperature/dewpoint = °C, pressure = hPa, precipitation = mm,
 *       u/v/wind = m s^-1, pblh = m
 *
 * 출처: ECMWF/ERA5/HOURLY (Google Earth Engine 제공)
 */

// ── 사용자가 수정할 설정 ──────────────────────────────────────────────────
var SGG_ASSET = 'projects/REPLACE_WITH_YOUR_PROJECT/assets/clicomap_sgg';
var DRIVE_FOLDER = 'ClicoMap_ERA5_SGG_Daily';
var YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];

// ERA5의 약 0.25° 격자(약 27.8 km)에 맞춘 분석 해상도.
var ERA5_SCALE_METERS = 27830;

// ── 입력 검증과 경계 불러오기 ─────────────────────────────────────────────
if (SGG_ASSET.indexOf('REPLACE_WITH_YOUR_PROJECT') !== -1) {
  throw new Error('SGG_ASSET을 업로드한 Earth Engine Asset ID로 바꾸세요.');
}

// 프로젝트 GeoJSON이 가진 식별자만 남긴다. 모든 코드는 문자열로 유지한다.
var sgg = ee.FeatureCollection(SGG_ASSET)
  .select(['sgg_code', 'sgg_short_name', 'sgg_name', 'sido_code', 'sido_name']);

var era5 = ee.ImageCollection('ECMWF/ERA5/HOURLY');

// 시간 평균을 낼 변수와 일 누적을 낼 변수를 분리한다.
// total_precipitation은 시간별 누적량(m)이므로 일 합계 후 mm로 변환한다.
var MEAN_BANDS = [
  'temperature_2m',
  'dewpoint_temperature_2m',
  'surface_pressure',
  'u_component_of_wind_10m',
  'v_component_of_wind_10m',
  'boundary_layer_height'
];
var PRECIPITATION_BAND = 'total_precipitation';


/**
 * 한 날짜의 시간별 ERA5를 일 단위 이미지로 집계한다.
 * 풍속은 평균 u/v 벡터의 크기이며, u/v 자체도 함께 보존한다.
 */
function makeDailyImage(dayStart) {
  dayStart = ee.Date(dayStart);
  var nextDay = dayStart.advance(1, 'day');
  var hourly = era5.filterDate(dayStart, nextDay);
  var means = hourly.select(MEAN_BANDS).mean();

  var t2mC = means.select('temperature_2m')
    .subtract(273.15)
    .rename('temperature_2m_c');
  var d2mC = means.select('dewpoint_temperature_2m')
    .subtract(273.15)
    .rename('dewpoint_temperature_2m_c');
  var pressureHpa = means.select('surface_pressure')
    .divide(100)
    .rename('surface_pressure_hpa');
  var u10 = means.select('u_component_of_wind_10m').rename('u10_ms');
  var v10 = means.select('v_component_of_wind_10m').rename('v10_ms');
  var windSpeed = u10.pow(2).add(v10.pow(2)).sqrt()
    .rename('wind_speed_vector_mean_ms');
  var pblh = means.select('boundary_layer_height').rename('pblh_m');
  var precipitationMm = hourly.select(PRECIPITATION_BAND).sum()
    .multiply(1000)
    .rename('precipitation_mm');

  return ee.Image.cat([
    t2mC, d2mC, pressureHpa, u10, v10, windSpeed, pblh, precipitationMm
  ]).set({
    'date': dayStart.format('YYYY-MM-dd'),
    'year': dayStart.get('year'),
    'month': dayStart.get('month'),
    'day': dayStart.get('day')
  });
}


/**
 * 한 해의 모든 날짜에 대해 시군구 평균을 계산한다.
 * 반환 행 수는 대략 시군구 수(226) × 365/366일이다.
 */
function makeYearlySggTable(year) {
  var start = ee.Date.fromYMD(year, 1, 1);
  var end = start.advance(1, 'year');
  var numberOfDays = end.difference(start, 'day');
  var offsets = ee.List.sequence(0, numberOfDays.subtract(1));

  var dailyFeatureLists = offsets.map(function(offset) {
    var date = start.advance(ee.Number(offset), 'day');
    var dailyImage = makeDailyImage(date);

    var dailyFeatures = dailyImage.reduceRegions({
      collection: sgg,
      reducer: ee.Reducer.mean(),
      scale: ERA5_SCALE_METERS,
      crs: 'EPSG:4326',
      tileScale: 4
    }).map(function(feature) {
      return feature.set({
        'date': dailyImage.get('date'),
        'year': dailyImage.get('year'),
        'month': dailyImage.get('month'),
        'day': dailyImage.get('day'),
        'source': 'ECMWF/ERA5/HOURLY',
        'aggregation': 'sgg_geometry_mean'
      });
    });

    // List.flatten()을 이용하기 위해 해당 일의 Feature 목록으로 반환한다.
    return dailyFeatures.toList(sgg.size());
  });

  return ee.FeatureCollection(dailyFeatureLists.flatten());
}


// 연도당 하나의 Drive export 작업을 생성한다. Tasks 탭에서 8개 작업을 실행한다.
YEARS.forEach(function(year) {
  var table = makeYearlySggTable(year);
  var prefix = 'era5_sgg_daily_' + year;

  Export.table.toDrive({
    collection: table,
    description: prefix,
    folder: DRIVE_FOLDER,
    fileNamePrefix: prefix,
    fileFormat: 'CSV',
    selectors: [
      'sgg_code', 'sgg_short_name', 'sgg_name', 'sido_code', 'sido_name',
      'date', 'year', 'month', 'day',
      'temperature_2m_c', 'dewpoint_temperature_2m_c',
      'surface_pressure_hpa', 'u10_ms', 'v10_ms',
      'wind_speed_vector_mean_ms', 'pblh_m', 'precipitation_mm',
      'source', 'aggregation'
    ]
  });
});

Map.centerObject(sgg, 7);
Map.addLayer(sgg.style({color: '2C7FB8', fillColor: '00000000'}), {}, 'ClicoMap 시군구');
print('시군구 수', sgg.size());
print('생성할 Drive export 연도', YEARS);
