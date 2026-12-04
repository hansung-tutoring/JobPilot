import { createServer } from 'node:http';
import { collectJobkorea, errorInfo } from './collect-jobkorea.mjs';

let running = false;
const server = createServer(async (req, res) => {
  if (req.method !== 'POST' || req.url !== '/collect') { res.writeHead(404).end(); return; }
  if (running) { res.writeHead(409).end(); return; }
  running = true;
  const abort = new AbortController();
  const signal = AbortSignal.any([abort.signal, AbortSignal.timeout(330000)]);
  res.once('close', () => abort.abort());
  try {
    let raw = '';
    req.setEncoding('utf8');
    for await (const chunk of req) {
      raw += chunk;
      if (raw.length > 1024) { res.writeHead(413).end(); return; }
    }
    let options;
    try { options = JSON.parse(raw); } catch { res.writeHead(400).end(); return; }
    if (!options || typeof options.keyword !== 'string' || options.keyword.length > 60 ||
        !Number.isInteger(options.limit) || options.limit < 1 || options.limit > 10 ||
        (options.detailId !== undefined && (options.limit !== 1 || options.keyword !== '' ||
         typeof options.detailId !== 'string' || !/^[1-9][0-9]{0,11}$/.test(options.detailId)))) {
      res.writeHead(400).end(); return;
    }
    res.writeHead(200, { 'Content-Type': 'application/x-ndjson' });
    res.flushHeaders();
    const emit = event => { if (!res.destroyed) res.write(JSON.stringify(event) + '\n'); };
    try {
      await collectJobkorea({ keyword: options.keyword, limit: options.limit, executablePath: '/usr/bin/chromium', signal,
        sampleIds: options.detailId ? [options.detailId] : undefined }, emit);
    } catch (err) {
      emit({ type: 'issue', ...(signal.reason?.name === 'TimeoutError' ? errorInfo(signal.reason) : errorInfo(err)) });
    }
    emit({ type: 'end' });
    res.end();
  } catch {
    res.destroy();
  } finally {
    running = false;
  }
});
server.requestTimeout = 10000;
server.listen(8091, '0.0.0.0');
