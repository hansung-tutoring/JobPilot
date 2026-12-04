"use client";
import { useEffect, useRef, useState } from "react";
import { Download, LoaderCircle } from "lucide-react";
import { api, errorText } from "./model";

export const koreanSources: Record<string, string> = { "사람인": "saramin", "잡코리아": "jobkorea" };
const counters = {
  found: "목록에서 발견", attempted: "상세 조회", inserted: "신규 저장", updated: "기존 갱신",
  unchanged: "변경 없음", body_ready: "본문 확보", incomplete: "기본정보·부분 확보",
  unsupported: "미지원 형식", failed: "실패", unattempted: "미시도",
};
const statusLabels = { queued: "수집 대기 중", running: "수집 중", complete: "수집 완료", partial: "부분 완료", failed: "수집 실패" };
const issueLabels: Record<string, string> = {
  image_only: "이미지형", embedded_content: "별도 프레임·첨부", document_required: "문서형",
  unsupported_template: "미지원 템플릿", role_unresolved: "모집분야 미분리", partial_body: "본문 일부만 확보",
  classification_partial: "본문 분류 일부 미확보", classification_unavailable: "본문 분류 미확보", body_not_found: "본문 영역 미확보",
  iframe_missing: "본문 프레임 미확보", iframe_timeout: "본문 프레임 대기 초과", ocr_partial: "OCR 일부 판독",
  ocr_review_required: "OCR 원본 확인 필요", body_truncated: "본문 길이 제한", image_unread: "본문 이미지 미판독",
  access_blocked: "접근 제한", rate_limited: "요청 제한", timeout: "시간 초과", network_failed: "네트워크 오류",
  metadata_unverified: "기본정보 미확인", worker_unavailable: "브라우저 작업자 미연결", size_limit: "크기 제한",
  identity_mismatch: "공고 ID 불일치", interrupted: "중단",
};

type Run = {
  id: string;
  status: keyof typeof statusLabels;
  keyword: string;
  detail_limit: number;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
  current_id: string | null;
  stats: Record<keyof typeof counters, number>;
  errors: { id: string | null; code: string; reason: string }[];
};
type Status = { run: Run | null };
const busy = (run: Run | null | undefined) => run?.status === "queued" || run?.status === "running";
const time = (value: string) => new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" });

export function KoreanSync({ name, source, onFinish }: {name: string; source: string; onFinish: () => void}) {
  const [run, setRun] = useState<Run | null>();
  const [keyword, setKeyword] = useState("");
  const [limit, setLimit] = useState("10");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const clicked = useRef(false);
  const generation = useRef(0);
  const tracked = useRef<string | null>(null);
  const lastFinished = useRef<string | null>(null);
  const url = `catalog/sync/${source}`;

  useEffect(() => {
    let live = true;
    let timer = 0;
    async function refresh() {
      const request = generation.current;
      try {
        const { run: next } = await api<Status>(url);
        if (!live || clicked.current || generation.current !== request) return;
        setRun(next);
        setError("");
        if (busy(next)) tracked.current = next!.id;
        if (next?.finished_at && tracked.current === next.id && lastFinished.current !== next.id) {
          lastFinished.current = next.id;
          onFinish();
        }
      } catch (err) {
        if (live) setError(errorText(err));
      } finally {
        if (live) timer = window.setTimeout(refresh, 1500);
      }
    }
    void refresh();
    return () => { live = false; window.clearTimeout(timer); };
  }, [url, onFinish]);

  async function start() {
    if (clicked.current || busy(run)) return;
    clicked.current = true;
    generation.current += 1;
    setSending(true);
    setError("");
    try {
      const { run: next } = await api<Status>(url, "POST", { keyword, limit: Number(limit) });
      tracked.current = next?.id ?? null;
      setRun(next);
    } catch (err) {
      setError(errorText(err));
    } finally {
      clicked.current = false;
      setSending(false);
    }
  }

  return <section className="korean-sync" aria-labelledby="external-collector-heading">
    <h2 id="external-collector-heading">{name}에서 공고 가져오기</h2>
    <form className="catalog-filterbar" onSubmit={(event) => { event.preventDefault(); void start(); }}>
      <label>플랫폼 수집 검색어 <input maxLength={60} value={keyword} onChange={e => setKeyword(e.target.value)}
        placeholder="비우면 공개 목록" disabled={sending || busy(run)} /></label>
      <label>상세 조회 최대 건수 <input type="number" min={1} max={10} step={1} required value={limit}
        onChange={e => setLimit(e.target.value)} disabled={sending || busy(run)} /></label>
      <button className="primary" type="submit" disabled={sending || busy(run) || run === undefined}>
        {sending || busy(run) ? <LoaderCircle size={16} className="spin" /> : <Download size={16} />} 공고 가져오기
      </button>
    </form>
    {error && <p role="alert">{error}</p>}
    <div role="status" aria-label="공고 수집 상태" className="korean-status">
      {run ? <>
        <strong>{statusLabels[run.status]}</strong>
        <span> 마지막 실행: <time dateTime={run.started_at ?? run.requested_at}>{time(run.started_at ?? run.requested_at)}</time></span>
        <span>{run.keyword || "공개 목록"} · 상세 최대 {run.detail_limit}건</span>
        {busy(run) && <span>상세 조회 {run.stats.attempted}건{run.current_id ? ` · 공고 ${run.current_id}` : ""}</span>}
        {run.finished_at && run.stats.found === 0 && run.status === "complete" && <span>검색 결과 없음</span>}
      </> : <span>{run === undefined ? "최근 수집을 확인하는 중…" : "수집 실행 기록 없음"}</span>}
    </div>
    {run && <dl className="korean-counters">
      {Object.entries(counters).map(([key, label]) => <div key={key}>
        <dt>{label}</dt><dd>{run.stats[key as keyof typeof counters]}건</dd>
      </div>)}
    </dl>}
    {!!run?.errors.length && <details>
      <summary>미지원·실패 및 자료 부족 사유 ({run.errors.length}건)</summary>
      <ul>{run.errors.map((entry, i) => <li key={i}>{entry.id && `${entry.id} · `}
        <strong>{issueLabels[entry.code] ?? "수집 확인 필요"}</strong> · {entry.reason}</li>)}</ul>
    </details>}
  </section>;
}
