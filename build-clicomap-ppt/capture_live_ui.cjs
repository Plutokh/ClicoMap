const { mkdir } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require('playwright');

const outputDir = join(__dirname, 'output');
const appUrl = process.env.CLICOMAP_DEMO_URL || 'http://127.0.0.1:8509/';

(async () => {
  const browser = await chromium.launch({headless: true, channel: 'chrome'});
  const page = await browser.newPage({viewport: {width: 1680, height: 1600}, deviceScaleFactor: 1});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await mkdir(outputDir, {recursive: true});
  await page.goto(appUrl, {waitUntil: 'domcontentloaded'});
  await page.getByRole('button', {name: '서울특별시 종로구 · 전기차 20% 예제로 시작', exact: true}).click({timeout: 60000});
  await page.getByText('74.9 t/년 감소', {exact: true}).waitFor({timeout: 60000});
  await page.getByText('주변으로 퍼지는 영향', {exact: true}).click();
  await page.getByText('다른 지역의 배출 변화가 이 지역에 얼마나 연결되는지 보는 지표입니다. 실제 이동 질량이나 농도가 아닙니다.', {exact: true}).waitFor();
  await page.locator('.maplibregl-canvas').first().waitFor({timeout: 30000});
  await page.getByRole('combobox', {name: '지역별 결과 찾아보기', exact: true}).waitFor({timeout: 30000});
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(1500);
  await page.screenshot({path: join(outputDir, 'clicomap-live-desktop-full.png'), fullPage: true});
  const mapBox = await page.locator('.maplibregl-canvas').first().boundingBox();
  const inputHeading = await page.getByRole('heading', {name: '1. 어디에 적용할까요?', exact: true}).boundingBox();
  await page.screenshot({path: join(outputDir, 'clicomap-live-desktop-slide4.png'), clip: {x: 120, y: inputHeading.y - 28, width: 1440, height: mapBox.y + mapBox.height - inputHeading.y + 42}});
  console.log(JSON.stringify({title: await page.title(), errors, headings: await page.getByRole('heading').allTextContents(), maps: await page.locator('.maplibregl-canvas').evaluateAll(nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }))}));
  await browser.close();
})().catch(error => { console.error(error); process.exit(1); });
