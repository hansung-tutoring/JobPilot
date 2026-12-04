"use client";

import { useId, useState } from "react";
import { FilePlus2, LoaderCircle } from "lucide-react";
import { Analysis, api, errorText, go, Origin } from "./model";

export type DocumentResult = { id: string } | { id: null; confirmation: string };

export function validFiles(files: File[]) {
  if (files.length > 2 || files.some((file) => file.size === 0 || file.size > 8 * 1024 * 1024))
    throw new Error("PDF·PNG·JPG를 한 번에 2개, 각 8 MiB까지 선택할 수 있습니다.");
  if (files.some(file => !/\.(pdf|png|jpe?g)$/i.test(file.name)))
    throw new Error("PDF·PNG·JPG 파일만 추가할 수 있습니다.");
}

export async function encodeFiles(files: File[]) {
  validFiles(files);
  return await Promise.all(files.map((file) => new Promise<{ name: string; content: string }>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("선택한 파일을 읽지 못했습니다."));
    reader.onload = () => resolve({ name: file.name, content: String(reader.result).split(",", 2)[1] });
    reader.readAsDataURL(file);
  })));
}

export function DocumentPicker({ onChange, disabled }: { onChange: (files: File[]) => void; disabled: boolean }) {
  const id = useId();
  return <div className="document-picker">
    <label htmlFor={id}><FilePlus2 size={16} /> 공고문·직무기술서 추가</label>
    <input id={id} type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
      multiple disabled={disabled} onChange={(event) => onChange(Array.from(event.target.files ?? []))} />
  </div>;
}

export function SourceLocation({ origin }: { origin: Origin }) {
  const label = origin.page === null ? origin.name + " " + origin.line + "행"
    : origin.name + " · " + origin.page + "쪽 · " + origin.line + "행" + (origin.ocr ? " · OCR" : "");
  return origin.url && (origin.page !== null || ["원본 이미지 대조 텍스트", "사용자 확인 텍스트"].includes(origin.name)) ? <a target="_blank" rel="noopener noreferrer"
    href={origin.ocr || origin.page === null ? origin.url : origin.url + "#page=" + origin.page}
    title={origin.image_region?.join(", ")}>{label}</a> : <span>{label}</span>;
}

function pageRanges(numbers: number[]) {
  const ranges: [number, number][] = [];
  for (const n of numbers) {
    const last = ranges.at(-1);
    if (last?.[1] === n - 1) last[1] = n;
    else ranges.push([n, n]);
  }
  return ranges.map(([a, b]) => a === b ? String(a) : a + "–" + b).join(", ");
}

export function MaterialsPanel({ data }: { data: Analysis }) {
  const [files, setFiles] = useState<File[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState("");
  const meta = data.materials;
  const filesRead = meta?.files ?? [];
  const changes = data.changes;

  async function submit(role?: string, accept = false) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<DocumentResult>("analyses/documents", "POST", {
        parent_id: data.id, role, confirm_unverified: accept,
        documents: role ? [] : await encodeFiles(files),
        text: role ? undefined : text.trim() || undefined,
      });
      if (result.id === null) setConfirm(result.confirmation);
      else if (result.id === data.id) {
        setConfirm("");
        setError("이미 반영된 자료입니다. 기존 결과를 유지했습니다.");
      } else go("review/" + result.id);
    } catch (problem) {
      setConfirm("");
      setError(errorText(problem));
    } finally {
      setBusy(false);
    }
  }

  const countStatus = (kind: string) => {
    const docs = filesRead.filter((file) => file.kind === kind);
    if (!docs.length) return "미확보";
    if (docs.some((file) => file.limit_reason || file.pages.some((p) => !p.complete || !p.read))) return "부분 판독";
    return docs.some((file) => meta?.unclassified.includes(file.name)) ? "읽음 · 분석 항목 미분류" : "확보";
  };
  const ocr = filesRead.flatMap((file) => file.pages.filter((page) => page.method === "ocr"));
  return <section id="analysis-materials" className="materials review-section" aria-label="분석 자료">
    <div className="sectionhead"><h2>이번 판단에 사용한 자료</h2>
      {data.catalog_id && <a href={"#catalog/" + data.catalog_id}>공고 상세</a>}
      {data.parent_id && <a href={"#review/" + data.parent_id}>이전 버전</a>}
    </div>
    {data.source_url && <p><a href={data.source_url} target="_blank" rel="noreferrer">{data.source_url}</a></p>}
    <p>{data.profile.length ? `당시 프로필 사본 · ${data.profile.length}개 항목` : "비교에 사용된 프로필 항목 없음"}
      {data.profile_saved_at ? ` · 프로필 저장: ${new Date(data.profile_saved_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}`
        : data.profile.length ? " · 이 기록에는 프로필 저장 시각이 없습니다." : ""}</p>
    <div className="material-status">
      <span><b>URL 본문</b> {meta?.url_status ?? (data.method === "url" ? "수집됨" : "미확보")}</span>
      <span><b>공고문 PDF·이미지</b> {countStatus("공고문")}</span>
      <span><b>직무기술서</b> {countStatus("직무기술서")}</span>
      <span><b>이미지 OCR</b> {ocr.length ? ocr.every((page) => page.complete) ? "판독" : "부분 판독" : "사용 안 함"}</span>
    </div>
    {meta?.coverage && <p>
      <strong>최종 분석 자료</strong>{" · "}
      주요업무 {meta.coverage.duties ? "확보" : "미확보"} · 필수 지원자격 {meta.coverage.qualifications ? "확보" : "미확보"}
      {meta.coverage.incomplete ? " · 일부 자료 미확보" : ""}
    </p>}
    {meta?.coverage?.incomplete && <p>빠진 자료에 있는 업무나 필수조건은 판단에 포함되지 않았습니다.</p>}
    {!!meta?.roles.length && meta.roles.length > 1 && <label className="role-picker">모집분야
      <select value={meta.role ?? ""} disabled={busy} onChange={(event) => void submit(event.target.value)}>
        <option value="" disabled>지원할 모집분야 선택</option>
        {meta.roles.map((role) => <option key={role}>{role}</option>)}
      </select>
    </label>}
    {meta?.role_required && <p className="notice">공통조건만 표시됩니다. 모집분야를 선택하면 해당 분야 조건과 업무를 비교합니다.</p>}
    {meta?.role_unresolved && <p className="notice">직군이 확인되지 않은 업무와 자격요건은 판정에서 제외했습니다. 모집분야가 표시된 공고문으로 확인해 주세요.</p>}
    {meta?.conflicts.map((conflict, index) => <div key={index} className="notice">
      <strong>{conflict.field} 판단 보류 · 자료 간 불일치</strong>
      <ul>{conflict.values.map((value, i) => <li key={i}>{value.quote} · <SourceLocation origin={value.origin} /></li>)}</ul>
    </div>)}
    {changes && <section className="revision-changes">
      <h3>이전 버전과 달라진 내용</h3>
      {!!changes.sources_added?.length && <p>추가 자료: {changes.sources_added.join(", ")}</p>}
      <p>추가 근거 {changes.added.length}건 · 변경 판정 {changes.changed.length}건 · 제외 {changes.removed.length}건</p>
      {changes.match_before !== changes.match_after && <p>업무 매칭: {changes.match_before === null ? "산출 보류" : changes.match_before + "%"} → {changes.match_after === null ? "산출 보류" : changes.match_after + "%"}</p>}
      <ul>{changes.added.map((item, i) => <li key={"a" + i}>추가 · {item}</li>)}
        {changes.removed.map((item, i) => <li key={"r" + i}>제외 · {item}</li>)}
        {changes.changed.map((item, i) => <li key={"c" + i}>{item.before} → {item.after} · {item.quote}</li>)}</ul>
    </section>}
    <section>
      <h3>자료별 판독 상태</h3>
      {filesRead.length > 0 && <ul>{filesRead.map((file, i) => <li key={i}>
        {file.name} · {file.pages.filter((p) => p.read).length}/{file.page_total ?? file.pages.length}쪽
        {file.confirmed ? " · 동일 공고 사용자 확인" : ""}
        {file.review_only && " · 원본 확인용, 판정 제외"}
        {file.url && <> · <a href={file.url} target="_blank" rel="noopener noreferrer">{file.review_only ? "원본 이미지" : "공식 첨부"}</a></>}
        {file.pages.filter((p) => !p.read || !p.complete).map((p) => <small key={p.number}> · {p.number}쪽 {p.read ? "일부 판독" : "판독 실패"}</small>)}
        {file.pages.some((p) => p.read) && <small> · 판독: {pageRanges(file.pages.filter((p) => p.read).map((p) => p.number))}쪽</small>}
        {(file.page_total ?? 0) > file.pages.length && <small>
          {" · 미처리: "}{file.pages.length + 1}–{file.page_total}쪽{file.limit_reason ? " (" + file.limit_reason + ")" : ""}
        </small>}
      </li>)}</ul>}
      {meta?.issues.map((issue, i) => <p key={i}>{issue.name} · {issue.status}: {issue.reason}</p>)}
      {!!meta?.omitted_sections?.length && <p>최종 분석 글자 수 제한으로 일부 미반영: {meta.omitted_sections.join(", ")}</p>}
      {meta?.unclassified.map((name) => <p key={name}>{name} · 판정에 사용할 섹션을 식별하지 못했습니다.</p>)}
    </section>
    <section id="supplement-analysis">
      <h2>추가 자료로 다시 분석</h2>
      <p>새 분석 버전을 생성하며 기존 결과와 당시 프로필을 보존합니다.</p>
      <DocumentPicker disabled={busy} onChange={(next) => { setFiles(next); setConfirm(""); setError(""); }} />
      <label className="catalog-field">보완할 공고 텍스트
        <textarea rows={4} disabled={busy} maxLength={20000} value={text}
          placeholder="주요업무, 자격요건 등 빠진 섹션을 붙여넣으세요."
          onChange={(event) => { setText(event.target.value); setConfirm(""); setError(""); }} />
      </label>
      {data.mode === "llm" && <small>보완 분석을 실행하면 새 문서에서 추출한 텍스트와 저장된 프로필 근거를 외부 AI에 전송합니다.</small>}
      {confirm && <p className="notice" role="status">{confirm}</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      <button className="secondary" disabled={(!files.length && !text.trim()) || busy} onClick={() => void submit(undefined, !!confirm)}>
        {busy ? <><LoaderCircle size={16} className="spin" /> 자료 확인 중…</> : confirm ? "같은 공고로 확인하고 보완" : files.length && !text.trim() ? "선택한 문서로 보완" : "추가 자료로 보완"}
      </button>
    </section>
  </section>;
}
