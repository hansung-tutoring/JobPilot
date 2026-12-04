import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

async function start(request: APIRequestContext, body: string) {
  const { example } = await (await request.get("/api/workspace")).json();
  await request.put("/api/profile", { data: { items: example.items } });
  const stored = await (await request.post("/api/postings", { data: { body } })).json();
  const response = await request.post("/api/analyses", { data: { posting_id: stored.id, mode: "example" } });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).id as string;
}

test("이미지 OCR로 같은 보고서를 보완하고 이전 결과와 근거를 보존한다", async ({ page, context, request }) => {
  test.setTimeout(60000);
  const parent = await start(request, "Backend Service\n필수조건\nJava 사용 경험");
  const fixture = await context.newPage();
  await fixture.setViewportSize({ width: 960, height: 520 });
  await fixture.setContent('<body style="background:white;color:black;font:36px Arial;padding:25px"><h1>Backend Service</h1><h2>Responsibilities</h2><p>Develop and maintain Java APIs</p><p>Document service behavior and review tests</p></body>');
  const image = await fixture.screenshot();
  await fixture.close();
  await page.goto("/#review/" + parent);
  await expect(page.locator(".match")).toContainText("산출 보류");
  await page.getByText("자료 상세 및 문서 보완", { exact: true }).click();
  await page.getByLabel("공고문·직무기술서 추가").setInputFiles({ name: "scan.png", mimeType: "image/png", buffer: image });
  await page.getByRole("button", { name: "선택한 문서로 보완" }).click();
  await page.getByRole("button", { name: "같은 공고로 확인하고 보완" }).click({ timeout: 30000 });
  await expect(page.getByText("이전 버전과 달라진 내용")).toBeVisible({ timeout: 30000 });
  await expect(page.locator(".material-status")).toContainText(/이미지 OCR\s*(?:부분 )?판독/);
  await expect(page.locator(".dutytable")).toContainText("Develop and maintain Java APIs", { ignoreCase: true });
  const current = page.url();
  expect(current).not.toContain(parent);
  await page.getByRole("button", { name: "T01 업무 근거 보기" }).click();
  await expect(page.getByRole("dialog").locator(".material-origin")).toContainText("scan.png · 1쪽 · OCR");
  await page.screenshot({ path: "test-results/doc-ocr-evidence.png" });
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await page.getByRole("link", { name: "이전 버전" }).click();
  await expect(page.locator(".match")).toContainText("산출 보류");
  await page.goto(current);
  await expect(page.locator(".dutytable tbody tr")).toHaveCount(2);
});

test("민간 미지원 URL의 같은 공고에 PDF를 보완해 분석한다", async ({ page, context }) => {
  test.setTimeout(60000);
  const fixture = await context.newPage();
  await fixture.setContent("<h1>Application Engineer</h1><h2>Requirements</h2><p>Experience reviewing application changes and testing APIs</p><h2>Responsibilities</h2><p>Maintain service documentation and engineer integrations</p>");
  const pdf = await fixture.pdf();
  await fixture.close();
  await page.goto("/#posting");
  await page.getByLabel("채용공고 URL").fill("https://www.wanted.co.kr/wd/396190");
  await page.getByRole("button", { name: "분석하기", exact: true }).click();
  await expect(page).toHaveURL(/#catalog\/[\da-f-]+\/supplement$/);
  const catalog = page.url().split("/").at(-2);
  await page.getByLabel("공고문·직무기술서 추가").setInputFiles({ name: "notice.pdf", mimeType: "application/pdf", buffer: pdf });
  await page.getByRole("button", { name: "자료 저장 및 추출" }).click();
  await page.getByRole("button", { name: "같은 공고임을 확인하고 저장" }).click();
  await page.getByRole("button", { name: "보완한 자료로 내 프로필 분석" }).click();
  await expect(page).toHaveURL(/#review\/[\da-f-]+$/);
  const id = page.url().split("/").at(-1);
  const result = await (await page.request.get("/api/analyses/" + id)).json();
  expect(result.catalog_id).toBe(catalog);
  expect(result.body).toContain("Experience reviewing application changes");
});

test("스크린샷에 나온 두 모집분야를 조건 건수에서 분리한다", async ({ page, request }) => {
  const id = await start(request, [
    "기간제 채용", "필수조건", "[공통 자격요건]", "성별, 학력 및 전공: 제한 없음",
    "※단, 공고마감일 기준 정년(60세)에 도달한 자는 지원 불가",
    "[필수 자격요건]", "기간제 보건직(작업치료사): 공고일 기준 작업치료사 면허증 소지자",
    "기간제 기술직(전산담당): 공고일 기준 정보처리산업기사 이상 자격증 소지자",
    "※ 자세한 내용은 채용공고문 확인",
  ].join("\n"));
  await page.goto("/#review/" + id);
  await expect(page.locator(".conditionlist button")).toHaveCount(1);
  await page.getByLabel("모집분야").selectOption("기간제 기술직(전산담당)");
  await expect(page.locator(".conditionlist button")).toHaveCount(2);
  await expect(page.locator(".conditionlist")).toContainText("정보처리산업기사 이상");
  await expect(page.locator(".conditionlist")).not.toContainText("작업치료사 면허증");
});
