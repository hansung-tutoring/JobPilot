import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const fixture = JSON.parse(readFileSync(resolve(process.cwd(), "../backend/fixtures/android_submission.json"), "utf8"));

test("제출용 Android 실공고: 프로필 3개·막대·근거·기록", async ({ page, request }) => {
  test.skip(process.env.SUBMISSION_DEMO !== "1", "가상 프로필 전용 격리 DB에서만 실행");
  test.setTimeout(190000);
  const mode = process.env.SUBMISSION_LLM === "1" ? "llm" : "example";
  const urls: string[] = [];
  for (const scenario of fixture.cases) {
    expect((await request.put("/api/profile", { data: { items: scenario.items } })).ok()).toBeTruthy();
    await page.goto("/#catalog");
    await page.getByRole("button", { name: /^잡코리아/ }).click();
    await page.locator(`a[href="#catalog/${fixture.catalog_id}"]`).click();
    if (mode === "llm") await page.getByLabel("분석 모드").selectOption("llm");
    await page.getByRole("button", { name: mode === "llm" ? "내 프로필을 보내 실제 AI 분석" : "내 프로필로 분석" }).click();
    const review = page.waitForURL(/#review\//);
    await review;
    const url = page.url();
    urls.push(url);
    await expect(page.getByRole("heading", { name: "조건별 판정" })).toBeVisible({ timeout: 50000 });
    const id = url.split("#review/")[1];
    const result = await (await request.get(`/api/analyses/${id}`)).json();
    expect(result.mode).toBe(mode);
    expect(result.catalog_id).toBe(fixture.catalog_id);
    expect(result.profile).toEqual(scenario.items);
    expect(result.result.relevance).toHaveLength(2);
    const mandatory = result.result.conditions.filter((r: {kind: string}) => r.kind === "필수조건");
    expect(mandatory).toHaveLength(2);
    console.log(JSON.stringify({ name: scenario.name, url, expected: scenario.expected_required,
      actual: mandatory.map((r: {verdict: string; line: number}) => [r.verdict, r.line]) }));
    const [label, count] = Object.entries(result.result.distribution["필수조건"]).find(([, n]) => n)!;
    await page.getByRole("button", {name: `필수조건 ${label} ${count}건 보기`}).click();
    await expect(page.locator(".conditionlist button")).toHaveCount(Number(count));
    await page.locator(".conditionlist button").first().click();
    await expect(page.getByRole("dialog").locator("mark").first()).toBeVisible();
    await expect(page.getByRole("heading", {name: "프로필 근거"})).toBeVisible();
    await page.getByRole("button", { name: "닫기", exact: true }).click();
  }
  await page.goto("/#history");
  await page.locator(`a[href="${new URL(urls[0]).hash}"]`).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "조건별 판정" })).toBeVisible();
  await expect(page).toHaveURL(urls[0]);
  await page.screenshot({ path: "test-results/submission-desktop.png" });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({ path: "test-results/submission-mobile.png" });
});
