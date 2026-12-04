import { expect, test } from "@playwright/test";

const optIn = process.env.LIVE_KOREAN_SYNC === "1";
const phases = [
  { name: "사람인", source: "saramin", keyword: "AI 데이터 엔지니어" },
  { name: "잡코리아", source: "jobkorea", keyword: "안드로이드" },
];
test.describe.configure({ mode: "parallel" });

for (const { name, source, keyword } of phases) {
  test(`${name} 탭에서 실공고를 수집하고 새로고침 후 분석`, async ({ page, request }) => {
    test.skip(!optIn, "실제 외부 공개 목록을 조회하는 opt-in 검증");
    test.setTimeout(390000);
    const endpoint = `/api/catalog/sync/${source}`;
    await page.goto("/#catalog");
    await page.getByRole("button", { name: new RegExp(`^${name}`) }).click();
    const search = page.getByLabel("플랫폼 수집 검색어");
    await search.fill(keyword);
    await expect(page.getByLabel("상세 조회 최대 건수")).toHaveValue("10");
    const started = page.waitForResponse(r => r.url().endsWith(endpoint) && r.request().method() === "POST");
    await page.getByRole("button", { name: "공고 가져오기", exact: true }).click();
    const accepted = await started;
    expect(accepted.status()).toBe(202);
    const { run: queued } = await accepted.json();
    const duplicate = await request.post(endpoint, { data: { keyword, limit: 1 } });
    expect(duplicate.status()).toBe(409);
    await page.reload();
    const status = page.getByRole("status", { name: "공고 수집 상태" });
    await expect(status.getByText(/수집 중|수집 대기 중|수집 완료|부분 완료|수집 실패/)).toBeVisible();
    await expect(status.getByText(/수집 완료|부분 완료|수집 실패/)).toBeVisible({ timeout: 350000 });
    const { run } = await (await request.get(endpoint)).json();
    console.log(`${name} run=${run.id} status=${run.status} ${JSON.stringify(run.stats)} ${JSON.stringify(run.errors)}`);
    expect(run.id).toBe(queued.id);
    expect(run.stats.attempted).toBeLessThanOrEqual(10);
    expect(run.stats.unattempted).toBe(run.stats.found - run.stats.attempted);
    await expect(status.getByText("마지막 실행:", { exact: false })).toBeVisible();
    await page.screenshot({ path: `test-results/korean-${source}-worker.png`, fullPage: true });
    const list = await (await request.get("/api/catalog", { params: { platform: name } })).json();
    const posting = list.items.find((item: { materials: string }) => item.materials === "본문 확보");
    expect(run.stats.body_ready, "기존 저장분이 있어도 이번 실행의 본문 확보를 별도로 검사").toBeGreaterThan(0);
    expect(posting).toBeTruthy();
    await page.locator(`a[href="#catalog/${posting.id}"]`).click();
    await expect(page.getByRole("link", { name: "플랫폼 원문" })).toHaveAttribute("href", posting.source_url);
    console.log(`${name} representative source=${posting.source_url} local=${page.url()}`);
    await page.getByRole("button", { name: "내 프로필로 분석" }).click();
    await expect(page.getByText(/규칙 기반 결과/)).toBeVisible({ timeout: 30000 });
    await page.getByRole("button", { name: /업무 근거 보기/ }).first().click();
    await expect(page.getByRole("dialog").locator("mark").first()).toBeVisible();
    await expect(page.getByRole("dialog").getByRole("heading", { name: "프로필 근거" })).toBeVisible();
  });
}
