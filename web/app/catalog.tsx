"use client";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, ArrowUpRight, BriefcaseBusiness, ChevronRight, LoaderCircle, MapPin, RefreshCw, Search } from "lucide-react";
import { Heading } from "./heading";
import { DocumentPicker, encodeFiles, validFiles } from "./materials";
import { KoreanSync, koreanSources } from "./korean-sync";
import { api, Coverage, errorText, go, Mode, PostingDocument, Workspace } from "./model";

type Listing = {
  id: string;
  title: string;
  platform: string;
  company: string;
  occupation: string | null;
  location: string | null;
  deadline: string | null;
  employment: string | null;
  source_url: string;
  external_url: string | null;
  synced_at: string;
  active: boolean;
  materials: string;
};
type Results = {
  items: Listing[];
  platforms: { name: string; count: number; restriction: string | null;
    check?: { listing: string; detail: string; policy: string; access: string; status: string } | null }[];
  total: number;
  filters: {locations: string[] | null; employment: string[] | null};
  analysis_counts: Record<Mode, number>;
  alio_sync: {started_at: string; finished_at: string | null; status: string;
    pages: number; saved: number; succeeded: number; failed: number;
    errors: {reason: string}[]} | null;
};
type Detail = Listing & {
  supplement?: Supplement;
  document: PostingDocument;
  attachments: { name: string; url: string }[];
  latest_analysis: string | null;
  accepting: boolean;
  can_analyze_body: boolean;
  captured_documents?: {id: string; name: string; url: string; review_only: boolean;
    pages: {text: string; number: number | null}[]}[];
  latest_materials?: {mode: Mode; coverage: Coverage | null} | null;
  collection_issue?: {code: string; reason: string} | null;
  source_coverage?: {preferred: "found" | "not_listed" | "unknown";
    raw_text?: boolean; html_text?: boolean; duties?: boolean; qualifications?: boolean; needs_material?: boolean} | null;
  reanalysis_needed?: boolean;
};
type Supplement = {text: string; material_url: string; roles: string[]; role: string | null;
  role_required: boolean; role_unresolved: boolean; counts: Record<string, number>;
  sections: PostingDocument["sections"]; files: {name: string; pages: number; partial: boolean}[];
  scopes?: {role: string; ready: boolean; sections: PostingDocument["sections"]}[]};

export function Catalog() {
  const [platform, setPlatform] = useState("");
  const [page, setPage] = useState(1);
  const [results, setResults] = useState<Results>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [draftQuery, setDraftQuery] = useState("");
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("");
  const [employment, setEmployment] = useState("");
  const [ongoing, setOngoing] = useState(true);
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState<{previous: string | null; at: number} | null>(null);
  const [syncError, setSyncError] = useState("");
  useEffect(() => {
    const selected = sessionStorage.getItem("catalog-korean-platform") ?? "";
    if (koreanSources[selected]) setPlatform(selected);
  }, []);
  const refreshCollected = useCallback(() => {
    setPage(1);
    setRevision(n => n + 1);
  }, []);
  useEffect(() => {
    let current = true;
    const params = new URLSearchParams({page: String(page), q: query, location, employment, ongoing: String(ongoing)});
    if (platform) params.set("platform", platform);
    api<Results>("catalog?" + params.toString()).then((data) => {
      if (current) {
        setResults(data);
        setError("");
      }
    }).catch((e) => {
      if (current) setError(errorText(e));
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [platform, page, query, location, employment, ongoing, revision]);
  const sync = results?.alio_sync;
  const running = sync?.status === "running";
  useEffect(() => {
    if (pending && sync?.finished_at && !running && sync.finished_at !== pending.previous) {
      setPending(null);
      return;
    }
    if (!pending && (!running || platform !== "잡알리오")) return;
    const timer = window.setInterval(() => {
      if (pending && Date.now() - pending.at > 15 * 60 * 1000) {
        setPending(null);
        setSyncError("동기화 상태를 새로고침해 확인하세요.");
      }
      setRevision((n) => n + 1);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [pending, platform, running, sync?.finished_at]);
  async function syncAlio() {
    if (pending || running) return;
    setSyncError("");
    setPending({previous: sync?.finished_at ?? null, at: Date.now()});
    try {
      await api("catalog/sync-alio", "POST", {});
      setRevision((n) => n + 1);
    } catch (e) {
      setPending(null);
      setSyncError(errorText(e));
    }
  }
  const change = (nextPlatform: string, nextPage: number) => {
    if (nextPlatform === platform && nextPage === page) return;
    setLoading(true);
    setError("");
    if (nextPlatform !== platform) {
      setLocation("");
      setEmployment("");
      if (koreanSources[nextPlatform]) sessionStorage.setItem("catalog-korean-platform", nextPlatform);
      else sessionStorage.removeItem("catalog-korean-platform");
    }
    setPlatform(nextPlatform);
    setPage(nextPage);
  };
  const source = results?.platforms.find((p) => p.name === platform);
  return <>
    <Heading title="채용공고" sub="국내 근무" />
    <div className="catalog-toolbar">
      <div className="catalog-filters" role="group" aria-label="채용공고 출처">
        {[{name: "", count: results?.platforms.reduce((sum, p) => sum + p.count, 0)}, ...(results?.platforms ?? [])]
          .map((entry) => <button key={entry.name} aria-pressed={platform === entry.name} className="secondary"
            onClick={() => change(entry.name, 1)}>{entry.name || "전체"}
            {"restriction" in entry && entry.restriction ? <small>미연동</small> : entry.count !== undefined && <small>{entry.count}</small>}</button>)}
      </div>
      <a className="secondary" href="#posting">URL로 분석 <ArrowUpRight size={16} /></a>
    </div>
    {koreanSources[platform] && <KoreanSync key={platform} name={platform} source={koreanSources[platform]} onFinish={refreshCollected} />}
    <form className="catalog-filterbar" onSubmit={(e) => { e.preventDefault(); setError(""); setPage(1); setQuery(draftQuery); }}>
      <label>저장된 공고 검색{" "}<input value={draftQuery} maxLength={100} placeholder="제목·기관·직무" onChange={(e) => setDraftQuery(e.target.value)} /></label>
      <button className="secondary" type="submit"><Search size={16} /> 검색</button>
      <label>지역{" "}<select aria-label="지역" value={location} onChange={(e) => {setLocation(e.target.value); setPage(1); setError("");}}>
        <option value="">전체 지역</option>
        {results?.filters.locations?.map((item) => <option key={item}>{item}</option>)}
      </select></label>
      <label>고용형태{" "}<select aria-label="고용형태" value={employment} onChange={(e) => {setEmployment(e.target.value); setPage(1); setError("");}}>
        <option value="">전체 고용형태</option>
        {results?.filters.employment?.map((item) => <option key={item}>{item}</option>)}
      </select></label>
      <label className="catalog-ongoing"><input type="checkbox" checked={ongoing} onChange={(e) => {setOngoing(e.target.checked); setPage(1); setError("");}} /> 진행 중만</label>
    </form>
    {platform === "잡알리오" && <div className="catalog-toolbar">
      <button className="secondary" type="button" disabled={!!pending || running} onClick={() => void syncAlio()}>
        <RefreshCw size={16} className={pending || running ? "spin" : undefined} /> 잡알리오 동기화
      </button>
      <div role="status">{pending || running ? "동기화 중…" : sync ? <>
        마지막 동기화: {new Date(sync.finished_at ?? sync.started_at).toLocaleString("ko-KR")} · {sync.pages}페이지 ·
        상세 성공 {sync.succeeded}건 · 실패 {sync.failed}건 · 저장 {sync.saved}건
        {!!sync.errors.length && <details><summary>실패 이유</summary><ul>{sync.errors.map((e, i) => <li key={i}>{e.reason}</li>)}</ul></details>}
      </> : "동기화 기록 없음"}</div>
      {syncError && <p role="alert">{syncError}</p>}
    </div>}
    {!!results && !source?.restriction && <p className="muted">분석 완료 공고 · 로컬 규칙 {results.analysis_counts.example}건 · 실제 AI {results.analysis_counts.llm}건</p>}
    {loading ? <p role="status">수집된 공고를 불러오는 중…</p> : error ? <p className="notice" role="alert">{error}</p>
      : !results?.items.length ? <div className="notice">
        {source?.check && <><strong>{source.check.status}</strong><p>{source.check.access}</p></>}
        <p>{source?.restriction || "아직 수집된 공개 공고가 없습니다."}</p>
        {source?.check && <div className="catalog-toolbar">
          <a href={source.check.listing} target="_blank" rel="noreferrer">플랫폼 목록 <ArrowUpRight size={15} /></a>
          <a href={source.check.detail} target="_blank" rel="noreferrer">확인 대상 공고 <ArrowUpRight size={15} /></a>
          <a href={source.check.policy} target="_blank" rel="noreferrer">이용·연동 조건 <ArrowUpRight size={15} /></a>
        </div>}
      </div>
      : <div className="catalog-list">
        {results.items.map((job) => <a className="catalog-row" key={job.id} href={"#catalog/" + job.id}>
          <div><small>{job.company} · {job.platform}</small><strong>{job.title}</strong></div>
          <div className="catalog-meta"><span><BriefcaseBusiness size={15} />{[job.occupation, job.employment].filter(Boolean).join(" · ") || "직무 미확보"}</span>
            <span><MapPin size={15} />{job.location || "지역 미확보"}</span></div>
          <div><span className={"badge " + (job.materials === "본문 확보" ? "done" : "unknown")}>{job.materials}</span>
            <small>{job.deadline ? "마감 " + job.deadline : "마감 미확보"}</small></div>
          <ChevronRight size={17} aria-hidden="true" />
        </a>)}
      </div>}
    {!loading && !error && !!results && results.total > 24 && <div className="catalog-pages">
      <button className="secondary" disabled={page === 1} onClick={() => change(platform, page - 1)} aria-label="이전 페이지"><ArrowLeft size={16} /></button>
      <span>{page} / {Math.ceil(results.total / 24)}</span>
      <button className="secondary" disabled={page * 24 >= results.total} onClick={() => change(platform, page + 1)} aria-label="다음 페이지"><ArrowRight size={16} /></button>
    </div>}
  </>;
}

export function CatalogDetail({ id, workspace, openSupplement }: { id: string; workspace: Workspace; openSupplement?: boolean }) {
  const [job, setJob] = useState<Detail>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selectedMode, setMode] = useState<Mode | null>(null);
  const mode = selectedMode ?? (workspace.llm_enabled && workspace.items.length ? "llm" : "example");
  const [choices, setChoices] = useState<string[]>([]);
  const [role, setRole] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [supplementText, setSupplementText] = useState("");
  const [ocrId, setOcrId] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [supplementUrl, setSupplementUrl] = useState("");
  const [draft, setDraft] = useState<Supplement>();
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    let current = true;
    api<Detail>("catalog/" + id).then((data) => { if (current) {
      setJob(data);
      if (data.supplement) {
        setDraft(data.supplement);
        setSupplementText(data.supplement.text);
        setSupplementUrl(data.supplement.material_url);
        setRole(data.supplement.role ?? "");
      }
      const listed = data.document.sections.find((section) => section.name === "모집분야")?.rows.map((row) => row.quote) ?? [];
      if (listed.length > 1) setChoices(listed);
    } })
      .catch((e) => { if (current) setError(errorText(e)); });
    return () => { current = false; };
  }, [id]);
  useEffect(() => {
    if (job && openSupplement) document.getElementById("catalog-supplement")?.scrollIntoView();
  }, [job, openSupplement]);
  async function start() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{id: string | null; roles?: string[]}>("catalog/" + id + "/analyze", "POST", {mode, role: role || undefined});
      if (result.id) go("review/" + result.id);
      else {
        setChoices(result.roles ?? []);
        if (!result.roles?.length) {
          setError("공고 내용을 자동으로 읽지 못했어요. PDF·이미지 또는 텍스트를 추가해 분석할 수 있어요.");
          document.getElementById("catalog-supplement")?.scrollIntoView();
        }
        setRole("");
        setBusy(false);
      }
    } catch (problem) {
      setError(errorText(problem));
      setBusy(false);
    }
  }
  async function supplement(analyze = false) {
    if (busy || (!analyze && !files.length && !supplementText.trim())) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{id: string | null; preview?: Supplement; confirmation?: string}>("analyses/documents", "POST", analyze ? {
        catalog_id: id, mode, role: role || undefined, use_saved_draft: true
      } : {catalog_id: id, mode, role: role || undefined, preview_only: true, text: supplementText.trim() || undefined,
        material_url: supplementUrl.trim() || undefined,
        ocr_source_id: ocrId && supplementText.trim() ? ocrId : undefined,
        documents: await encodeFiles(files), confirm_unverified: !!confirmation,
      });
      setConfirmation(result.confirmation ?? "");
      if (result.preview) {
        setDraft(result.preview); setDirty(false);
        setRole(result.preview.role ?? (result.preview.roles.includes(role) ? role : ""));
      }
      if (result.id) go("review/" + result.id);
    } catch (problem) {
      setError(errorText(problem));
    } finally {
      setBusy(false);
    }
  }
  const needSupplement = !!job;
  const scoped = draft?.scopes?.find(v => v.role === role);
  const draftReady = draft && !dirty && (scoped ? scoped.ready :
    !draft.role_required && !draft.role_unresolved && Object.values(draft.counts).some(n => n > 0)
    && (!role || draft.roles.includes(role)));
  return <>
    <a className="catalog-back" href="#catalog"><ArrowLeft size={16} /> 채용공고 목록</a>
    {error && <p role="alert" className="notice">{error}</p>}
    {!job ? !error && <p role="status">공고를 불러오는 중…</p> : <>
      <Heading title={job.title} sub={job.company + " · " + job.platform} />
      <div className="catalog-toolbar">
        <span className={"badge " + (job.materials === "본문 확보" ? "done" : "unknown")}>
          {job.materials}</span>
        {!job.active && <span className="badge neutral">공개 목록에서 내려간 공고</span>}
        {job.active && !job.accepting && <span className="badge neutral">접수 종료 또는 예정</span>}
        <a href={job.source_url} target="_blank" rel="noreferrer">플랫폼 원문 <ArrowUpRight size={15} /></a>
        {job.external_url && <a href={job.external_url} target="_blank" rel="noreferrer">공식 지원 페이지 <ArrowUpRight size={15} /></a>}
      </div>
      <dl className="catalog-facts">
        <div><dt>직무</dt><dd>{job.occupation || "미확보"}</dd></div>
        <div><dt>지역</dt><dd>{job.location || "미확보"}</dd></div>
        <div><dt>마감</dt><dd>{job.deadline || "미확보"}</dd></div>
        <div><dt>수집 갱신</dt><dd>{new Date(job.synced_at).toLocaleDateString("ko-KR")}</dd></div>
      </dl>
      <div className="catalog-toolbar catalog-actions">
        {!!choices.length && <label>분석할 모집분야{" "}
          <select aria-label="분석할 모집분야" value={role} onChange={(e) => setRole(e.target.value)} disabled={busy}>
            <option value="">직군 선택</option>{choices.map((v) => <option key={v}>{v}</option>)}
          </select>
        </label>}
        {(job.can_analyze_body || !!job.attachments.length) && <button className="primary" onClick={() => void start()} disabled={busy || (!!choices.length && !role)}>
          {busy ? <><LoaderCircle size={16} className="spin" /> 분석을 준비하는 중…</> : <>{mode === "llm" ? "내 프로필을 보내 실제 AI 분석" : "내 프로필로 분석"} <ArrowRight size={16} /></>}
        </button>}
        {needSupplement && <a className={!job.can_analyze_body ? "primary" : "secondary"} href={`#catalog/${id}/supplement`}
          onClick={e => {e.preventDefault(); document.getElementById("catalog-supplement")?.scrollIntoView();}}>PDF·이미지·텍스트 보완 <ArrowRight size={16} /></a>}
        {job.latest_analysis && <a href={"#review/" + job.latest_analysis}>내 최근 결과</a>}
        {!workspace.items.length && <a href="#profile">내 프로필 추가</a>}
        <label>분석 모드{" "}
          <select value={mode} disabled={busy} onChange={(e) => setMode(e.target.value as Mode)}>
            <option value="example">로컬 규칙 (외부 전송 없음)</option>
            <option value="llm" disabled={!workspace.llm_enabled || !workspace.items.length}>실제 AI · Gemini{!workspace.llm_enabled ? " · 설정 확인 필요" : !workspace.items.length ? " · 프로필 저장 필요" : ""}</option>
          </select>
        </label>
      </div>
      {!workspace.llm_enabled && <p className="notice">{workspace.llm_notice || "Gemini 설정 필요"} 현재는 로컬 규칙으로 분석합니다.</p>}
      {mode === "llm" && <p>식별 정보를 줄인 공고·프로필 근거를 Google Gemini에 보냅니다. 무료 구간의 입력과 응답은 Google의 서비스 개선에 사용될 수 있습니다.</p>}
      {job.reanalysis_needed && <p className="notice">공고가 갱신되어 재분석이 필요합니다. 기존 결과와 근거는 그대로 유지됩니다.</p>}
      <p><strong>저장된 자료</strong>{" · "}
        {job.source_coverage?.raw_text !== undefined && <>원문 텍스트 {job.source_coverage.raw_text ? "확보" : "미확보"} ·{" "}</>}
        {["주요업무", "필수조건"].map((name) => name + " " + (job.document.missing.includes(name) ? "미확보" : "확보")).join(" · ")}
        {job.source_coverage?.needs_material && " · 추가 자료 필요"}{" · "}공식 첨부 링크 {job.attachments.length}건
      </p>
      <p><strong>첨부 포함 최종 분석 자료</strong>{" · "}{job.latest_materials?.coverage
        ? `업무 ${job.latest_materials.coverage.duties ? "확보" : "미확보"} · 필수 지원자격 ${job.latest_materials.coverage.qualifications ? "확보" : "미확보"}${job.latest_materials.coverage.incomplete ? " · 일부 자료 미확보" : ""}`
        : "분석에서 확인"}</p>
      {job.collection_issue && <p className="notice">{job.collection_issue.reason}</p>}
      {needSupplement && <section className="review-section" id="catalog-supplement">
        <h2>이 공고에 자료 보완</h2>
        <p>{job.can_analyze_body ? "확보한 항목만 분석할 수 있습니다. 빠진 내용은 자료로 보완할 수 있어요."
          : "판정할 업무·조건을 아직 확보하지 못했습니다. 같은 공고의 자료를 추가해 주세요."}</p>
        {job.captured_documents?.filter(doc => doc.review_only && doc.url).map(doc => <p key={doc.id}>
          <a href={doc.url} target="_blank" rel="noreferrer">원본 이미지 열기</a>{" · "}
          <button className="secondary" type="button" disabled={busy} onClick={() => {
            setOcrId(doc.id); setSupplementText(doc.pages.map(page => page.text).join("\n")); setConfirmation(""); setDirty(true);
          }}>OCR 초안 불러오기</button>
        </p>)}
        {ocrId && <p>OCR 초안은 판정에 자동 사용하지 않습니다. 원본과 대조해 업무·조건 제목을 넣고, 불확실한 숫자나 조건은 빼 주세요.</p>}
        <DocumentPicker disabled={busy} onChange={next => {
          setFiles(next); setConfirmation(""); setDirty(true);
          try { validFiles(next); setError(""); } catch (err) { setFiles([]); setError(errorText(err)); }
        }}/>
        <p>PDF·PNG·JPG 최대 2개 · 각 8 MiB</p>
        <label className="catalog-field">확인한 공고 텍스트
          <textarea rows={6} maxLength={20000} value={supplementText} disabled={busy}
            placeholder={"## 주요업무\n## 필수조건\n## 우대사항"}
            onChange={event => {setSupplementText(event.target.value); setConfirmation(""); setDirty(true);}}/>
        </label>
        <label className="catalog-field">자료 출처 URL (선택)
          <input type="url" value={supplementUrl} disabled={busy} onChange={e => {setSupplementUrl(e.target.value); setDirty(true); setConfirmation("");}}/>
        </label>
        <label className="catalog-field">지원 직군
          {draft?.roles.length ? <select value={role} onChange={e => setRole(e.target.value)} disabled={busy}>
            <option value="">직군을 선택하세요</option>{draft.roles.map(r => <option key={r}>{r}</option>)}
          </select> : <input value={role} disabled={busy} onChange={e => setRole(e.target.value)} placeholder="자료에 표시된 직군 이름"/>}
        </label>
        {confirmation && <p className="notice" role="status">{confirmation}</p>}
        <button className="secondary" type="button" disabled={busy || (!files.length && !supplementText.trim())}
          onClick={() => void supplement()}>{busy ? "자료 처리 중…" : confirmation ? "같은 공고임을 확인하고 저장" : "자료 저장 및 추출"}</button>
        {draft && <section aria-label="저장된 자료와 추출 결과">
          <h3>저장된 자료와 추출 결과</h3>
          {draft.files.map((file, i) => <p key={i}>{file.name} · {file.partial ? "부분 추출" : "추출됨"}{file.pages > 0 && ` · ${file.pages}개 자료 구간`}</p>)}
          {dirty ? <p>편집 내용이 바뀌었습니다. 분석하기 전에 자료를 다시 저장하세요.</p> : !draftReady && <p>
            {draft.role_required ? "분석할 직군을 선택하세요." : draft.role_unresolved ? "공통조건과 직군 조건의 귀속이 불명확합니다. 원문과 대조해 보완하세요." : "선택한 자료에서 분석할 업무나 조건을 확인하지 못했습니다."}</p>}
          {(scoped?.sections ?? draft.sections).filter(s => ["주요업무","필수조건","우대사항"].includes(s.name) && s.rows.length).map(s =>
            <div key={s.name}><h4>{s.name} {s.rows.length}건</h4><ul>{s.rows.map(row => <li key={row.line}>{row.quote}</li>)}</ul></div>)}
          <button className="primary" type="button" disabled={busy || !draftReady}
            onClick={() => void supplement(true)}>보완한 자료로 내 프로필 분석</button>
        </section>}
      </section>}
      {job.source_coverage && <p>우대사항: {{found: "확보", not_listed: "원문 미기재", unknown: "미확보"}[job.source_coverage.preferred]}</p>}
      {job.document.sections.filter((s) => s.rows.length > 0 && !["직무명", "회사", "공고번호", "근무지역", "마감"].includes(s.name))
        .map((part) => <section className="catalog-section review-section" key={part.name}>
          <h2>{part.name}</h2>
          <ul>{part.rows.map((row) => <li key={row.line}>{row.quote}</li>)}</ul>
        </section>)}
      {!!job.attachments.length && <section><h2>공식 첨부</h2>
        <ul>{job.attachments.map((file) => <li key={file.url}><a href={file.url} target="_blank" rel="noreferrer">{file.name}</a></li>)}</ul>
      </section>}
    </>}
  </>;
}
