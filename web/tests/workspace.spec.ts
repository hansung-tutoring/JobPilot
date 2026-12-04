import { test, expect } from "@playwright/test";

test("프로필에서 공고 분석과 저장된 근거까지", async ({ page }) => {
  await page.goto("/#posting");
  await expect(page.getByLabel("채용공고 URL")).toBeVisible();
  await expect(page.getByLabel("채용공고 텍스트")).toHaveCount(0);
  await page.goto("/#home");
  await expect(
    page.getByRole("heading", { name: "분석 대시보드" }),
  ).toBeVisible();
  await page.screenshot({ path: "test-results/dashboard.png", fullPage: true });
  await page.getByRole("link", { name: "프로필부터 시작하기" }).click();
  await page.getByRole("button", { name: "항목 추가", exact: true }).click();
  await page.getByLabel("학교명", { exact: true }).last().fill("예시대학교");
  await page.getByRole("button", { name: "예시 항목 추가" }).click();
  await page.getByRole("button", { name: "저장 후 공고 입력" }).click();
  await expect(page.getByLabel("채용공고 URL")).toBeVisible();
  await page.getByRole("button", { name: "텍스트 직접 입력" }).click();
  if (await page.getByRole("button", { name: "전체 본문 편집" }).count())
    await page.getByRole("button", { name: "전체 본문 편집" }).click();
  await page.getByLabel("채용공고 텍스트").fill("");
  await page.getByRole("button", { name: "예시 공고", exact: true }).click();
  await page.getByRole("button", { name: "이 본문으로 분석" }).click();
  await expect(
    page.locator(".decision-metric").getByRole("heading", { name: "확인 필요 1건" }),
  ).toBeVisible();
  await page.getByRole("button", { name: /C03/ }).click();
  await expect(page.getByRole("dialog")).toContainText("초급");
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await page.reload();
  await expect(
    page.locator(".decision-metric").getByRole("heading", { name: "확인 필요 1건" }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: /C01/ })).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "메뉴", exact: true }).click();
  await page.getByRole("link", { name: "대시보드", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "분석 대시보드" }),
  ).toBeVisible();
  await page.screenshot({ path: "test-results/mobile.png", fullPage: true });
  await page.goto("/#profile");
  await expect(page.getByLabel("학교명", { exact: true }).last()).toHaveValue(
    "예시대학교",
  );
});
