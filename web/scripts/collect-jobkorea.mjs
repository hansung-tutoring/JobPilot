// Read the ordinary public listing and the iframe loaded by Chrome, not a separate iframe API.
import { setTimeout as delay } from 'node:timers/promises';
import { parseArgs } from 'node:util';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const ORIGIN = 'https://www.jobkorea.co.kr';
const FRAME = 'iframe[title="상세 모집 요강"]';
const INTRO = 'iframe[title="공고 소개"][srcdoc]:not([src])';
const POSITION = 'section[aria-labelledby] [data-sentry-component="PositionDetail"] iframe[title="포지션 소개"][srcdoc]:not([src])';
const DETAIL = '.view-content.view-detail';
const ACCESS_CODES = new Set([401, 403, 429]);
const ACCESS_PATH = /\/login|captcha|challenge|\/auth(?:\/|$)/i;

class CollectionError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

export function detailId(value) {
  const url = new URL(value, ORIGIN);
  return url.origin === ORIGIN && !url.username && !url.password
    ? /^\/Recruit\/GI_Read\/([1-9][0-9]{0,11})\/?$/i.exec(url.pathname)?.[1] : null;
}

export function matchesFrame(value, id) {
  const url = new URL(value);
  return url.origin === ORIGIN && /^\/Recruit\/GI_Read_Comt_Ifrm$/i.test(url.pathname)
    && url.searchParams.getAll('Gno').length === 1 && url.searchParams.get('Gno') === id;
}

export function positionRenderRequest(request, pageUrl) {
  return request.method() === 'POST' && !request.isNavigationRequest() &&
    request.resourceType() === 'fetch' && Boolean(request.headers()['next-action']) &&
    Boolean(detailId(pageUrl)) && detailId(request.url()) === detailId(pageUrl) &&
    new URL(request.url()).pathname === new URL(pageUrl).pathname;
}

async function open(page, url) {
  const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 12000 });
  if (!response) throw new CollectionError('network_failed', '페이지 응답을 확인하지 못했습니다.');
  const status = response.status();
  if (ACCESS_CODES.has(status)) {
    throw new CollectionError(status === 429 ? 'rate_limited' : 'access_blocked', `HTTP ${status}`);
  }
  if (status >= 400) throw new CollectionError('http_error', `HTTP ${status}`);
  const final = new URL(page.url());
  if (ACCESS_PATH.test(final.pathname)) {
    throw new CollectionError('access_blocked', '로그인 또는 접근 확인 페이지로 이동했습니다.');
  }
  if (final.origin !== ORIGIN) throw new CollectionError('unexpected_redirect', '다른 사이트로 이동했습니다.');
  if (await page.locator('form[action*="captcha" i]:visible, iframe[title*="captcha" i]:visible').count()) {
    throw new CollectionError('access_blocked', 'CAPTCHA 또는 접근 확인이 표시되었습니다.');
  }
}

export function readBody(root) {
  const ignore = 'script,style,template,button,nav,form,svg,map,[hidden],[aria-hidden="true"],.advertisement,.apply-button';
  const block = 'div,p,section,article,h1,h2,h3,h4,h5,h6,li,dd,dt,th,td,tr,blockquote';
  const hidden = node => {
    const style = node.ownerDocument.defaultView.getComputedStyle(node);
    return node.matches(ignore) || style.display === 'none' || style.visibility === 'hidden';
  };
  const tokens = [];
  let length = 0, raw_truncated = false;
  function walk(node) {
    if (node !== root && hidden(node)) return;
    let buffer = '';
    const push = () => {
      const value = buffer.trim().replace(/\s+/g, ' ');
      buffer = '';
      if (!value) return;
      if (length + value.length > 18000 || tokens.length >= 600) { raw_truncated = true; return; }
      length += value.length;
      const bold = node.querySelector('b,strong');
      const boundary = node.matches('h1,h2,h3,h4,h5,h6,th,dt,.heading') ||
        Boolean(bold && bold.innerText.trim() === value && value.length <= 24 && !/^[•ㆍ·*-]/.test(value));
      tokens.push([value, boundary]);
    };
    function inline(child) {
      if (child.nodeType === 3) buffer += child.textContent;
      if (child.nodeType !== 1 || hidden(child)) return;
      if (child.matches(block) || child.querySelector(block)) { push(); walk(child); }
      else if (child.tagName === 'BR') push();
      else for (const item of child.childNodes) inline(item);
    }
    for (const child of node.childNodes) inline(child);
    push();
  }
  walk(root);
  const deco = /(?:^|[\s_/.-])(?:logo|banner|icon|badge|button|btn|advert|tracking|spacer|number-tag|tag)(?:$|[\s_/.-])|로고|광고|지원\s*버튼/i;
  const candidates = [...root.querySelectorAll('img[src]')];
  const images = [];
  for (const node of candidates) {
    if (node.closest(`${ignore},.attachment-thumbnail`) || node.hasAttribute('usemap')) continue;
    let current = node;
    while (current && current !== root && !hidden(current)) current = current.parentElement;
    if (current !== root) continue;
    const src = node.currentSrc || node.src;
    if (!src || !/\.(?:jpe?g|png)(?:[?#]|$)/i.test(src) || deco.test([src, node.className, node.alt].join(' '))) continue;
    const width = node.naturalWidth || Number.parseInt(node.getAttribute('width') || node.style.width, 10);
    const height = node.naturalHeight || Number.parseInt(node.getAttribute('height') || node.style.height, 10);
    if ((width > 0 && width < 400) || (height > 0 && height < 220)) continue;
    if (!node.naturalWidth && !node.getAttribute('width') && candidates.length > 2 && !node.classList.contains('background-img')) continue;
    if (!images.includes(src)) images.push(src);
  }
  const roleMatrix = [...root.querySelectorAll('tr')].some(row => {
    const cells = [...row.cells].map(n => n.innerText.trim().replace(/\s+/g, ''));
    return row.nextElementSibling?.tagName === 'TR' && cells.some(v => /^(모집분야|채용분야|직무|모집직무)$/.test(v))
      && cells.some(v => /^(자격요건|필수조건|지원자격|담당업무|주요업무|우대사항)$/.test(v));
  });
  return { tokens, images: images.slice(0, 8), raw_truncated,
    role_matrix: roleMatrix || root.querySelectorAll('.recruitment .recruitment-items').length > 1 };
}

function readMetadata() {
  const text = node => (node?.innerText.trim() || node?.textContent.trim() || '');
  const title = [...document.querySelectorAll('h1')].find(n => text(n));
  const company = title && [...document.querySelectorAll('h2')].filter(n => text(n) &&
    (n.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING)).at(-1);
  const field = name => {
    const values = [];
    for (const label of document.querySelectorAll('dt,span')) {
      if (label.closest('[hidden],[aria-hidden=true]') || text(label) !== name) continue;
      const wrapper = label.closest('[data-sentry-component="JobInfoItem"]');
      const value = wrapper?.children[1] || (label.tagName === 'DT' ? label.nextElementSibling
        : name === '마감일' ? label.parentElement.nextElementSibling : null);
      const raw = text(value).split('\n')[0];
      if (raw) values.push(raw);
    }
    return name === '마감일' ? (values.find(v => /20\d\d[./-]\d/.test(v)) || values[0] || '') : (values[0] || '');
  };
  const structured = [];
  for (const tag of document.querySelectorAll('script[type="application/ld+json"]')) {
    if (tag.textContent.length > 100000) continue;
    try {
      const data = JSON.parse(tag.textContent);
      for (const entry of (Array.isArray(data) ? data : data?.['@graph'] || [data])) {
        if (entry?.['@type'] === 'JobPosting') structured.push(entry);
      }
    } catch { /* Optional metadata, never a substitute for the rendered description. */ }
  }
  const job = structured.length === 1 ? structured[0] : null;
  const address = !Array.isArray(job?.jobLocation) && job?.jobLocation?.address;
  const location = address && [address.addressRegion, address.addressLocality]
    .filter(v => typeof v === 'string').join(' ');
  const closed = [...document.querySelectorAll('button, [role="status"]')].some(n => n.getClientRects().length &&
    /^(?:접수\s*마감|마감된 공고|이미 마감된 공고입니다\.?|모집\s*마감)$/.test(text(n)));
  return { title: text(title) || job?.title || '', company: text(company) || job?.hiringOrganization?.name || '',
    location: field('근무지역') || field('근무지주소') || location || '', deadline: field('마감일'), employment: field('고용형태'), closed };
}

async function extract(page, item, restricted) {
  await open(page, item.url);
  if (detailId(page.url()) !== item.id) throw new CollectionError('identity_mismatch', '목록과 상세 공고 ID가 다릅니다.');
  await page.waitForFunction(() => [...document.querySelectorAll('h1')].some(n => n.textContent.trim()), null, { timeout: 4500 });
  const initial = await page.evaluate(readMetadata);
  const metadata = async () => {
    const current = await page.evaluate(readMetadata);
    const merged = { sections: [] };
    for (const field of ['title', 'company', 'location', 'deadline', 'employment', 'closed']) {
      merged[field] = initial[field] || current[field];
    }
    if (/20\d\d[./-]\d/.test(current.deadline)) merged.deadline = current.deadline;
    return merged;
  };
  const iframe = page.locator(FRAME);
  const tab = page.getByText(/^(상세요강|채용상세)$/, { exact: true }).first();
  if (await tab.isVisible()) await tab.click({ timeout: 2500 });
  const content = iframe.contentFrame().locator(DETAIL);
  let frame;
  try {
    await page.locator(`${FRAME},${INTRO}`).first().waitFor({ state: 'attached', timeout: 8500 });
    if (!await iframe.count()) {
      const intro = page.locator(INTRO);
      if (await intro.count() !== 1 || detailId(page.url()) !== item.id ||
          !await page.getByRole('heading', { name: /총\s*\d+\s*개의 포지션/ }).count()) {
        throw new CollectionError('identity_mismatch', '공고 소개 프레임과 포지션을 검증하지 못했습니다.');
      }
      const body = intro.contentFrame().locator('body');
      await body.locator('img,p,div').first().waitFor({ state: 'attached', timeout: 4500 });
      if (await body.evaluate(n => n.ownerDocument.URL) !== 'about:srcdoc') {
        throw new CollectionError('identity_mismatch', '공고 소개 프레임이 다른 주소로 이동했습니다.');
      }
      const count = await page.getByRole('heading', { name: /총\s*\d+\s*개의 포지션/ }).first().innerText();
      const capture = await body.evaluate(readBody);
      if (Number(count.match(/\d+/)?.[0]) !== 1) return { ...await metadata(), ...capture, role_matrix: true };
      const position = page.locator(POSITION);
      try {
        await position.first().waitFor({ state: 'visible', timeout: 8500 });
        if (await position.count() !== 1 || detailId(page.url()) !== item.id) {
          throw new CollectionError('identity_mismatch', '상세 공고와 포지션 프레임의 범위를 확인하지 못했습니다.');
        }
        const positionBody = position.contentFrame().locator('body');
        await positionBody.locator('p,div,li,img,table').first().waitFor({ state: 'attached', timeout: 4500 });
        if (await positionBody.evaluate(n => n.ownerDocument.URL) !== 'about:srcdoc') {
          throw new CollectionError('identity_mismatch', '포지션 소개 프레임이 다른 주소로 이동했습니다.');
        }
        const details = await positionBody.evaluate(readBody);
        return { ...await metadata(), ...details, tokens: [...details.tokens, ['', true], ...capture.tokens],
          images: [...details.images, ...capture.images], raw_truncated: details.raw_truncated || capture.raw_truncated,
          role_matrix: details.role_matrix || capture.role_matrix };
      } catch (err) {
        if (err.name !== 'TimeoutError') throw err;
        return { ...await metadata(), ...capture, issue: { code: 'position_body_unavailable',
          reason: '공고 소개를 읽었지만 별도 포지션 소개의 업무·자격 자료는 확인하지 못했습니다.' } };
      }
    }
    await content.waitFor({ state: 'attached', timeout: 8500 });
    frame = await (await iframe.elementHandle()).contentFrame();
    await frame.waitForLoadState('domcontentloaded', { timeout: 3500 });
  } catch (err) {
    if (restricted.status) throw new CollectionError(restricted.status === 429 ? 'rate_limited' : 'access_blocked', `상세 응답 HTTP ${restricted.status}`);
    if (err.name !== 'TimeoutError') throw err;
    if (await iframe.count()) {
      const rendered = await (await iframe.elementHandle({ timeout: 1000 })).contentFrame();
      if (rendered && ACCESS_PATH.test(new URL(rendered.url()).pathname)) {
        throw new CollectionError('access_blocked', '상세 모집요강이 접근 확인 화면으로 이동했습니다.');
      }
    }
    const present = await page.locator(`${FRAME},${INTRO}`).count();
    return { ...await metadata(), issue: present
      ? { code: 'iframe_timeout', reason: '모집요강 iframe은 확인했지만 제한 시간 내 본문을 읽지 못했습니다.' }
      : { code: 'iframe_missing', reason: '상세 페이지에 지원하는 공고 본문 프레임이 없습니다.' } };
  }
  if (detailId(page.url()) !== item.id || !matchesFrame(await content.evaluate(n => n.ownerDocument.URL), item.id)) {
    throw new CollectionError('identity_mismatch', '목록, 상세 페이지, 모집요강 iframe의 공고 ID가 일치하지 않습니다.');
  }
  // The shell can mount before the iframe's visible template finishes layout.
  await frame.waitForFunction(selector => {
    const n = document.querySelector(selector);
    return n && (n.innerText.trim().length > 12 || n.querySelector('img[src]'));
  }, DETAIL, { timeout: 4000 })
    .catch(err => { if (err.name !== 'TimeoutError') throw err; });
  return { ...await metadata(), ...await content.evaluate(readBody) };
}

export async function collectJobkorea({ keyword, limit, executablePath, signal, sampleIds }, emit) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 10 || typeof keyword !== 'string' || keyword.length > 60) {
    throw new CollectionError('invalid_options', '건수는 1~10, 검색어는 최대 60자입니다.');
  }
  const listing = new URL(keyword ? '/Search/' : '/recruit/joblist', ORIGIN);
  if (keyword) listing.searchParams.set('stext', keyword);
  const browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: 'chrome' }), timeout: 12000 });
  const abort = () => { void browser.close().catch(() => {}); };
  signal?.addEventListener('abort', abort, { once: true });
  try {
    signal?.throwIfAborted();
    const context = await browser.newContext({ locale: 'ko-KR', acceptDownloads: false, serviceWorkers: 'block' });
    // Keep the renderer on the platform, without analytics or external navigation.
    await context.route('**/*', async route => {
      const request = route.request();
      const u = new URL(request.url());
      const firstParty = u.protocol === 'https:' && !u.port &&
        (u.hostname === 'jobkorea.co.kr' || u.hostname.endsWith('.jobkorea.co.kr'));
      if (!firstParty || (request.method() !== 'GET' && !positionRenderRequest(request, request.frame().url())) ||
          (request.isNavigationRequest() && u.origin !== ORIGIN)) await route.abort();
      else await route.continue();
    });
    const page = await context.newPage();
    const restricted = { status: 0 };
    page.on('response', response => {
      const u = new URL(response.url());
      const type = response.request().resourceType();
      if (ACCESS_CODES.has(response.status()) && u.origin === ORIGIN &&
          (['fetch', 'xhr'].includes(type) || (type === 'document' && /^(?:\/Recruit\/|\/Search\/)/i.test(u.pathname)))) {
        restricted.status = response.status();
      }
    });
    let links;
    if (sampleIds) {
      if (!Array.isArray(sampleIds) || sampleIds.length > limit || sampleIds.some(id => !/^[1-9][0-9]{0,11}$/.test(id))) {
        throw new CollectionError('invalid_options', '유효한 숫자 공고 ID 표본만 확인할 수 있습니다.');
      }
      links = sampleIds.map(id => `${ORIGIN}/Recruit/GI_Read/${id}`);
    } else {
      await open(page, listing.href);
      const anchors = page.locator('a[href*="/Recruit/GI_Read/" i]:visible');
      await anchors.first().waitFor({ timeout: 8500 }).catch(err => { if (err.name !== 'TimeoutError') throw err; });
      links = await anchors.evaluateAll(nodes => nodes.filter(n => n.innerText.trim()).map(n => n.href));
      if (restricted.status) throw new CollectionError(restricted.status === 429 ? 'rate_limited' : 'access_blocked', `목록 요청 HTTP ${restricted.status}`);
    }
    const candidates = new Map();
    for (const url of links) {
      const id = detailId(url);
      if (id && !candidates.has(id)) candidates.set(id, { id, url });
    }
    emit({ type: 'found', count: candidates.size });
    if (!candidates.size && !keyword) throw new CollectionError('extraction_failed', '공개 목록에서 상세 링크를 찾지 못했습니다.');
    for (const item of [...candidates.values()].slice(0, limit)) {
      await delay(2000, undefined, { signal });
      restricted.status = 0;
      emit({ type: 'attempt', id: item.id });
      try {
        const data = await extract(page, item, restricted);
        if (restricted.status) throw new CollectionError(restricted.status === 429 ? 'rate_limited' : 'access_blocked', `상세 응답 HTTP ${restricted.status}`);
        emit({ type: 'result', id: item.id, data });
      } catch (err) {
        signal?.throwIfAborted();
        const { code, reason } = errorInfo(err);
        emit({ type: 'issue', id: item.id, code, reason });
        if (['rate_limited', 'access_blocked'].includes(code)) break;
      }
    }
  } finally {
    signal?.removeEventListener('abort', abort);
    await browser.close();
  }
}

export function errorInfo(err) {
  if (err instanceof CollectionError) return { code: err.code, reason: err.message };
  if (err.name === 'TimeoutError') return { code: 'timeout', reason: '브라우저 응답 시간 한도를 넘었습니다.' };
  if (/net::ERR/.test(err.message)) return { code: 'network_failed', reason: '브라우저가 공개 사이트에 연결하지 못했습니다.' };
  return { code: 'worker_failed', reason: '브라우저 실행 또는 본문 처리를 완료하지 못했습니다.' };
}

async function collect() {
  const { values } = parseArgs({ options: { keyword: { type: 'string', default: '' }, limit: { type: 'string', default: '4' } } });
  const results = [];
  await collectJobkorea({ keyword: values.keyword, limit: Number(values.limit), signal: AbortSignal.timeout(330000) }, event => {
    if (event.type === 'result' && !event.data.issue) results.push({ id: event.id, ...event.data });
    if (event.type === 'issue' || (event.type === 'result' && event.data.issue)) {
      const issue = event.data?.issue || event;
      console.error(`잡코리아 ${event.id}: [${issue.code}] ${issue.reason}`);
    }
  });
  console.log(JSON.stringify(results));
  if (!results.length) process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  collect().catch(err => {
    console.error(`잡코리아 [${err.code || (err.name === 'TimeoutError' ? 'timeout' : 'network_failed')}] ${err.message.split('\n')[0]}`);
    process.exitCode = 1;
  });
}
