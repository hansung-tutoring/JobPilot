import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chromium } from 'playwright';
import { detailId, matchesFrame, positionRenderRequest, readBody } from './collect-jobkorea.mjs';

test('allows only the browser-rendered action for the same public detail URL', () => {
  const url = 'https://www.jobkorea.co.kr/Recruit/GI_Read/123?logpath=1';
  const request = { method: () => 'POST', isNavigationRequest: () => false, resourceType: () => 'fetch',
    headers: () => ({ 'next-action': 'example' }), url: () => url };
  assert.ok(positionRenderRequest(request, url));
  assert.ok(positionRenderRequest({ ...request, url: () => url.split('?')[0] }, url + '&positionId=sample'));
  assert.ok(!positionRenderRequest(request, url.replace('123', '456')));
  assert.ok(!positionRenderRequest({ ...request, headers: () => ({}) }, url));
  assert.ok(!positionRenderRequest({ ...request, isNavigationRequest: () => true }, url));
});

test('matches a public detail link and a rendered iframe for the same ID', () => {
  assert.equal(detailId('/Recruit/GI_Read/123?logpath=1'), '123');
  assert.equal(detailId('https://notjobkorea.co.kr/Recruit/GI_Read/123'), null);
  assert.equal(detailId('/Login/Login_Tot.asp?re_url=/Recruit/GI_Read/123'), undefined);
  assert.equal(matchesFrame('https://www.jobkorea.co.kr/Recruit/GI_Read_Comt_Ifrm?Gno=123', '123'), true);
  assert.equal(matchesFrame('https://www.jobkorea.co.kr/Recruit/GI_Read_Comt_Ifrm?Gno=123&Gno=999', '123'), false);
  assert.equal(matchesFrame('https://other.example/Recruit/GI_Read_Comt_Ifrm?Gno=123', '123'), false);
});

test('reads visible table paragraphs, not images or hidden copies', async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const page = await browser.newPage();
    await page.setContent(`<iframe title="상세 모집 요강" srcdoc="<div class='view-content view-detail'>
      <img alt='회사 로고' src='https://logos.invalid/company.png'>
      <div hidden><p><b>자격요건</b></p><p>다른 직군 조건</p></div>
      <table><tr><td><p><b>담당업무</b></p><p>ㆍ앱 개발</p>
      <p><b>자격요건</b></p><p>ㆍ실무 경험</p></td></tr></table></div>"></iframe>`);
    const content = page.frameLocator('iframe').locator('.view-content');
    const result = await content.evaluate(readBody);
    assert.deepEqual(result.tokens, [['담당업무', true], ['ㆍ앱 개발', false], ['자격요건', true], ['ㆍ실무 경험', false]]);
    assert.deepEqual(result.images, []);
  } finally {
    await browser.close();
  }
});
