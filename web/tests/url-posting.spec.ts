import { expect, test } from "@playwright/test";

test.beforeEach(async ({ request }) => {
  const data = await (await request.get("/api/workspace")).json();
  expect((await request.put("/api/profile", { data: { items: data.example.items } })).ok()).toBeTruthy();
});

test("신고된 원티드·잡코리아 URL과 사람인 지원 범위, 출처 보존을 확인한다", async ({ page }) => {
  const wanted = "https://www.wanted.co.kr/wd/396190";
  const jobkorea = "https://www.jobkorea.co.kr/Recruit/GI_Read/50352489?Oem_Code=C1&logpath=1&stext=%EC%95%88%EB%93%9C%EB%A1%9C%EC%9D%B4%EB%93%9C&listno=6&sc=630";
  await page.goto("/#posting");
  const url = page.getByLabel("채용공고 URL");
  await expect(page.getByText("URL 자동 분석: Lever·잡알리오 공개 상세 공고")).toBeVisible();
  await url.fill("http://careers.example.org/job");
  await url.press("Enter");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("HTTPS");
  const openDirect = page.getByRole("button", { name: "텍스트 직접 입력" });
  await openDirect.click();
  await page.getByLabel("채용공고 텍스트").fill("다른 공고의 직접 입력 초안");
  await openDirect.click();
  await url.fill("https://www.saramin.co.kr/zf_user/jobs/list/job-category");
  await page.getByRole("button", { name: "분석하기", exact: true }).click();
  await expect(page.locator(".blocked")).toContainText("공고 목록에서 분석 가능");
  await expect(page.getByRole("link", { name: "원문 열기" })).toBeVisible();
  await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
  for (const [address, platform, status, reason, image] of [
    [wanted, "원티드", "앱에서 수집 보류", "HTTP 403", "wanted"],
    [jobkorea, "잡코리아", "공고 목록에서 분석 가능", "저장된 카탈로그 공고", "jobkorea"],
  ]) {
    await url.fill(address);
    await url.press("Enter");
    await expect(page.locator(".blocked")).toContainText(status);
    await expect(page.locator(".blocked")).toContainText(platform);
    await expect(page.locator(".blocked")).toContainText(reason);
    await expect(page.getByRole("link", { name: "원문 열기" })).toHaveAttribute("href", address);
    await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
    await page.screenshot({ path: `test-results/source-${image}.png` });
  }
  await page.getByRole("button", { name: "본문 붙여넣기", exact: true }).click();
  const body = page.getByLabel("채용공고 텍스트");
  await expect(body).toBeFocused();
  await expect(body).toHaveValue("");
  await body.fill("  ");
  const run = page.getByRole("button", { name: "이 본문으로 분석" });
  await expect(run).toBeDisabled();
  await body.fill("잡코리아 직접 입력 테스트 공고\n필수조건\nJava 사용 경험");
  await run.click();
  await expect(page.getByRole("heading", { name: "필수조건 충족" })).toBeVisible();
  await expect(page.locator(".metaline")).toContainText("잡코리아");
  await expect(page.locator(".metaline")).toContainText("사용자 직접 입력");
  await expect(page.getByRole("link", { name: "공고 원문 열기" })).toHaveAttribute("href", jobkorea);
  await expect(page.locator(".match")).toContainText("산출 보류");
  await page.goto("/#history");
  await page.getByRole("button", { name: /^잡코리아 \d/ }).click();
  await expect(page.locator(".history .tablerow").first()).toContainText("잡코리아 직접 입력 테스트 공고");
});

for (const mobile of [false, true]) {
  test(`실제 공개 공고 원클릭 분석과 근거 (${mobile ? "모바일" : "데스크톱"})`, async ({ page }) => {
    const source = process.env.LIVE_JOB_URL;
    test.skip(!source, "LIVE_JOB_URL로 실행하는 외부 사이트 연동 검사");
    if (mobile) await page.setViewportSize({ width: 390, height: 844 });
    let starts = 0;
    let separate = 0;
    page.on("request", (r) => {
      const path = new URL(r.url()).pathname;
      if (r.method() === "POST" && path === "/api/analyses/from-url") starts++;
      if (r.method() === "POST" && ["/api/postings", "/api/postings/preview", "/api/analyses"].includes(path)) separate++;
    });
    await page.goto("/#posting");
    await page.getByLabel("채용공고 URL").fill(source!);
    const launch = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/analyses/from-url");
    const button = page.getByRole("button", { name: "분석하기", exact: true });
    await button.click();
    const result = await (await launch).json();
    expect(result.id, result.reason ?? result.detail).toBeTruthy();
    await expect(page).toHaveURL(new RegExp("#review/" + result.id + "$"));
    await expect(page.getByRole("heading", { name: "조건별 판정" })).toBeVisible();
    expect(starts).toBe(1);
    expect(separate).toBe(0);
    await expect(page.getByRole("link", { name: "공고 원문 열기" })).toHaveAttribute("href", source!);
    await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
    await page.screenshot({ path: `test-results/v4-live-${mobile ? "mobile" : "desktop"}.png` });
    const target = page.locator(".conditionlist button").filter({ hasText: /Spring|Kotlin|Java/i }).last();
    await target.click();
    const panel = page.getByRole("dialog");
    await expect(panel.locator(".sourcegrid section").first().locator("mark")).toBeVisible();
    const line = Number((await panel.getByText(/원문 \d+행/).innerText()).match(/\d+/)![0]);
    const snapshot = await (await page.request.get("/api/analyses/" + result.id)).json();
    expect(snapshot.body.split("\n")[line - 1]).toContain(await panel.locator("blockquote").first().innerText());
    expect(snapshot.mode).toBe("example");
    if (!mobile) await page.screenshot({ path: "test-results/v4-live-evidence.png" });
  });
}
