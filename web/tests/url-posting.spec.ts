import { expect, test } from "@playwright/test";

test.beforeEach(async ({ request }) => {
  const data = await (await request.get("/api/workspace")).json();
  expect((await request.put("/api/profile", { data: { items: data.example.items } })).ok()).toBeTruthy();
});

test("지원하지 않는 원티드 주소로 분석을 만들지 않고 보완 화면을 연다", async ({ page }) => {
  const wanted = "https://www.wanted.co.kr/wd/396190";
  await page.goto("/#posting");
  const url = page.getByLabel("채용공고 URL");
  await url.fill("http://careers.example.org/job");
  await url.press("Enter");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("HTTPS");
  await url.fill(wanted);
  await url.press("Enter");
  await expect(page).toHaveURL(/#catalog\/[\da-f-]+\/supplement$/);
  await expect(page.getByRole("link", { name: "플랫폼 원문" })).toHaveAttribute("href", wanted);
  await expect(page.getByLabel("확인한 공고 텍스트")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "이 공고에 자료 보완" })).toBeVisible();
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
