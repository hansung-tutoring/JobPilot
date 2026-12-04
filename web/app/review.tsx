"use client";
import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  ChevronRight,
  CircleAlert,
  FileSearch,
  ListChecks,
  LoaderCircle,
  RotateCw,
  X,
} from "lucide-react";
import { Heading } from "./heading";
import { DecisionReport } from "./decision-report";
import { MaterialsPanel } from "./materials";
import {
  Analysis,
  api,
  Condition,
  errorText,
  Evidence,
  methodNames,
  sectionValue,
} from "./model";

const nameField: Record<string, string> = {
  학력: "학교명",
  경력: "회사명",
  자격증: "자격증명",
  기술스택: "기술·도구명",
  프로젝트: "프로젝트명",
};
function Quotes({ row, data }: { row: Evidence; data: Analysis }) {
  return (
    <div className="quotes">
      <h3>
        공고 근거 <small>원문 {row.line}행</small>
      </h3>
      <blockquote>{row.quote}</blockquote>
      <h3>프로필 근거</h3>
      {row.evidence.length ? (
        row.evidence.map((r, i) => {
          const item = data.profile.find((p) => p.id === r.item_id);
          return (
            <div key={i}>
              <small>
                {[
                  item?.category,
                  item?.fields[nameField[item.category]],
                  r.field,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
              <blockquote>{r.quote}</blockquote>
              <small className="refid">항목 {r.item_id}</small>
            </div>
          );
        })
      ) : (
        <p>관련성을 확인할 프로필 근거가 없습니다.</p>
      )}
    </div>
  );
}
function EvidenceDialog({
  row,
  data,
  close,
}: {
  row: Condition;
  data: Analysis;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
      aria-labelledby="evidence-title"
    >
      <div className="drawer">
        <div className="sectionhead">
          <h2 id="evidence-title">
            <BookOpen size={19} />
            조건별 근거
          </h2>
          <button
            className="icon"
            aria-label="닫기"
            title="닫기"
            onClick={close}
          >
            <X />
          </button>
        </div>
        <small>
          {row.id} · {row.kind}
        </small>
        <h2>{row.description}</h2>
        <Verdict value={row.verdict} />
        <Quotes row={row} data={data} />
        <h3>판단 이유</h3>
        <p>{row.reason}</p>
        {row.follow_up && (
          <>
            <h3>추가 확인</h3>
            <p>{row.follow_up}</p>
          </>
        )}
      </div>
    </dialog>
  );
}
function Verdict({ value }: { value: string }) {
  return (
    <em
      className={
        "badge " +
        (value === "충족" ? "done" : value === "미충족" ? "failed" : "unknown")
      }
    >
      {value === "충족" ? <Check size={13} /> : <CircleAlert size={13} />}{" "}
      {value}
    </em>
  );
}
export function Review({
  id,
  refresh,
  openMaterials,
}: {
  id: string;
  refresh: () => Promise<void>;
  openMaterials?: boolean;
}) {
  const [data, setData] = useState<Analysis | null>(null),
    [err, setErr] = useState(""),
    [cycle, setCycle] = useState(0),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true,
      timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        const a = await api<Analysis>("analyses/" + id);
        if (!alive) return;
        setData(a);
        setErr("");
        if (a.status === "queued" || a.status === "running")
          timer = setTimeout(read, 700);
        else refresh().catch(() => {});
      } catch (e) {
        if (alive) setErr(errorText(e));
      }
    }
    read();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [id, cycle, refresh]);
  async function retry() {
    setBusy(true);
    try {
      await api("analyses/" + id + "/retry", "POST");
      setCycle((v) => v + 1);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const r = data?.result;
  useEffect(() => {
    if (openMaterials && r?.version === 3) document.getElementById("analysis-materials")?.scrollIntoView();
  }, [openMaterials, r?.version]);
  return (
    <div className="review-page">
      <a className="back" href="#history">
        <ArrowLeft size={14} />
        분석 기록
      </a>
      <Heading
        title={sectionValue(r?.document, "직무명") || data?.body.split("\n")[0] || "분석 결과"}
        sub={r ? sectionValue(r.document, "회사") || (r.version === 3 ? "회사 정보 미확보" : undefined) : undefined}
      />
      {err && (
        <div className="notice" role="alert">
          {err}{" "}
          <button onClick={() => setCycle((v) => v + 1)}>다시 조회</button>
        </div>
      )}
      {data?.reanalysis_needed && <p className="notice">
        공고가 갱신되어 재분석이 필요합니다. 아래는 분석 당시 자료입니다. {data.catalog_id && <a href={"#catalog/" + data.catalog_id}>최신 공고로 이동</a>}
      </p>}
      {data && (
        <div className="metaline">
          <span className="badge">{data.platform}</span>
          {r?.document && (
            <>
              <span className={"badge " + (r.document.partial ? "unknown" : data.method === "url" ? "done" : "neutral")}>
                {r.document.partial ? "부분 수집" : data.method === "url" || !!data.materials?.files.length ? "수집 완료" : "직접 입력"}
              </span>
              <small>마감: {data.materials?.conflicts.some((c) => c.field === "마감") ? "판단 보류" : sectionValue(r.document, "마감") || (r.document.sections.find((s) => s.name === "마감")?.state === "원문 미기재" ? "원문 미기재" : "미확보")}</small>
              {!!data.materials?.files.length && <span className="badge neutral">
                {data.materials.url_status !== "미확보" ? "문서 보완"
                  : data.materials.files.every((file) => file.format === "pdf") ? "PDF 기반" : "파일 기반"}
              </span>}
              {sectionValue(r.document, "접수상태") === "마감" && <span className="badge neutral">접수 마감</span>}
            </>
          )}
          <span className="badge">
            {r?.verification_only ? "모의 AI 응답 · 외부 호출 없음" : data.mode === "example"
              ? "로컬 규칙 기반 결과"
              : "실제 AI 분석" + (data.model?.startsWith("gemini-") ? " · Google Gemini" : data.model?.startsWith("gpt-") ? " · OpenAI (과거 결과)" : "")
                + (data.model ? " · " + data.model : "")}
          </span>
          {data.created_at && <small>분석 요청 <time dateTime={data.created_at}>
            {new Date(data.created_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}</time></small>}
          {data.materials?.role && <small>모집분야: {data.materials.role}</small>}
          {(data.source_manual || r?.version !== 3) && (
            <small>{data.source_manual ? "원문 링크 · 사용자 직접 입력" : methodNames[data.method]}</small>
          )}
        </div>
      )}
      {data?.profile_changed && <p role="status" className="notice">
        저장된 프로필이 바뀌었어요. 이 결과는 당시 근거를 보존합니다. 최신 프로필로 비교하려면 재분석하세요.
      </p>}
      {data && <div className="review-header-actions">
          {data.source_url && (
            <a
              className="secondary"
              target="_blank"
              rel="noopener noreferrer"
              href={data.source_url}
            >
              공고 원문 열기
            </a>
          )}
          <a className="secondary" href={data.catalog_id ? "#catalog/" + data.catalog_id : "#posting"}>재분석 <ArrowRight size={16} /></a>
      </div>}
      {(!data || data.status === "queued" || data.status === "running") &&
        !err && (
          <div className="empty frame" role="status">
            <LoaderCircle className="spin" />
            <strong>{data ? (data.status === "queued" ? "분석 대기 중" : "분석 중") : "분석 결과 확인 중"}</strong>
            <p>진행 상태는 분석 기록에 저장됩니다.</p>
          </div>
        )}
      {data?.status === "failed" && (
        <div className="empty frame">
          <CircleAlert />
          <h2>분석을 완료하지 못했습니다</h2>
          <p>{data.error?.includes("posting_coverage_mismatch") || data.error?.includes("missing_or_extra_posting_ids")
            ? "AI가 평가 대상 조건을 빠뜨리거나 다른 항목을 반환해 결과를 저장하지 않았어요. 공고 자료에 빠진 내용이나 중복이 없는지 확인하세요."
            : data.error?.replace(/\s*\(stage=[^)]*\)$/, "")}</p>
          {data.error?.includes("(stage=") && <details>
            <summary>진단 정보</summary><code>{data.error.match(/\(stage=[^)]*\)/)?.[0]}</code>
          </details>}
          {data.attempts < 3 && !data.error?.includes("posting_coverage_mismatch") && !data.error?.includes("missing_or_extra_posting_ids") && (
            <button className="primary" disabled={busy} onClick={retry}>
              <RotateCw size={15} />
              다시 시도 ({data.attempts}/3)
            </button>
          )}
          <a href={data.catalog_id ? `#catalog/${data.catalog_id}/supplement` : "#posting"}>
            {data.catalog_id ? "이 공고 자료 보완" : "공고 다시 입력"} <ArrowRight size={14} />
          </a>
        </div>
      )}
      {data && r?.version === 3 && <>
        <DecisionReport data={data} />
        <MaterialsPanel data={data} />
      </>}
      {data && r && r.version !== 3 && (
        <>
          <p className="notice">
            이전 분석 기준으로 저장된 기록입니다. 최신 보고서는 공고 본문을
            확인한 뒤 새로 분석하세요.
          </p>
          <section className="resultsummary">
            <span>
              <ListChecks size={17} />
              지원자격 요약
            </span>
            <h2>{r.summary}</h2>
            <div className="counts">
              {Object.entries(r.counts).map(([k, v]) => (
                <span key={k}>
                  <Verdict value={k} />
                  <b>{v}건</b>
                </span>
              ))}
            </div>
          </section>
          <div className="sectionhead">
            <h2>조건별 판정</h2>
            <small>전체 {r.conditions.length}건</small>
          </div>
          <div className="conditionlist">
            {r.conditions.map((c) => (
              <article key={c.id}>
                <small>
                  {c.id} · {c.kind}
                </small>
                <b>{c.description}</b>
                <Verdict value={c.verdict} />
                <Quotes row={c} data={data} />
                <p>{c.reason}</p>
              </article>
            ))}
            {!r.conditions.length && (
              <p>공고에서 판정할 조건을 파악하지 못했습니다.</p>
            )}
          </div>
          <div className="sectionhead">
            <h2>직무 연관성</h2>
          </div>
          {r.relevance.length ? (
            r.relevance.map((row, i) => (
              <section key={i}>
                <h3>
                  <FileSearch size={17} />
                  <b>{row.kind}</b>
                  {row.description}
                </h3>
                <Quotes row={row} data={data} />
              </section>
            ))
          ) : (
            <p>연결되는 업무나 역량을 확인할 근거가 부족합니다.</p>
          )}
          <section>
            <h2>분석 당시 공고 원문</h2>
            <pre>{data.body}</pre>
          </section>
        </>
      )}
    </div>
  );
}
