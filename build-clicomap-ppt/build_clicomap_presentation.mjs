import fs from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Presentation, PresentationFile } from "@oai/artifact-tool";

const OUT_DIR = fileURLToPath(new URL("./output", import.meta.url));
const OUT_PPTX = fileURLToPath(new URL("../ClicoMap_IAM_Comparison_Presentation.pptx", import.meta.url));
const W = 1280;
const H = 720;
const FONT = "Malgun Gothic";
const C = {
  bg: "#F8FAFC",
  white: "#FFFFFF",
  ink: "#0F172A",
  slate: "#475569",
  muted: "#64748B",
  rule: "#CBD5E1",
  panel: "#EEF2F6",
  teal: "#0F766E",
  blue: "#2563EB",
  paleBlue: "#DBEAFE",
  paleTeal: "#CCFBF1",
  warning: "#B45309",
  paleWarning: "#FEF3C7",
};

async function writeBlob(path, blob) {
  await fs.writeFile(path, new Uint8Array(await blob.arrayBuffer()));
}

function addShape(slide, geometry, position, fill, line = { style: "solid", fill: "none", width: 0 }, extra = {}) {
  return slide.shapes.add({ geometry, position, fill, line, ...extra });
}

function addText(slide, value, position, style = {}) {
  const box = slide.shapes.add({
    geometry: "textbox",
    position,
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  box.text = value;
  box.text.style = {
    fontSize: 20,
    typeface: FONT,
    color: C.ink,
    alignment: "left",
    verticalAlignment: "top",
    ...style,
  };
  return box;
}

function addRule(slide, left, top, width, color = C.rule, height = 2) {
  return addShape(slide, "rect", { left, top, width, height }, color);
}

function addPageChrome(slide, page, section) {
  addText(slide, section.toUpperCase(), { left: 56, top: 28, width: 420, height: 24 }, {
    fontSize: 13,
    bold: true,
    color: C.teal,
  });
  addRule(slide, 56, 54, 1168, C.rule, 1);
  addText(slide, String(page).padStart(2, "0"), { left: 1184, top: 670, width: 40, height: 20 }, {
    fontSize: 12,
    color: C.muted,
    alignment: "right",
  });
}

function addTitle(slide, title, subtitle = "") {
  addText(slide, title, { left: 56, top: 82, width: 1140, height: 70 }, {
    fontSize: 37,
    bold: true,
    color: C.ink,
  });
  if (subtitle) {
    addText(slide, subtitle, { left: 58, top: 182, width: 1090, height: 32 }, {
      fontSize: 18,
      color: C.slate,
    });
  }
}

function addPill(slide, value, left, top, width, fill = C.paleBlue, color = C.blue) {
  addShape(slide, "roundRect", { left, top, width, height: 32 }, fill, { style: "solid", fill: "none", width: 0 }, { borderRadius: "rounded-xl" });
  addText(slide, value, { left: left + 12, top: top + 7, width: width - 24, height: 20 }, {
    fontSize: 13,
    bold: true,
    color,
    alignment: "center",
  });
}

function addPanel(slide, left, top, width, height, fill = C.white, border = C.rule) {
  return addShape(slide, "roundRect", { left, top, width, height }, fill, { style: "solid", fill: border, width: 1 }, { borderRadius: "rounded-xl" });
}

function addBullet(slide, value, left, top, width, color = C.ink) {
  addShape(slide, "ellipse", { left, top: top + 9, width: 8, height: 8 }, C.teal);
  addText(slide, value, { left: left + 20, top, width: width - 20, height: 42 }, {
    fontSize: 19,
    color,
  });
}

function addStep(slide, n, title, detail, left, top, width, fill) {
  addPanel(slide, left, top, width, 178, fill, "none");
  addText(slide, String(n).padStart(2, "0"), { left: left + 22, top: top + 20, width: 45, height: 26 }, {
    fontSize: 15,
    bold: true,
    color: C.teal,
  });
  addText(slide, title, { left: left + 22, top: top + 56, width: width - 44, height: 50 }, {
    fontSize: 24,
    bold: true,
  });
  addText(slide, detail, { left: left + 22, top: top + 117, width: width - 44, height: 44 }, {
    fontSize: 16,
    color: C.slate,
  });
}

function addArrow(slide, left, top, width, color = C.blue) {
  addShape(slide, "rightArrow", { left, top, width, height: 28 }, color);
}

function addTableCell(slide, value, left, top, width, height, opts = {}) {
  const { header = false, fill = C.white, color = C.ink, bold = false } = opts;
  addShape(slide, "rect", { left, top, width, height }, header ? C.ink : fill, { style: "solid", fill: C.rule, width: 1 });
  addText(slide, value, { left: left + 14, top: top + 10, width: width - 28, height: height - 16 }, {
    fontSize: header ? 16 : 15,
    bold: header || bold,
    color: header ? C.white : color,
  });
}

function addGate(slide, number, title, detail, left, top, fill) {
  addPanel(slide, left, top, 330, 220, fill, "none");
  addText(slide, number, { left: left + 24, top: top + 22, width: 48, height: 32 }, {
    fontSize: 18,
    bold: true,
    color: C.teal,
  });
  addText(slide, title, { left: left + 24, top: top + 68, width: 276, height: 34 }, {
    fontSize: 25,
    bold: true,
  });
  addText(slide, detail, { left: left + 24, top: top + 122, width: 276, height: 70 }, {
    fontSize: 16,
    color: C.slate,
  });
}

function addSlide1(p) {
  const s = p.slides.add();
  s.background.fill = C.bg;
  addText(s, "CLICOMAP", { left: 64, top: 52, width: 240, height: 30 }, { fontSize: 16, bold: true, color: C.teal });
  addRule(s, 64, 88, 1152, C.rule, 1);
  addText(s, "한 지역의 정책은\n대기질을 어디까지\n바꿀 수 있을까?", { left: 64, top: 150, width: 570, height: 210 }, {
    fontSize: 46,
    bold: true,
    color: C.ink,
  });
  addText(s, "시·군·구 정책의 PM2.5 변화와\n주변 파급효과를 보여 주는 시나리오 도구", { left: 68, top: 405, width: 500, height: 58 }, {
    fontSize: 20,
    color: C.slate,
  });
  addPill(s, "지역 정책 의사결정 보조", 68, 500, 210, C.paleTeal, C.teal);
  addPill(s, "Prototype · Mock data", 292, 500, 190, C.paleWarning, C.warning);

  // Abstract policy-impact field; intentionally simple, editable diagram.
  addShape(s, "ellipse", { left: 790, top: 155, width: 330, height: 330 }, C.paleBlue, { style: "solid", fill: C.blue, width: 2 });
  addShape(s, "ellipse", { left: 864, top: 228, width: 182, height: 182 }, C.blue, { style: "solid", fill: C.blue, width: 1 });
  addText(s, "대상\n시군구", { left: 892, top: 279, width: 126, height: 62 }, { fontSize: 24, bold: true, color: C.white, alignment: "center" });
  const nodes = [
    [752, 200, "인접 지역"], [1080, 196, "인접 지역"], [745, 432, "인접 지역"], [1090, 424, "인접 지역"],
  ];
  nodes.forEach(([left, top, label]) => {
    addShape(s, "ellipse", { left, top, width: 100, height: 100 }, C.white, { style: "solid", fill: C.teal, width: 2 });
    addText(s, label, { left: left + 8, top: top + 38, width: 84, height: 24 }, { fontSize: 13, bold: true, color: C.teal, alignment: "center" });
  });
  addText(s, "정책의 직접효과와 주변 파급효과를 함께 탐색", { left: 717, top: 545, width: 490, height: 26 }, { fontSize: 16, color: C.muted, alignment: "center" });
  return s;
}

function addSlide2(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 2, "Problem");
  addTitle(s, "지역 정책은 ‘지역·기간·강도’를 결정해야 한다", "정책 담당자가 실제로 답해야 하는 질문은 전국 평균이 아니라 지역 단위의 실행 질문이다.");
  const cards = [
    ["어디에 적용할 것인가", "정책 대상 시군구를 선택한다", C.paleBlue],
    ["언제·얼마나 시행할 것인가", "기간과 실제 집행강도를 정한다", C.paleTeal],
    ["무엇을 우선할 것인가", "전기차 전환과 사업장 감축을 비교한다", "#EDE9FE"],
  ];
  cards.forEach(([title, detail, fill], i) => {
    const left = 70 + i * 390;
    addPanel(s, left, 265, 340, 240, fill, "none");
    addText(s, `0${i + 1}`, { left: left + 28, top: 294, width: 48, height: 28 }, { fontSize: 16, bold: true, color: C.teal });
    addText(s, title, { left: left + 28, top: 350, width: 285, height: 64 }, { fontSize: 27, bold: true });
    addText(s, detail, { left: left + 28, top: 435, width: 280, height: 40 }, { fontSize: 17, color: C.slate });
  });
  addText(s, "핵심 질문  |  “이 정책을 이 지역에 이 강도로 적용하면 어디에 어떤 변화가 생길까?”", { left: 70, top: 566, width: 1120, height: 34 }, { fontSize: 22, bold: true, color: C.ink, alignment: "center" });
  return s;
}

function addSlide3(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 3, "Problem");
  addTitle(s, "관측값만으로는 정책 효과를 설명할 수 없다", "정책 전후의 PM2.5 변화에는 정책 외의 요인도 함께 섞여 있다.");
  const causes = [
    ["기상", "풍향·강수·혼합고", C.paleBlue],
    ["국외 유입", "지역 외 대기질 영향", "#EDE9FE"],
    ["주변 지역", "행정경계를 넘는 이동", C.paleTeal],
    ["정책 집행", "실제 실적 데이터 필요", C.paleWarning],
  ];
  causes.forEach(([title, detail, fill], i) => {
    const left = 70 + i * 280;
    addPanel(s, left, 250, 235, 132, fill, "none");
    addText(s, title, { left: left + 18, top: 275, width: 195, height: 30 }, { fontSize: 22, bold: true });
    addText(s, detail, { left: left + 18, top: 322, width: 190, height: 34 }, { fontSize: 15, color: C.slate });
    addArrow(s, left + 92, 402, 52, C.rule);
  });
  addPanel(s, 415, 475, 450, 115, C.ink, C.ink);
  addText(s, "관측된 PM2.5 변화", { left: 451, top: 504, width: 378, height: 34 }, { fontSize: 29, bold: true, color: C.white, alignment: "center" });
  addText(s, "단순 전후 비교만으로는 정책 효과를 분리하기 어렵다", { left: 238, top: 630, width: 804, height: 30 }, { fontSize: 21, bold: true, color: C.warning, alignment: "center" });
  return s;
}

function addSlide4(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 4, "Positioning");
  addTitle(s, "IAM은 중요하지만, 지역의 실행 질문은 다르다", "ClicoMap은 장기·광역 정책평가를 대체하지 않고 지역 정책 설계의 공백을 보완한다.");
  const left = 60, top = 230;
  const widths = [225, 465, 465];
  const rows = [
    ["비교 기준", "IAM 계열·대규모 정책평가", "ClicoMap"],
    ["주요 질문", "국가·광역의 장기 감축 경로", "특정 시군구 정책의 변화"],
    ["공간·시간", "광역 단위 · 중장기 시나리오", "시군구 단위 · 대상·기간·강도"],
    ["정책 입력", "사전 정의된 감축 시나리오", "실제 출고·실제 감축량"],
    ["결과", "장기 농도 전망과 전략", "직접효과 + 주변 파급효과"],
    ["활용", "국가 전략 수립", "지역 정책 검토"],
  ];
  rows.forEach((row, r) => {
    let x = left;
    row.forEach((cell, c) => {
      addTableCell(s, cell, x, top + r * 58, widths[c], 58, { header: r === 0, fill: c === 2 ? "#ECFEFF" : C.white, bold: c === 0 && r > 0 });
      x += widths[c];
    });
  });
  addPill(s, "대체가 아니라 보완", 500, 595, 280, C.paleTeal, C.teal);
  return s;
}

function addSlide5(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 5, "Approach");
  addTitle(s, "ClicoMap은 실제 집행실적을 지역 시나리오로 연결한다", "모든 정책을 한 번에 다루기보다, 실적을 확보할 수 있는 두 정책부터 검증한다.");
  const policies = [
    ["무공해차 전환", "시군구별 실제 출고 대수\n→ 도로이동 배출 변화", C.paleBlue, C.blue],
    ["사업장 배출저감", "실제 감축량·방지시설\n→ 점오염원 배출 변화", C.paleTeal, C.teal],
  ];
  policies.forEach(([title, body, fill, accent], i) => {
    const left = 110 + i * 540;
    addPanel(s, left, 265, 430, 235, fill, "none");
    addShape(s, "ellipse", { left: left + 34, top: 300, width: 70, height: 70 }, accent, { style: "solid", fill: accent, width: 1 });
    addText(s, i === 0 ? "EV" : "NOₓ", { left: left + 37, top: 321, width: 64, height: 28 }, { fontSize: 18, bold: true, color: C.white, alignment: "center" });
    addText(s, title, { left: left + 130, top: 304, width: 255, height: 37 }, { fontSize: 27, bold: true });
    addText(s, body, { left: left + 130, top: 361, width: 240, height: 58 }, { fontSize: 17, color: C.slate });
  });
  addText(s, "예산·공고가 아닌 실제 출고·실제 감축량을 우선 사용", { left: 220, top: 550, width: 840, height: 34 }, { fontSize: 22, bold: true, color: C.teal, alignment: "center" });
  addText(s, "결과는 확정적 예측이 아니라 검증 전제의 시나리오 추정치", { left: 240, top: 596, width: 800, height: 28 }, { fontSize: 17, color: C.muted, alignment: "center" });
  return s;
}

function addSlide6(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 6, "Product Design");
  addTitle(s, "정책 조건을 입력하면 지역별 변화가 보인다", "입력값·계산 방식·결과 화면을 분리해 사용자가 시나리오의 근거를 따라갈 수 있게 한다.");
  const steps = [
    ["입력", "정책 종류\n대상 시군구\n기간·집행강도", C.paleBlue],
    ["변환", "배출·활동 변화량\nΔE 계산", C.paleTeal],
    ["확산", "거리·인접성·풍향\n공간 가중치 W", "#EDE9FE"],
    ["결과", "지도·시계열\n직접/파급효과", C.paleWarning],
  ];
  steps.forEach(([title, detail, fill], i) => {
    const left = 58 + i * 300;
    addStep(s, i + 1, title, detail, left, 285, 248, fill);
    if (i < 3) addArrow(s, left + 252, 360, 38, C.blue);
  });
  addPill(s, "낮음 · 기준 · 높음", 385, 535, 205, C.paleBlue, C.blue);
  addPill(s, "데이터 품질 경고", 612, 535, 205, C.paleWarning, C.warning);
  return s;
}

function addSlide7(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 7, "System Design");
  addTitle(s, "분산된 데이터를 시군구 단위 패널로 연결한다", "데이터 출처와 품질을 추적할 수 있어야 결과도 설명할 수 있다.");
  const sources = ["AirKorea\nPM2.5 관측", "ERA5\n기상", "CAPSS\n지역 배출", "정책 실적\n출고·감축량"];
  sources.forEach((v, i) => {
    const left = 56 + i * 196;
    addPanel(s, left, 250, 166, 90, C.white, C.rule);
    addText(s, v, { left: left + 12, top: 272, width: 142, height: 44 }, { fontSize: 16, bold: true, alignment: "center" });
    addArrow(s, left + 56, 356, 52, C.rule);
  });
  const layers = [
    ["Layer 1", "Raw 원천 보존", "시간·일 단위 자료를 그대로 적재", C.paleBlue],
    ["Layer 2", "Long Tidy 패널", "시군구×기간×변수 + 품질 메타", C.paleTeal],
    ["Layer 3", "Wide Model View", "학습·시나리오·대시보드 입력", "#EDE9FE"],
  ];
  layers.forEach(([label, title, detail, fill], i) => {
    const left = 80 + i * 388;
    addPanel(s, left, 448, 340, 150, fill, "none");
    addText(s, label, { left: left + 22, top: 468, width: 72, height: 22 }, { fontSize: 13, bold: true, color: C.teal });
    addText(s, title, { left: left + 22, top: 500, width: 280, height: 30 }, { fontSize: 23, bold: true });
    addText(s, detail, { left: left + 22, top: 545, width: 280, height: 30 }, { fontSize: 15, color: C.slate });
    if (i < 2) addArrow(s, left + 343, 510, 34, C.blue);
  });
  return s;
}

function addSlide8(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 8, "Model Design");
  addTitle(s, "대상 지역의 직접효과와 주변 파급효과를 분리한다", "기준선에서 정책 외 요인을 통제한 뒤, 정책으로 인한 배출 변화만 시나리오에 반영한다.");
  addPanel(s, 72, 245, 420, 300, C.white, C.rule);
  addText(s, "기준선 PM2.5", { left: 102, top: 274, width: 275, height: 34 }, { fontSize: 28, bold: true });
  addBullet(s, "지역 특성·날짜 고정효과", 102, 335, 310);
  addBullet(s, "기상·지역 배출·국외 유입", 102, 386, 310);
  addBullet(s, "정책과 섞이지 않는 기준선", 102, 437, 310);
  addArrow(s, 510, 372, 116, C.blue);
  addShape(s, "ellipse", { left: 722, top: 280, width: 175, height: 175 }, C.blue, { style: "solid", fill: C.blue, width: 1 });
  addText(s, "대상 지역\n직접효과", { left: 746, top: 332, width: 128, height: 55 }, { fontSize: 24, bold: true, color: C.white, alignment: "center" });
  const points = [[645, 230], [924, 232], [620, 454], [955, 454]];
  points.forEach(([left, top]) => {
    addShape(s, "ellipse", { left, top, width: 98, height: 98 }, C.paleTeal, { style: "solid", fill: C.teal, width: 2 });
    addText(s, "주변\n지역", { left: left + 16, top: top + 28, width: 66, height: 34 }, { fontSize: 15, bold: true, color: C.teal, alignment: "center" });
  });
  addText(s, "거리 · 인접성 · 풍향 기반 가중치 W", { left: 646, top: 564, width: 350, height: 28 }, { fontSize: 16, color: C.slate, alignment: "center" });
  addText(s, "ΔPM = 직접효과 + 주변 파급효과", { left: 645, top: 620, width: 365, height: 30 }, { fontSize: 21, bold: true, color: C.teal, alignment: "center" });
  return s;
}

function addSlide9(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 9, "Current Status");
  addTitle(s, "현재는 의사결정 흐름을 검증한 프로토타입 단계다", "구조와 UX는 구현했지만, 실제 모델 결과를 제시하기 전 데이터·정책 이력·검증을 채워야 한다.");
  addPanel(s, 74, 250, 510, 290, C.paleTeal, "none");
  addText(s, "현재 완료", { left: 108, top: 283, width: 180, height: 34 }, { fontSize: 28, bold: true, color: C.teal });
  addBullet(s, "Historical · BAU · Scenario UX", 108, 343, 390, C.ink);
  addBullet(s, "지도·시계열·정책 입력 화면", 108, 394, 390, C.ink);
  addBullet(s, "DB 스키마와 데이터 카탈로그", 108, 445, 390, C.ink);
  addPanel(s, 656, 250, 510, 290, C.paleWarning, "none");
  addText(s, "다음 단계", { left: 690, top: 283, width: 180, height: 34 }, { fontSize: 28, bold: true, color: C.warning });
  addBullet(s, "일별 시군구 관측 패널 적재", 690, 343, 390, C.ink);
  addBullet(s, "정책 집행 이력·실적 수집", 690, 394, 390, C.ink);
  addBullet(s, "실제 모델 학습과 검증", 690, 445, 390, C.ink);
  addText(s, "현재 화면의 모델 결과는 Mock 데이터입니다.", { left: 240, top: 596, width: 800, height: 34 }, { fontSize: 22, bold: true, color: C.warning, alignment: "center" });
  return s;
}

function addSlide10(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 10, "Execution Plan");
  addTitle(s, "구현은 데이터부터 검증까지 순서대로 진행한다", "좋은 기획을 실제 결과로 옮기기 위한 의존관계 중심의 실행 계획이다.");
  const stages = [
    ["01", "패널 구축", "AirKorea·ERA5·CAPSS\n시군구×시간 정규화"],
    ["02", "정책 이력", "실제 출고·실제 감축량\n정책×지역×기간 적재"],
    ["03", "모델 학습", "기준선·공간확산\n직접·파급효과 추정"],
    ["04", "화면 연결", "실제 결과를 지도·시계열\nScenario에 반영"],
    ["05", "검증 공개", "통과 결과만 제공\n불확실성·품질 병기"],
  ];
  stages.forEach(([num, title, detail], i) => {
    const left = 58 + i * 238;
    addPanel(s, left, 300, 204, 202, i === 0 ? C.paleBlue : i === 4 ? C.paleTeal : C.white, C.rule);
    addText(s, num, { left: left + 20, top: 326, width: 52, height: 24 }, { fontSize: 14, bold: true, color: C.teal });
    addText(s, title, { left: left + 20, top: 371, width: 164, height: 36 }, { fontSize: 23, bold: true });
    addText(s, detail, { left: left + 20, top: 427, width: 166, height: 48 }, { fontSize: 15, color: C.slate });
    if (i < 4) addArrow(s, left + 206, 384, 28, C.blue);
  });
  addText(s, "현재 프로토타입은 0단계: UX·DB 설계 완료", { left: 345, top: 570, width: 590, height: 28 }, { fontSize: 19, color: C.muted, alignment: "center" });
  return s;
}

function addSlide11(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 11, "Validation");
  addTitle(s, "검증을 통과한 결과만 정책 시나리오로 제시한다", "ClicoMap의 신뢰성은 한 가지 정확도 수치가 아니라 데이터·모델·사용성 검증의 결합으로 판단한다.");
  addGate(s, "01", "데이터 검증", "결측·매핑·출처·보간 여부를 점검하고 데이터 품질을 결과와 함께 표시한다.", 80, 275, C.paleBlue);
  addGate(s, "02", "모델 검증", "사전추세·위약 시행일·위약 대상지와 시간·지역 홀드아웃으로 검증한다.", 475, 275, C.paleTeal);
  addGate(s, "03", "사용성 검증", "전문가가 시나리오의 해석 가능성과 정책 검토의 유용성을 평가한다.", 870, 275, "#EDE9FE");
  addText(s, "검증 전에는 ‘인과효과’가 아니라 ‘시나리오 추정치’로 제시", { left: 216, top: 575, width: 850, height: 32 }, { fontSize: 22, bold: true, color: C.warning, alignment: "center" });
  return s;
}

function addSlide12(p) {
  const s = p.slides.add(); s.background.fill = C.bg; addPageChrome(s, 12, "Closing");
  addText(s, "국가 전략과 지역 실행을\n연결하는 보완 도구", { left: 70, top: 140, width: 570, height: 140 }, { fontSize: 50, bold: true });
  addText(s, "IAM이 장기·광역 정책 경로를 설계한다면,\nClicoMap은 실제 지역 정책의 실행 질문을 탐색한다.", { left: 74, top: 325, width: 500, height: 70 }, { fontSize: 22, color: C.slate });
  addPill(s, "정확한 대체가 아닌 정직한 보완", 74, 455, 285, C.paleTeal, C.teal);
  // National-to-local conceptual zoom, kept abstract and editable.
  addShape(s, "ellipse", { left: 765, top: 155, width: 330, height: 330 }, C.paleBlue, { style: "solid", fill: C.blue, width: 2 });
  addText(s, "국가·광역\n장기 전략", { left: 825, top: 283, width: 210, height: 56 }, { fontSize: 28, bold: true, color: C.blue, alignment: "center" });
  addArrow(s, 850, 505, 160, C.teal);
  addShape(s, "ellipse", { left: 842, top: 565, width: 176, height: 92 }, C.teal, { style: "solid", fill: C.teal, width: 1 });
  addText(s, "시군구 정책\n실행 검토", { left: 863, top: 588, width: 134, height: 40 }, { fontSize: 20, bold: true, color: C.white, alignment: "center" });
  addText(s, "목표: 지역 정책을 더 투명하고 빠르게 검토", { left: 578, top: 670, width: 630, height: 24 }, { fontSize: 16, color: C.muted, alignment: "right" });
  return s;
}

async function main() {
  await fs.mkdir(OUT_DIR, { recursive: true });
  const p = Presentation.create({ slideSize: { width: W, height: H } });
  [addSlide1, addSlide2, addSlide3, addSlide4, addSlide5, addSlide6, addSlide7, addSlide8, addSlide9, addSlide10, addSlide11, addSlide12].forEach(fn => fn(p));

  for (const [index, slide] of p.slides.items.entries()) {
    const png = await p.export({ slide, format: "png", scale: 1 });
    await writeBlob(join(OUT_DIR, `slide-${String(index + 1).padStart(2, "0")}.png`), png);
  }
  const montage = await p.export({ format: "webp", montage: true, scale: 1 });
  await writeBlob(join(OUT_DIR, "deck-montage.webp"), montage);
  const pptx = await PresentationFile.exportPptx(p);
  await pptx.save(OUT_PPTX);
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
