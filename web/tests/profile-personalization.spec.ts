import { expect, test } from "@playwright/test";

const catalog = "c6e3ffc7-c79a-46ed-9b77-80704e51f8e2";

test("저장한 학위·담당 업무를 반영하고 이전 결과는 보존한다", async ({ page, request }) => {
  test.skip(process.env.SUBMISSION_DEMO !== "1", "기존 실공고가 있는 격리 DB 전용");
  test.setTimeout(100000);
  page.setDefaultTimeout(8000);
  const initial = await (await request.get("/api/workspace")).json();
  const saves = () => page.waitForResponse(r => r.url().endsWith("/api/profile") && r.request().method() === "PUT" && r.ok());
  async function save() {
    const saved = saves();
    await page.getByRole("button", {name:"프로필 저장", exact:true}).click();
    await saved;
    await expect(page.getByRole("status")).toContainText("프로필을 저장했습니다");
  }
  async function analyze() {
    await page.goto("/#catalog/" + catalog);
    await page.getByRole("button", {name:"내 프로필로 분석", exact:true}).click();
    await page.waitForURL(/#review\//);
    await expect(page.getByRole("heading", {name:"필수 지원자격", exact:true})).toBeVisible({timeout:30000});
    const hash = new URL(page.url()).hash;
    return { hash, data: await (await request.get("/api/analyses/" + hash.split("/")[1])).json() };
  }
  const required = (data: any) => data.result.conditions.filter((row: any) => row.kind === "필수조건").map((row: any) => row.verdict);
  try {
    expect((await request.put("/api/profile", {data:{items:[]}})).ok()).toBeTruthy();
    const absent = await analyze();
    expect(required(absent.data)).toEqual(["확인 필요","확인 필요"]);
    await page.goto("/#profile");
    await page.getByRole("button", {name:"항목 추가", exact:true}).click();
    await page.getByLabel("학교명").fill("가상대학교");
    await page.getByRole("combobox", {name:"학위", exact:true}).selectOption("전문학사");
    await page.getByRole("combobox", {name:"학적 상태", exact:true}).selectOption("졸업");
    await page.getByLabel("전공").fill("컴퓨터공학");
    await page.getByRole("button", {name:/^경력/}).click();
    await page.getByRole("button", {name:"항목 추가", exact:true}).click();
    await page.getByLabel("회사명").fill("가상 연구소");
    await page.getByLabel("직무·담당 역할").fill("Android 개발자");
    await page.getByLabel("입사 연월").fill("2020-01");
    await page.getByLabel("퇴사 연월").fill("2024-06");
    await save();
    await page.reload();
    await expect(page.getByRole("combobox", {name:"학위", exact:true})).toHaveValue("전문학사");
    await expect(page.getByRole("combobox", {name:"학적 상태", exact:true})).toHaveValue("졸업");
    const initialRun = await analyze();
    expect(required(initialRun.data)).toEqual(["미충족","확인 필요"]);
    await expect(page.getByRole("row").filter({hasText:"경력3년↑"})).toContainText("전체 등록 경력은 54개월");
    await page.goto("/#profile");
    await page.getByRole("combobox", {name:"학위", exact:true}).selectOption("학사");
    await page.getByRole("button", {name:/^경력/}).click();
    await page.getByLabel("실제 담당 업무").fill("Kotlin으로 안드로이드 앱을 개발했습니다. 외부 SDK 연동을 구현했습니다.");
    await save();
    await page.screenshot({path:"test-results/personalization-profile.png"});
    const updated = await analyze();
    expect(required(updated.data)).toEqual(["충족","충족"]);
    expect(updated.data.result.relevance.map((row: any) => row.kind)).toEqual(["연결 경험","확인할 역량"]);
    await expect(page.getByRole("heading", {name:"지원서와 면접에서 앞세울 경험"})).toBeVisible();
    await expect(page.locator("details")).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({path:"test-results/personalization-desktop.png",fullPage:true});
    await page.setViewportSize({width:390,height:844});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({path:"test-results/personalization-mobile.png"});
    await page.getByRole("heading", {name:"주요업무와 내 경험"}).scrollIntoViewIfNeeded();
    await page.screenshot({path:"test-results/personalization-mobile-evidence.png"});
    await page.goto("/" + initialRun.hash);
    await expect(page.getByText(/저장된 프로필이 바뀌었어요/)).toBeVisible();
    const old = await (await request.get("/api/analyses/" + initialRun.data.id)).json();
    expect(old.profile).toEqual(initialRun.data.profile);
    expect(old.result).toEqual(initialRun.data.result);
    console.log(JSON.stringify({absent:absent.hash,mismatch:initialRun.hash,matched:updated.hash}));
  } finally {
    await request.put("/api/profile", {data:{items:initial.items}});
  }
});
