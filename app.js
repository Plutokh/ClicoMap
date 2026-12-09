const $ = (id) => document.getElementById(id);
const tabs = [...document.querySelectorAll('[role=tab]')];
const money = new Intl.NumberFormat('ko-KR');
const unit = ' µg/m³';
let drawMap = () => {};
let drawForecast = () => {};

function changeTab(tab) {
  for (const item of tabs) {
    const active = item === tab;
    item.setAttribute('aria-selected', active);
    item.tabIndex = active ? 0 : -1;
    $(item.getAttribute('aria-controls')).hidden = !active;
  }
  if (tab.id === 'policy-tab') drawMap();
  if (tab.id === 'forecast-tab') drawForecast();
}
for (const tab of tabs) {
  tab.onclick = () => changeTab(tab);
  tab.onkeydown = (event) => {
    const nav = { ArrowLeft: -1, ArrowRight: 1 };
    if (!(event.key in nav)) return;
    event.preventDefault();
    const next = tabs[(tabs.indexOf(tab) + nav[event.key] + tabs.length) % tabs.length];
    changeTab(next);
    next.focus();
  };
}

function canvasArea(canvas) {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  return { w, h, ctx };
}

function interpolate(x, rates, delta) {
  const i = Math.max(1, rates.findIndex(rate => rate >= x));
  return delta[i - 1] + (delta[i] - delta[i - 1]) * (x - rates[i - 1]) / (rates[i] - rates[i - 1]);
}

function mercator([lon, lat]) {
  return [lon * Math.PI / 180, -Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))];
}

function setUpPolicy(data) {
  const { geometry, sourcePoint, rates, policies } = data;
  const select = $('region');
  const rate = $('rate');
  const canvas = $('map');
  const regions = geometry.features.map(feature => ({
    id: feature.properties.id,
    polygons: (feature.geometry.type === 'Polygon' ? [feature.geometry.coordinates] : feature.geometry.coordinates)
      .map(polygon => polygon.map(ring => ring.map(mercator))),
  }));
  const west = mercator([124.15, 38.7]);
  const east = mercator([132.25, 32.75]);
  const limit = Math.max(...Object.values(policies).flatMap(row => row.delta.map(Math.abs)));
  let hit = [];
  for (const [id, row] of Object.entries(policies)) select.add(new Option(row.name, id));
  select.value = '44';
  drawMap = () => {
    if (!canvas.clientWidth) return;
    const { w, h, ctx } = canvasArea(canvas);
    const zoom = Math.min((w - 25) / (east[0] - west[0]), (h - 22) / (east[1] - west[1]));
    const project = ([x, y]) => [w / 2 + zoom * (x - (east[0] + west[0]) / 2), h / 2 + zoom * (y - (east[1] + west[1]) / 2)];
    const selected = policies[select.value];
    const rateVal = Number(rate.value);
    const difference = row => interpolate(rateVal / 100, rates, row.delta);
    const change = difference(selected);
    $('rate-number').value = `${rateVal}%`;
    $('level-before').textContent = selected.base.toFixed(3) + unit;
    $('level-after').textContent = (selected.base + change).toFixed(3) + unit;
    $('level-delta').textContent = (change > 0 ? '+' : change < 0 ? '−' : '') + Math.abs(change).toFixed(3) + unit;
    hit = [];
    for (const { id, polygons } of [...regions].sort((a, b) => Number(a.id === select.value) - Number(b.id === select.value))) {
      const p = new Path2D();
      for (const polygon of polygons) for (const ring of polygon) {
        ring.forEach((point, i) => i ? p.lineTo(...project(point)) : p.moveTo(...project(point)));
        p.closePath();
      }
      const delta = difference(policies[id]);
      const neutral = [220, 231, 242];
      const target = delta <= 0 ? [36, 99, 165] : [189, 91, 50];
      ctx.fillStyle = `rgb(${neutral.map((v, i) => Math.round(v + (target[i] - v) * Math.abs(delta) / limit)).join(',')})`;
      ctx.fill(p, 'evenodd');
      ctx.strokeStyle = id === select.value ? '#153651' : '#f7fafc';
      ctx.lineWidth = id === select.value ? 2.6 : .75;
      ctx.stroke(p);
      hit.unshift({ id, path: p });
    }
    ctx.beginPath();
    ctx.arc(...project(mercator(sourcePoint)), 4.5, 0, 2 * Math.PI);
    ctx.fillStyle = '#172d39';
    ctx.fill();
  };
  canvas.onclick = ({ clientX, clientY }) => {
    const rect = canvas.getBoundingClientRect();
    const ctx = canvas.getContext('2d');
    const ratio = window.devicePixelRatio || 1;
    const match = hit.find(({ path }) => ctx.isPointInPath(path, (clientX - rect.left) * ratio, (clientY - rect.top) * ratio, 'evenodd'));
    if (match) { select.value = match.id; drawMap(); }
  };
  for (const control of [rate, select]) control.addEventListener('input', drawMap);
  new ResizeObserver(drawMap).observe(canvas);
  drawMap();
}

function setUpForecast({ days }) {
  const canvas = $('forecast-chart');
  const select = $('forecast-date');
  days.forEach(({ date }, i) => select.add(new Option(date, i)));
  select.value = String(days.length - 1);
  drawForecast = () => {
    if (!canvas.clientWidth) return;
    const { w, h, ctx } = canvasArea(canvas);
    const index = Number(select.value);
    const day = days[index];
    const point = (i, value) => [34 + i * (w - 51) / (days.length - 1), h - 28 - value * (h - 44) / 80];
    $('forecast-center').textContent = day.center.toFixed(1) + unit;
    $('forecast-range').textContent = `${day.hybrid_lower.toFixed(1)}~${day.hybrid_upper.toFixed(1)}${unit}`;
    $('forecast-observed').textContent = day.observed.toFixed(1) + unit;
    const contained = day.observed >= day.hybrid_lower && day.observed <= day.hybrid_upper;
    $('coverage').textContent = `${day.date}의 관측은 해당 일자의 예측구간 ${contained ? '안' : '밖'}에 있었습니다.`;
    ctx.font = '12px system-ui';
    for (const value of [0, 20, 40, 60, 80]) {
      const [, y] = point(0, value);
      ctx.strokeStyle = '#cad9e5';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(34, y); ctx.lineTo(w - 16, y); ctx.stroke();
      ctx.fillStyle = '#4d6275'; ctx.fillText(value, 4, y + 4);
    }
    ctx.beginPath();
    days.forEach((row, i) => i ? ctx.lineTo(...point(i, row.hybrid_upper)) : ctx.moveTo(...point(i, row.hybrid_upper)));
    for (let i = days.length - 1; i >= 0; i--) ctx.lineTo(...point(i, days[i].hybrid_lower));
    ctx.closePath(); ctx.fillStyle = '#d3e7f5'; ctx.fill();
    for (const [series, color] of [['center', '#165084'], ['observed', '#505a68']]) {
      ctx.beginPath();
      days.forEach((row, i) => i ? ctx.lineTo(...point(i, row[series])) : ctx.moveTo(...point(i, row[series])));
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke();
      ctx.beginPath(); ctx.arc(...point(index, day[series]), 4.4, 0, 2 * Math.PI); ctx.fillStyle = color; ctx.fill();
    }
    for (const i of [0, 6, 13]) {
      ctx.fillStyle = '#4d6275';
      ctx.fillText(`${i + 1}일`, point(i, 0)[0] - 10, h - 8);
    }
  };
  select.addEventListener('input', drawForecast);
  new ResizeObserver(drawForecast).observe(canvas);
}

const file = $('report-file');
const page = $('report-page');
const budget = $('budget');
const subsidy = $('subsidy');
const sample = $('sample');
const extract = $('extract');
let useSample = false;

function resetReport() {
  budget.value = subsidy.value = '';
  $('budget-answer').hidden = $('report-source').hidden = true;
}

function pickConditions(text) {
  const budgetLine = text.match(/가정용\s*저녹스\s*보일러\s*지원\s*사업\s*([\d,]+)/u);
  const boiler = /저녹스\s*보일러\s*지원\s*사업/u.test(text);
  const subsidyLine = text.match(/대당\s*(?:공공)?지원금\s*[:：]?\s*([\d,]+)\s*원/u)
    || (boiler ? text.match(/([\d,]+)\s*원\s*[×*x]\s*\d+\s*대/u) : null);
  const integer = match => Number(match[1].replaceAll(',', ''));
  return {
    budget: /단위\s*[:：]\s*천\s*원/u.test(text) && budgetLine ? { value: integer(budgetLine) * 1000, quote: budgetLine[0] } : null,
    subsidy: subsidyLine ? { value: integer(subsidyLine), quote: subsidyLine[0] } : null,
  };
}

async function readPage() {
  const input = file.files[0];
  if (!useSample && !input) {
    $('pdf-status').textContent = '먼저 PDF 파일을 선택하거나 합천군 예산서를 불러와 주세요.';
    return;
  }
  const n = page.valueAsNumber;
  if (!Number.isInteger(n) || n < 1) {
    $('pdf-status').textContent = '읽을 쪽에 1 이상의 정수를 입력해 주세요.';
    return;
  }
  resetReport();
  sample.disabled = extract.disabled = file.disabled = page.disabled = true;
  $('pdf-status').textContent = 'PDF를 브라우저에서 읽는 중입니다.';
  let documentTask;
  try {
    if (input?.size > 15_000_000 && !useSample) throw new Error('15MB 이하의 PDF를 선택해 주세요.');
    const pdfjs = await import('./pdfjs/pdf.min.js');
    pdfjs.GlobalWorkerOptions.workerSrc = new URL('./pdfjs/pdf.worker.min.js', location.href).href;
    const bytes = useSample ? await fetch('./hapcheon-budget-2024.pdf').then(response => {
      if (!response.ok) throw new Error('예시 PDF를 불러오지 못했습니다.');
      return response.arrayBuffer();
    }) : await input.arrayBuffer();
    const base = new URL('./pdfjs/', location.href);
    documentTask = pdfjs.getDocument({ data: bytes, isEvalSupported: false, disableFontFace: true,
      cMapUrl: new URL('cmaps/', base).href, cMapPacked: true, standardFontDataUrl: new URL('standard_fonts/', base).href,
      wasmUrl: new URL('wasm/', base).href, iccUrl: new URL('iccs/', base).href });
    const pdf = await documentTask.promise;
    if (n > pdf.numPages) throw new Error(`이 PDF는 ${pdf.numPages}쪽입니다. 읽을 쪽을 확인해 주세요.`);
    const content = await (await pdf.getPage(n)).getTextContent();
    const text = content.items.map(item => item.str ?? '').join('\n').normalize('NFKC');
    const found = pickConditions(text);
    const rows = [['예산', found.budget, budget], ['대당 지원금', found.subsidy, subsidy]];
    $('report-quotes').replaceChildren();
    for (const [label, field, control] of rows) {
      if (!field) continue;
      control.value = String(field.value);
      const quote = document.createElement('p');
      quote.textContent = `${n}쪽 · ${label} ${money.format(field.value)}원 · ${field.quote.replace(/\s+/g, ' ')}`;
      $('report-quotes').append(quote);
    }
    $('report-source').hidden = !text.trim();
    $('report-source').open = Boolean(found.budget || found.subsidy);
    $('report-text').hidden = Boolean(found.budget && found.subsidy);
    $('report-text').textContent = text;
    $('pdf-status').textContent = found.budget && found.subsidy
      ? `${useSample ? '합천군 예산서' : input.name} ${n}쪽에서 찾은 예산과 대당 지원금을 확인해 주세요.`
      : `${n}쪽에서 두 값을 모두 찾지 못했습니다. PDF 원문을 확인하고 필요한 값을 직접 입력하세요.`;
  } catch (error) {
    $('pdf-status').textContent = /PDF|쪽/u.test(error.message) ? error.message : 'PDF를 읽지 못했습니다. 보호되지 않은 텍스트 PDF를 선택해 주세요.';
  } finally {
    try { await documentTask?.destroy(); } finally {
      sample.disabled = extract.disabled = file.disabled = page.disabled = false;
    }
  }
}

file.onchange = () => { useSample = false; resetReport(); $('pdf-status').textContent = '읽을 쪽을 확인한 뒤 해당 쪽 읽기를 누르세요.'; };
page.onchange = resetReport;
sample.onclick = () => { useSample = true; file.value = ''; page.value = '8'; readPage(); };
extract.onclick = readPage;
$('budget-form').onsubmit = (event) => {
  event.preventDefault();
  const total = budget.valueAsNumber;
  const amount = subsidy.valueAsNumber;
  const capacity = Math.floor(total / amount);
  $('capacity').textContent = `${money.format(capacity)}가구분`;
  $('expense').textContent = `${money.format(capacity * amount)}원`;
  $('balance').textContent = `${money.format(total - capacity * amount)}원`;
  $('budget-formula').textContent = `${money.format(total)}원 ÷ 대당 ${money.format(amount)}원에서 소수점 이하를 버린 값입니다.`;
  $('budget-answer').hidden = false;
};
$('budget-form').oninput = () => { $('budget-answer').hidden = true; };

fetch('./cases.json').then(response => {
  if (!response.ok) throw new Error('사례 자료 없음');
  return response.json();
}).then(data => {
  setUpPolicy(data);
  setUpForecast(data.forecast);
}).catch(() => { $('load-error').hidden = false; });
