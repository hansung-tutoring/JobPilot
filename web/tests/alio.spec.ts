import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

test("보훈공단 원문 URL로 잡알리오 공시와 공식 직무기술서 근거를 연다", async ({ page, request }) => {
  test.skip(process.env.LIVE_ALIO !== "1", "LIVE_ALIO=1로 실제 잡알리오 연동 확인");
  const home = await (await request.get("/api/workspace")).json();
  await request.put("/api/profile", { data: { items: home.example.items } });
  await page.goto("/#posting");
  await page.getByLabel("채용공고 URL").fill(
    "https://www.bohun.or.kr/main/na/ntt/selectNttInfo.do?mi=37029&bbsId=1158&bbsSysId=main&nttSn=187675",
  );
  await page.getByRole("button", { name: "분석하기", exact: true }).click();
  await expect(page.getByRole("heading", { name: "[본사] 계약직 기술직(전산) 채용 공고" })).toBeVisible({ timeout: 40000 });
  await expect(page.locator(".metaline")).toContainText("잡알리오");
  await expect(page.locator(".metaline")).toContainText("접수 마감");
  await expect(page.locator(".material-status")).toContainText("직무기술서 확보");
  await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "공고 원문 열기" })).toHaveAttribute(
    "href", "https://job.alio.go.kr/recruitview.do?idx=302970",
  );
  await page.locator(".conditionlist button").filter({ hasText: "정보처리기사" }).click();
  await expect(page.getByRole("dialog").locator("mark").first()).toContainText("정보처리기사");
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await expect(page.locator(".dutytable tbody")).toContainText("정보보안시스템");
  await page.getByRole("button", { name: "T01 업무 근거 보기" }).click();
  await expect(page.getByRole("dialog").locator(".material-origin")).toContainText("1쪽");
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/alio-report.png" });
});

test("잡알리오 실공고 목록에서 분석하고 같은 공고의 공식 PDF 일부로 보완한다", async ({ page, request }) => {
  const source = process.env.ALIO_CATALOG_NOTICE;
  const pdf = process.env.ALIO_CATALOG_PDF;
  test.skip(!source || !pdf, "격리된 DB의 실공고 URL과 같은 공고의 PDF 파일이 필요합니다.");
  test.setTimeout(100000);
  const response = await request.get("/api/catalog?platform=" + encodeURIComponent("잡알리오"));
  expect(response.ok()).toBe(true);
  const catalog = await response.json();
  const job = catalog.items.find((item: {source_url: string}) => item.source_url === source);
  expect(job).toBeTruthy();
  const profile = [{id: randomUUID(), category: "프로젝트", fields: {
    "프로젝트명": "상수도 민원 접수 기록 정비",
    "역할과 기여": "상수도 고객 민원 접수 및 처리 이력 기록을 담당했습니다.",
  }}];
  expect((await request.put("/api/profile", {data: {items: profile}})).ok()).toBe(true);
  await page.goto("/");
  await page.getByRole("button", {name: /^잡알리오/}).click();
  await page.locator(`a[href="#catalog/${job.id}"]`).click();
  await expect(page.getByRole("heading", {name: job.title, exact: true})).toBeVisible();
  await expect(page.getByRole("link", {name: "플랫폼 원문"})).toHaveAttribute("href", source!);
  await page.getByRole("button", {name: "내 프로필로 분석"}).click();
  await expect(page.locator(".material-status")).toContainText("직무기술서 확보", {timeout: 60000});
  const original = page.url().split("/").pop();
  expect(original).toBeTruthy();
  const parent = await (await request.get("/api/analyses/" + original)).json();
  expect(parent.status).toBe("done");
  expect(parent.catalog_id).toBe(job.id);
  expect(parent.profile).toEqual(profile);
  await page.getByRole("button", {name: "T01 업무 근거 보기"}).click();
  await expect(page.getByRole("dialog").locator(".material-origin")).toContainText("1쪽");
  await expect(page.getByRole("dialog").getByRole("heading", {name: "프로필 근거"})).toBeVisible();
  await expect(page.getByRole("dialog").locator(".sourcegrid mark").first()).toBeVisible();
  await page.screenshot({path: "test-results/alio-catalog-evidence.png"});
  await page.getByRole("button", {name: "닫기", exact: true}).click();
  await page.getByText("자료 상세 및 문서 보완", {exact: true}).click();
  await page.getByLabel("공고문·직무기술서 추가").setInputFiles(pdf!);
  await page.getByRole("button", {name: "선택한 문서로 보완"}).click();
  const confirm = page.getByRole("button", {name: "같은 공고로 확인하고 보완"});
  await expect(confirm).toBeVisible({timeout: 20000});
  await confirm.click();
  await expect(page.locator(".revision-changes")).toContainText("추가 자료", {timeout: 30000});
  const current = page.url().split("/").pop();
  expect(current).not.toBe(original);
  const child = await (await request.get("/api/analyses/" + current)).json();
  expect(child.catalog_id).toBe(job.id);
  expect(child.parent_id).toBe(original);
  expect(child.profile).toEqual(profile);
  expect(await (await request.get("/api/analyses/" + original)).json()).toEqual(parent);
  const publicDetail = await (await request.get("/api/catalog/" + job.id)).json();
  expect(publicDetail.attachments).toEqual(expect.arrayContaining([expect.objectContaining({kind: "직무기술서"})]));
  expect(publicDetail.latest_analysis).toBe(current);
  expect(publicDetail.attachments.some((item: {name: string}) => child.changes.sources_added.includes(item.name))).toBe(false);
  await page.screenshot({path: "test-results/alio-catalog-revision.png"});
});

test("잡알리오 목록 필터와 17쪽 공식 PDF 자동 분석", async ({ page, request }) => {
  const source = process.env.ALIO_LONG_NOTICE;
  test.skip(!source, "실제 17쪽 공고가 있는 잡알리오 검증 카탈로그가 필요합니다.");
  test.setTimeout(100000);
  const data = await (await request.get("/api/catalog?platform=" + encodeURIComponent("잡알리오"))).json();
  const job = data.items.find((item: {source_url: string}) => item.source_url === source);
  expect(job).toBeTruthy();
  await page.goto("/");
  await page.getByRole("button", {name: /^잡알리오/}).click();
  await expect(page.getByText("마지막 동기화:", {exact: false})).toBeVisible();
  await page.getByLabel("검색", {exact: true}).fill("예천수도지사");
  await page.getByRole("button", {name: "검색", exact: true}).click();
  await expect(page.locator(".catalog-row")).toHaveCount(1);
  await page.getByLabel("지역", {exact: true}).selectOption(job.location);
  await page.getByLabel("고용형태", {exact: true}).selectOption(job.employment);
  await page.locator(".catalog-row").click();
  await expect(page.getByText("HTML · 부분 확보")).toBeVisible();
  await page.getByRole("button", {name: "내 프로필로 분석"}).click();
  await expect(page.getByText("최종 분석 자료", {exact: true})).toBeVisible({timeout: 75000});
  await expect(page.getByText(/마감 판단 보류 · 자료 간 불일치/)).toHaveCount(0);
  await page.getByText("자료 상세 및 문서 보완", {exact: true}).click();
  await expect(page.getByText(/채용공고문_예천수도지사.*17\/17쪽/)).toBeVisible();
  const id = page.url().split("/").at(-1);
  const result = await (await request.get("/api/analyses/" + id)).json();
  const notice = result.materials.files.find((file: {kind: string}) => file.kind === "공고문");
  expect(notice.pages.map((p: {number: number}) => p.number)).toEqual(Array.from({length: 17}, (_, i) => i + 1));
  expect(notice.limit_reason).toBeNull();
  expect(result.mode).toBe("example");
  await page.screenshot({path: "test-results/alio-17-page-notice.png"});
});

test("잡알리오 실공고 번호별 직군을 먼저 선택하고 다른 직군의 요구조건을 제외한다", async ({ page, request }) => {
  const source = process.env.ALIO_MULTI_NOTICE;
  test.skip(!source, "직군이 여러 개인 실제 잡알리오 공고가 검증 카탈로그에 필요합니다.");
  test.setTimeout(90000);
  const q = new URLSearchParams({platform: "잡알리오", q: "한국토지주택공사 경기남부지역본부"});
  const listing = await (await request.get("/api/catalog?" + q)).json();
  const job = listing.items.find((item: {source_url: string}) => item.source_url === source);
  expect(job).toBeTruthy();
  await page.goto("/#catalog/" + job.id);
  const select = page.getByLabel("분석할 모집분야");
  const submit = page.getByRole("button", {name: "내 프로필로 분석"});
  await expect(submit).toBeDisabled();
  await select.selectOption({label: "연번01. 공사관리관보조(건축)"});
  await submit.click();
  await expect(page.locator(".conditionlist")).toContainText("산업기사", {timeout: 75000});
  await expect(page.locator(".conditionlist")).not.toContainText("건설사업관리 건설기술인");
  await page.screenshot({path: "test-results/alio-numbered-role.png"});
});
