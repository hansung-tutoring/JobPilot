import { expect, test } from "@playwright/test";

const catalog = "c6e3ffc7-c79a-46ed-9b77-80704e51f8e2";
test("로컬 기본 프로필은 검토 후에만 저장되고 재분석에 반영된다", async ({page,request}) => {
  test.skip(process.env.SUBMISSION_DEMO !== "1", "개인 파일을 연결한 격리 DB에서만 실행");
  test.setTimeout(45000);
  const old = await (await request.get("/api/workspace")).json();
  const preset = await (await request.get("/api/profile/preset")).json();
  expect(preset.items.length).toBeGreaterThan(0);
  const item = preset.items.find((value: {category:string}) => value.category === "학력");
  const altered = {...item, fields:{[ "학교명" ]:item.fields["학교명"], "비고":"격리 테스트에서 보존할 값"}};
  try {
    expect((await request.put("/api/profile", {data:{items:[altered]}})).ok()).toBeTruthy();
    await page.goto("/#profile");
    const load = page.getByRole("button", {name:"내 기본 프로필 불러오기",exact:true});
    await load.click();
    await expect(page.getByRole("status")).toContainText("검토한 뒤 프로필 저장");
    expect((await (await request.get("/api/workspace")).json()).items).toEqual([altered]);
    await load.click();
    await expect(page.getByRole("status")).toContainText("추가할 기본 프로필 항목이 없습니다");
    await page.getByRole("button", {name:"프로필 저장",exact:true}).click();
    await expect(page.getByRole("status")).toContainText("프로필을 저장했습니다");
    const workspace = await (await request.get("/api/workspace")).json();
    expect(workspace.items).toHaveLength(preset.items.length);
    expect(workspace.items.find((value:{id:string}) => value.id === item.id).fields["비고"]).toBe(altered.fields["비고"]);
    await page.goto("/#catalog/" + catalog);
    await expect(page.getByRole("option",{name:"실제 AI · AI 설정 필요"})).toBeAttached();
    await page.getByRole("button",{name:"내 프로필로 분석",exact:true}).click();
    await page.waitForURL(/#review\//);
    await expect(page.getByRole("heading",{name:"필수 지원자격",exact:true})).toBeVisible({timeout:15000});
    const id = new URL(page.url()).hash.split("/")[1];
    const result = await (await request.get("/api/analyses/" + id)).json();
    expect(result.result.conditions.filter((row:{kind:string}) => row.kind === "필수조건").map((r:{verdict:string})=>r.verdict)).toEqual(["미충족","충족"]);
    expect(result.result.conditions.find((r:{quote:string})=>r.quote.includes("유관업무")).reason).toContain("기간 기준");
    expect(Object.values(result.result.career_months)).toEqual([60]);
    expect(result.result.relevance.map((r:{kind:string})=>r.kind)).toEqual(["연결 경험","확인할 역량"]);
  } finally {
    await request.put("/api/profile", {data:{items:old.items}});
  }
});

test("저장한 모의 AI 보고서와 연결된 근거를 데스크톱·모바일에서 확인", async ({page}) => {
  test.skip(!process.env.MOCK_REVIEW_ID, "모의 응답으로 저장한 격리 검증 결과 필요");
  await page.goto("/#review/" + process.env.MOCK_REVIEW_ID);
  await expect(page.getByText("모의 AI 응답 · 외부 호출 없음")).toBeVisible();
  await expect(page.getByRole("heading", {name:"이 공고의 핵심 해석"})).toBeVisible();
  await expect(page.getByRole("heading", {name:"지원서에서 앞세울 경험"})).toBeVisible();
  await expect(page.getByRole("heading", {name:"면접과 회사에 확인할 질문"})).toBeVisible();
  await expect(page.locator("details")).toHaveCount(0);
  await page.screenshot({path:"test-results/deep-review-desktop.png",fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(() => window.scrollTo(0,0));
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({path:"test-results/deep-review-mobile.png"});
  await page.getByRole("heading", {name:"지원서에서 앞세울 경험"}).evaluate(el => el.scrollIntoView({block:"start"}));
  await page.screenshot({path:"test-results/deep-review-mobile-insights.png"});
});
