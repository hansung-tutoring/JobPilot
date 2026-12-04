import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const fixture = JSON.parse(
  readFileSync(
    resolve(process.cwd(), "../backend/fixtures/brand_review.json"),
    "utf8",
  ),
);
test("동일한 공고와 세 프로필, 최종 본문과 근거를 대조한다", async ({
  page,
  request,
}) => {
  const expected = [0, 33, 0];
  let projectReport = "";
  for (const [n, items] of fixture.profiles.entries()) {
    expect(
      (await request.put("/api/profile", { data: { items } })).ok(),
    ).toBeTruthy();
    await page.goto("/#posting");
    await page.getByLabel("채용공고 URL").fill(fixture.source_url);
    await page.getByRole("button", { name: "분석하기", exact: true }).click();
    await expect(page.getByText("이용 조건으로 보류", { exact: true })).toBeVisible();
    await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
    await page.getByRole("button", { name: "본문 붙여넣기", exact: true }).click();
    await page.getByLabel("채용공고 텍스트").fill(fixture.lines.join("\n"));
    await page.getByRole("button", { name: "섹션별 미리보기" }).click();
    await expect(page.locator(".sectionsheet")).toContainText("근무지역");
    await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
    await page.getByRole("button", { name: "이 본문으로 분석" }).click();
    await expect(page.locator(".match-rate")).toHaveText(expected[n] + "%");
    await expect(page.locator(".metaline")).toContainText("원문 링크 · 사용자 직접 입력");
    await expect(page.locator(".dutytable tbody tr")).toHaveCount(6);
    await expect(page.locator(".conditionlist button")).toHaveCount(5);
    if (n === 1) projectReport = page.url();
    if (n === 2)
      await expect(page.locator(".priority")).toContainText("18개월");
  }
  await page.goto(projectReport);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(page.locator(".match-rate")).toHaveText("33%");
  await page.screenshot({ path: "test-results/decision-desktop.png" });
  await page.getByRole("button", { name: "필수조건 충족 1건 보기" }).click();
  await expect(page.locator(".conditionlist button")).toHaveCount(1);
  await page.locator(".conditionlist button").click();
  await expect(
    page.getByRole("dialog").locator(".sourcegrid mark"),
  ).toHaveCount(2);
  await page.screenshot({ path: "test-results/decision-evidence.png" });
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(page.locator(".decision-summary")).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: "test-results/decision-mobile.png" });
  await page.locator(".match").click();
  await expect(page.locator(".dutytable tbody tr").first()).toBeInViewport();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  await page.getByRole("button", { name: "T03 업무 근거 보기" }).click();
  await expect(page.getByRole("dialog")).toContainText("가이드를 제작했습니다");
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await page.locator(".priority").getByRole("link", { name: "경력 보강" }).click();
  await expect(page.getByRole("heading", { name: "경력 항목" })).toBeVisible();
  await request.put("/api/profile", { data: { items: [] } });
  await page.goto(projectReport);
  await expect(page.locator(".match-rate")).toHaveText("33%");
  await page.goto("/#history");
  const wanted = page.getByRole("button", { name: /^원티드 \d/ });
  await wanted.click();
  const rows = page.locator(".history .tablerow");
  await expect(rows).toHaveCount(Number(await wanted.locator("b").innerText()));
  await expect(rows.first().locator(".history-platform")).toHaveText("원티드");
});
