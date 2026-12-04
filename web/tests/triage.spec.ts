import { expect, test } from "@playwright/test";

test("필수 미충족·증빙 부족·공고 부족·프로필 없음을 구분한다", async ({ page, request }) => {
  const { example } = await (await request.get("/api/workspace")).json();
  const cases = [
    { name: "구독 결제 백엔드 개발자", items: example.items, body: "회사: 블루웨이브\n마감: 상시채용\n주요 업무\nJava 기반 서비스 API 개발\n필수조건\nPython 숙련도 상급", score: "100%", eligibility: "미충족 1건", action: "필수조건 불일치 확인", image: "mismatch" },
    { name: "브랜드 디자이너", items: [{ id: "d48d5952-ec84-4bfa-86b1-83578f9f9b40", category: "기술스택", fields: { "기술·도구명": "Figma" } }], body: "회사: 폴리오\n주요 업무\n브랜드 가이드를 제작합니다.\n필수조건\nFigma 도구를 능숙하게 다루는 분", score: "0%", eligibility: "확인 필요 1건", action: "도구 사용 근거 추가", image: "evidence-gap" },
    { name: "플랫폼 백엔드 개발자", items: example.items, body: "회사: 블루웨이브\n주요 업무\nJava 기반 서비스 API 개발", score: null, eligibility: "판단 보류", action: "공고 자격요건 확인", image: "partial" },
    { name: "프로필 없는 백엔드 검증", items: [], body: "회사: 블루웨이브\n주요 업무\nJava 기반 서비스 API 개발\n필수조건\nJava 사용 경험", score: null, eligibility: "확인 필요 1건", action: "경험 근거 등록", image: "no-profile" },
  ];
  for (const scenario of cases) {
    await request.put("/api/profile", { data: { items: scenario.items } });
    await page.goto("/#posting");
    await page.getByRole("button", { name: "텍스트 직접 입력" }).click();
    await page.getByLabel("채용공고 텍스트").fill(scenario.name + "\n" + scenario.body);
    await page.getByRole("button", { name: "이 본문으로 분석" }).click();
    await expect(page.locator(".decision-metric").getByRole("heading", { name: scenario.eligibility, exact: true })).toBeVisible();
    await expect(page.locator(".priority").getByRole("heading", { name: scenario.action })).toBeVisible();
    if (scenario.score) await expect(page.locator(".match-rate")).toHaveText(scenario.score);
    else {
      await expect(page.locator(".match strong")).toHaveText("산출 보류");
      await expect(page.locator(".match-rate")).toHaveCount(0);
    }
    await page.screenshot({ path: `test-results/v4-${scenario.image}.png` });
    if (scenario.image === "mismatch") {
      await page.getByRole("button", { name: "업무 직접 연결 1건 보기" }).click();
      await expect(page.locator(".dutytable tbody tr")).toHaveCount(1);
      await page.getByRole("button", { name: "필수조건 미충족 1건 보기" }).click();
      await expect(page.locator(".conditionlist button")).toHaveCount(1);
      await page.locator(".conditionlist button").click();
      await expect(page.getByRole("dialog")).toContainText("초급");
      await page.getByRole("button", { name: "닫기", exact: true }).click();
    }
  }
});
