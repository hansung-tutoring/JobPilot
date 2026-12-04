import { NextRequest, NextResponse } from "next/server";

const allowed: Record<string, RegExp> = {
  GET: /^(workspace|profile\/preset|analyses\/[\da-f-]{36}|catalog(?:\/(?:[\da-f-]{36}|sync\/(?:saramin|jobkorea)))?)$/,
  PUT: /^profile$/,
  POST: /^(postings(?:\/(?:preview|sections))?|analyses(?:\/(?:from-url|documents))?|analyses\/[\da-f-]{36}\/retry|catalog\/(?:sync-alio|sync\/(?:saramin|jobkorea)|[\da-f-]{36}\/analyze))$/,
};

async function proxy(
  req: NextRequest,
  ctx: { params: Promise<{ path: string[] }> },
) {
  const path = (await ctx.params).path.join("/");
  const host = req.headers.get("host") ?? "";
  const origin = req.headers.get("origin");
  if (
    process.env.APP_ENV !== "local" ||
    !/^(localhost|127\.0\.0\.1)(:\d+)?$/.test(host) ||
    (origin && origin !== "http://" + host && origin !== "https://" + host)
  ) {
    return NextResponse.json(
      { detail: "로컬 환경에서만 접근할 수 있습니다." },
      { status: 403 },
    );
  }
  if (!allowed[req.method]?.test(path))
    return new Response(null, { status: 404 });
  let body = "";
  const maxBody = path === "analyses/documents" ? 23 * 1024 * 1024 : 180000;
  if (req.body) {
    const reader = req.body.getReader();
    const decoder = new TextDecoder();
    let size = 0;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBody) {
        await reader.cancel();
        return NextResponse.json(
          { detail: "입력 크기 한도를 넘었습니다." },
          { status: 413 },
        );
      }
      body += decoder.decode(value, { stream: true });
    }
    body += decoder.decode();
  }
  try {
    const response = await fetch(
      (process.env.API_ORIGIN || "http://127.0.0.1:8000") + "/" + path + req.nextUrl.search,
      {
        method: req.method,
        headers: { "Content-Type": "application/json" },
        body: body || undefined,
        cache: "no-store",
        signal: AbortSignal.timeout(path === "analyses/documents" || path === "analyses/from-url" ? 145000 : path.endsWith("/analyze") ? 75000
          : path === "postings/preview" ? 20000 : 9000),
      },
    );
    return new Response(response.body, {
      status: response.status,
      headers: {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json(
      { detail: "서버에 연결하지 못했습니다. 잠시 후 다시 시도하세요." },
      { status: 503 },
    );
  }
}
export { proxy as GET, proxy as PUT, proxy as POST };
