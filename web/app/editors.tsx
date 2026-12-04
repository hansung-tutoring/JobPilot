"use client";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Award,
  BriefcaseBusiness,
  Check,
  Code2,
  FileText,
  FlaskConical,
  FolderKanban,
  GraduationCap,
  ExternalLink,
  LoaderCircle,
  ScanLine,
  Settings2,
  Plus,
  Save,
  Trash2,
  UserRound,
} from "lucide-react";
import { Heading } from "./heading";
import { SectionPreview } from "./sections";
import { DocumentPicker, DocumentResult, encodeFiles, validFiles } from "./materials";
import {
  api,
  errorText,
  go,
  Item,
  Mode,
  Platform,
  PostingMethod,
  Workspace,
} from "./model";

type Props = { initial: Workspace; refresh: () => Promise<void> };
const icons = [GraduationCap, BriefcaseBusiness, Award, Code2, FolderKanban];
function inputType(field: string) {
  if (field.includes("연월")) return "month";
  if (field === "취득일" || field === "유효기간") return "date";
  return "text";
}
const options: Record<string, string[]> = {
  학위: ["고졸", "전문학사", "학사", "석사", "박사", "기타"],
  상태: ["졸업", "재학", "휴학", "수료", "중퇴", "졸업예정"],
  고용형태: ["정규직", "계약직", "인턴", "프리랜서", "아르바이트", "기타"],
  "재직 여부": ["재직 중", "퇴사"],
  숙련도: ["초급", "중급", "상급"],
};
const monthValue = /^[1-9]\d{3}-(0[1-9]|1[0-2])$/;
const nowMonth = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit" }).format(new Date());
function datePair(item: Item) {
  if (item.category === "경력") return ["입사 연월", "퇴사 연월"];
  if (item.category === "학력") return ["입학 연월", "졸업 연월"];
  if (item.category === "프로젝트") return ["시작 연월", "종료 연월"];
  return [];
}
function dateError(item: Item) {
  const [start, end] = datePair(item);
  const a = item.fields[start], b = item.fields[end];
  if (item.fields["재직 여부"] === "재직 중") return a && monthValue.test(a) && a > nowMonth() ? "입사 연월은 현재보다 늦을 수 없습니다." : "";
  return a && b && monthValue.test(a) && monthValue.test(b) && a > b ? `${end}은(는) ${start}보다 빠를 수 없습니다.` : "";
}
function periodLabel(item: Item) {
  const start = item.fields["입사 연월"];
  const end = item.fields["재직 여부"] === "재직 중" ? nowMonth() : item.fields["퇴사 연월"];
  if (!monthValue.test(start ?? "") || !monthValue.test(end ?? "") || end < start || end > nowMonth()) return "";
  const month = (s: string) => Number(s.slice(0, 4)) * 12 + Number(s.slice(5));
  return `등록 근무 기간 ${month(end) - month(start) + 1}개월 (입·퇴사월 포함). 공고 관련 경력은 담당 업무로 별도 비교합니다.`;
}
export function ProfileEditor({
  initial,
  refresh,
  category,
}: Props & { category?: string }) {
  const [items, setItems] = useState<Item[]>(initial.items),
    [cat, setCat] = useState(category ?? "학력");
  const [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [skill, setSkill] = useState("");
  const [loadingPreset, setLoadingPreset] = useState(false);
  useEffect(() => { if (category) setCat(category); }, [category]);
  function update(next: Item[]) {
    setItems(next);
    setNotice("");
  }
  function sample() {
    update([
      ...items,
      ...initial.example.items.filter((i) => !items.some((v) => v.id === i.id)),
    ]);
    setCat("기술스택");
  }
  async function loadPreset() {
    setLoadingPreset(true);
    setNotice("");
    try {
      const { items: preset } = await api<{items: Item[]}>("profile/preset");
      const keys: Record<string, string> = {학력:"학교명", 경력:"회사명", 프로젝트:"프로젝트명", 기술스택:"기술·도구명", 자격증:"자격증명"};
      const name = (i: Item) => (i.fields[keys[i.category]] ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, "");
      const merged = [...items];
      let changed = 0;
      for (const incoming of preset) {
        const matches = merged.filter(i => i.id === incoming.id || (i.category === incoming.category && name(i) === name(incoming)));
        if (matches.length === 0) {
          merged.push(incoming);
          changed++;
        } else if (matches.length === 1) {
          const existing = matches[0];
          const conflicts = Object.entries(incoming.fields).some(([key, value]) =>
            ["학위", "전공", "입사 연월", "퇴사 연월"].includes(key) && existing.fields[key]?.trim() && existing.fields[key].trim() !== value);
          if (conflicts) continue;
          const missing = Object.entries(incoming.fields).filter(([key]) => !existing.fields[key]?.trim());
          if (missing.length) {
            merged[merged.indexOf(existing)] = {...existing, fields:{...existing.fields, ...Object.fromEntries(missing)}};
            changed++;
          }
        }
      }
      setItems(merged);
      setNotice(changed ? `기존 값은 유지하고 ${changed}개 항목을 채웠어요. 검토한 뒤 프로필 저장을 누르세요.` : "추가할 기본 프로필 항목이 없습니다. 기존 입력을 그대로 유지했어요.");
    } catch (e) {
      setNotice(errorText(e));
    } finally {
      setLoadingPreset(false);
    }
  }
  async function save(next: boolean) {
    if (busy) return;
    const badDates = items.find(dateError);
    if (badDates) {
      setCat(badDates.category);
      setNotice("기간을 확인한 뒤 다시 저장하세요.");
      return;
    }
    if (items.some((i) => Object.values(i.fields).every((v) => !v.trim()))) {
      setCat(
        items.find((i) => Object.values(i.fields).every((v) => !v.trim()))!
          .category,
      );
      setNotice("빈 항목에 내용을 입력하거나 삭제하세요.");
      return;
    }
    setBusy(true);
    setNotice("");
    try {
      const saved = await api<{ items: Item[] }>("profile", "PUT", { items });
      setItems(saved.items);
      await refresh();
      setNotice("프로필을 저장했습니다.");
      if (next) go("posting");
    } catch (e) {
      setNotice(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const fields = initial.categories[cat],
    selected = items.filter((i) => i.category === cat);
  const dirty =
    items.length !== initial.items.length ||
    items.some((item, n) => {
      const saved = initial.items[n];
      return (
        item.id !== saved.id ||
        Object.keys(item.fields).length !== Object.keys(saved.fields).length ||
        Object.entries(item.fields).some(
          ([field, value]) => value !== saved.fields[field],
        )
      );
    });
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  function addSkill(value: string) {
    const name = value.trim();
    if (!name || selected.some(i => i.fields["기술·도구명"]?.toLowerCase() === name.toLowerCase())) return;
    update([...items, { id: crypto.randomUUID(), category: cat, fields: { "기술·도구명": name } }]);
    setSkill("");
  }
  return (
    <>
      <Heading
        title="내 프로필"
        sub="채용 조건과 비교할 학력, 경험, 역량을 입력하세요."
        action={
          <div className="profile-header-actions">
          <button className="secondary" onClick={() => void loadPreset()} disabled={busy || loadingPreset}>
            <UserRound size={16} /> {loadingPreset ? "불러오는 중…" : "내 기본 프로필 불러오기"}
          </button>
          <button className="secondary" onClick={sample} disabled={busy || loadingPreset}>
            <FlaskConical size={16} />
            예시 항목 추가
          </button>
          </div>
        }
      />
      <div className="tabs" aria-label="프로필 범주">
        {Object.keys(initial.categories).map((c, n) => {
          const Icon = icons[n];
          return (
            <button
              key={c}
              aria-pressed={cat === c}
              className={cat === c ? "active" : ""}
              onClick={() => setCat(c)}
            >
              <Icon size={16} />
              {c}
              <small>{items.filter((i) => i.category === c).length}</small>
            </button>
          );
        })}
      </div>
      <div className="sectionhead">
        <h2>{cat} 항목{["자격증", "프로젝트"].includes(cat) && <small> · 선택</small>}</h2>
        {cat !== "기술스택" && <button
          className="secondary"
          disabled={busy || loadingPreset}
          onClick={() =>
            update([
              ...items,
              { id: crypto.randomUUID(), category: cat, fields: {} },
            ])
          }
        >
          <Plus size={16} />
          항목 추가
        </button>}
      </div>
      {cat === "기술스택" && <div className="profile-skills">
        <label>기술 이름<input value={skill} disabled={busy} maxLength={1200} placeholder="예: Kotlin" onChange={e => setSkill(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); addSkill(skill); } }} /></label>
        <button className="secondary" disabled={busy || !skill.trim()} onClick={() => addSkill(skill)}><Plus size={16} /> 기술 추가</button>
        <div className="actions" aria-label="추천 기술">
          {["Kotlin", "Android", "Java", "Python", "SQL", "React", "Figma"].map(name => <button key={name} type="button" className="secondary"
            disabled={busy || selected.some(i => i.fields["기술·도구명"]?.toLowerCase() === name.toLowerCase())} onClick={() => addSkill(name)}>{name}</button>)}
        </div>
      </div>}
      {!selected.length && (
        <div className="empty frame">
          <UserRound size={25} />
          <strong>등록한 {cat} 항목이 없습니다</strong>
          <p>입력할 내용이 있는 범주만 작성하세요.</p>
        </div>
      )}
      {selected.map((item, n) => (
        <fieldset key={item.id} className="item" disabled={busy || loadingPreset}>
          <legend>
            {cat === "기술스택" && item.fields["기술·도구명"] ? <span className="badge">{item.fields["기술·도구명"]}</span> : `${cat} ${n + 1}`}
          </legend>
          <button
            className="delete icon"
            title="항목 삭제"
            aria-label={cat + " " + (n + 1) + " 삭제"}
            onClick={() => update(items.filter((i) => i.id !== item.id))}
          >
            <Trash2 size={17} />
          </button>
          <div className="formgrid">
            {fields.map((field) => {
              const value = item.fields[field] || "";
              const legacy = !!value && (options[field] ? !options[field].includes(value) : inputType(field) === "month" && !monthValue.test(value));
              const invalid = (field === "입사 연월" && item.fields["재직 여부"] === "재직 중" || field === datePair(item)[1]) ? dateError(item) : "";
              const props = {
                value,
                maxLength: 1200,
                onChange: (
                  e: React.ChangeEvent<
                    HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement
                  >,
                ) =>
                  update(
                    items.map((i) =>
                      i.id !== item.id
                        ? i
                        : {
                            ...i,
                            fields: { ...i.fields, [field]: e.target.value,
                              ...(field === "재직 여부" && e.target.value === "재직 중" ? { "퇴사 연월": "" } : {}) },
                          },
                    ),
                  ),
              };
              return (
                <label key={field}>
                  {field === "상태" ? "학적 상태" : field === "담당 업무와 성과" ? "실제 담당 업무" : field}
                  {options[field] ? (
                    <select {...props}>
                      <option value="">미선택</option>
                      {legacy && <option value={value}>기존 값: {value}</option>}
                      {options[field].map(option => <option key={option}>{option}</option>)}
                    </select>
                  ) : [
                      "담당 업무와 성과",
                      "역할과 기여",
                      "성과",
                      "비고",
                      "숙련도·경험 설명",
                    ].includes(field) ? (
                    <textarea rows={2} {...props} placeholder={field === "담당 업무와 성과" ? "예: Kotlin으로 결제 화면을 구현하고 오류 처리를 담당했습니다." : field === "역할과 기여" ? "예: 로그인 화면 설계와 구현을 맡았습니다." : undefined} />
                  ) : (
                    <input type={field === "취득일" && monthValue.test(value) ? "month" : legacy ? "text" : inputType(field)} {...props} aria-invalid={!!invalid}
                      disabled={field === "퇴사 연월" && item.fields["재직 여부"] === "재직 중"} />
                  )}
                  {invalid && <small role="alert">{invalid}</small>}
                  {field === "학위" && options.상태.includes(value) && <small>기존 값은 학위가 아닙니다. 학적 상태를 확인하고 실제 학위를 선택하세요.</small>}
                </label>
              );
            })}
          </div>
          {cat === "경력" && periodLabel(item) && <p className="profile-period">{periodLabel(item)}</p>}
        </fieldset>
      ))}
      <div className="actions">
        <small>
          {dirty ? "저장하지 않은 변경 사항 · " : ""}전체 {items.length}개 항목
        </small>
        {dirty && (
          <button className="secondary" disabled={busy || loadingPreset} onClick={() => update(initial.items)}>
            변경 취소
          </button>
        )}
        <button
          disabled={busy || loadingPreset}
          className="secondary"
          onClick={() => save(false)}
        >
          <Save size={16} />
          {busy ? "저장 중…" : "프로필 저장"}
        </button>
        <button
          disabled={busy || loadingPreset || !items.length}
          className="primary"
          onClick={() => save(true)}
        >
          저장 후 공고 입력
          <ArrowRight size={16} />
        </button>
      </div>
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
    </>
  );
}
type BlockedPosting = {
  source_url: string;
  platform: Platform;
  reason: string;
  reason_code: "integration_required" | "catalog_only" | "unsupported_source" | "fetch_failed";
  collection_state?: string;
};
const collectionLabels: Record<string, string> = {
  policy_hold: "앱에서 수집 보류", catalog_only: "공고 목록에서 분석 가능",
  network_failed: "네트워크 연결 실패", access_blocked: "사이트 접근 차단",
  extraction_failed: "본문 추출 실패", size_limit: "크기 제한 초과", timeout: "수집 시간 초과",
  rate_limited: "사이트 요청 제한", document_required: "문서 자료 필요",
};
type URLResult = { id: string } | ({ id: null } & BlockedPosting);

export function PostingEditor({ initial }: Props) {
  const saved = initial.posting;
  const [address, setAddress] = useState("");
  const [directBody, setDirectBody] = useState(saved?.method === "paste" ? saved.body : "");
  const [linkedBody, setLinkedBody] = useState("");
  const [blocked, setBlocked] = useState<BlockedPosting | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [confirm, setConfirm] = useState("");
  const [manual, setManual] = useState(false);
  const [editing, setEditing] = useState(true);
  const [mode, setMode] = useState<Mode | null>(null);
  const [busy, setBusy] = useState<"fetch" | "run" | null>(null);
  const [notice, setNotice] = useState("");
  const pending = useRef(false);
  const source = blocked?.source_url ?? null;
  const body = source ? linkedBody : directBody;
  const setBody = source ? setLinkedBody : setDirectBody;
  const method: PostingMethod = source ? "url_edited" : "paste";
  const effectiveMode = mode ?? (initial.llm_enabled && initial.items.length ? "llm" : "example");

  async function submit(via: "fetch" | "run") {
    if (pending.current || !(via === "fetch" ? address : body).trim()) return;
    const route = location.hash;
    pending.current = true;
    setBusy(via);
    setNotice("");
    try {
      let result: URLResult | DocumentResult;
      if (via === "fetch") {
        setBlocked(null);
        setManual(false);
        result = files.length ? await api<DocumentResult>("analyses/documents", "POST", {
          url: address.trim(), mode: effectiveMode, confirm_unverified: !!confirm,
          documents: await encodeFiles(files),
        }) : await api<URLResult>("analyses/from-url", "POST", {
          url: address.trim(), mode: effectiveMode,
        });
      } else {
        const posting = await api<{ id: string }>("postings", "POST", {
          body, method, source_url: source, original_body: source ? "" : null,
        });
        result = await api<{ id: string }>("analyses", "POST", { posting_id: posting.id, mode: effectiveMode });
      }
      if ("confirmation" in result) {
        setConfirm(result.confirmation);
      } else if (result.id === null) {
        setLinkedBody("");
        setBlocked(result);
      } else if (location.hash === route) go("review/" + result.id);
    } catch (error) {
      setNotice(errorText(error));
    } finally {
      pending.current = false;
      setBusy(null);
    }
  }

  return (
    <>
      <Heading title="공고 분석" />
      <div className="urlworkbench">
        <form className="fetchform" onSubmit={(event) => { event.preventDefault(); void submit("fetch"); }}>
          <label htmlFor="posting-url">채용공고 URL</label>
          <div className="urlrow">
            <input type="url" id="posting-url" maxLength={2048} placeholder="https://"
              value={address} disabled={!!busy} onChange={(event) => {
                setAddress(event.target.value);
                setConfirm("");
                if (blocked) setManual(false);
                setBlocked(null);
                setNotice("");
              }} />
            <button className="primary" disabled={!!busy || !address.trim()}>
              {busy === "fetch" ? <LoaderCircle className="spin" size={17} /> : <ScanLine size={17} />}
              {busy === "fetch" ? "공고 확인 중…" : confirm ? "같은 공고로 확인하고 분석" : "분석하기"}
            </button>
          </div>
          <small className="urlscope">URL 자동 분석: Lever·잡알리오 공개 상세 공고</small>
          {confirm && <p className="notice" role="status">{confirm}</p>}
        </form>
        {busy === "fetch" && <div role="status" className="urlstatus">공고 확인 중 <ArrowRight size={14} /> 분석 대기</div>}
        {blocked && (
          <div className="blocked" role="status">
            <div>
              <span className="badge unknown">
                {collectionLabels[blocked.collection_state ?? ""] ??
                  (blocked.reason_code === "fetch_failed" ? "본문 수집 실패" : "자동 분석 미지원")}
              </span>{" "}
              <span className="badge">{blocked.platform}</span>
              <p>{blocked.reason}</p>
            </div>
            <div className="blocked-actions">
              <a className="secondary" href={blocked.source_url} target="_blank" rel="noopener noreferrer">
                원문 열기 <ExternalLink size={14} />
              </a>
              <button className="secondary" disabled={!!busy} aria-expanded={manual} onClick={() => {
                setEditing(true);
                setManual(!manual);
              }}>
                <FileText size={15} />{manual ? "직접 입력 닫기" : "본문 붙여넣기"}
              </button>
            </div>
          </div>
        )}
        {notice && <p className="notice" role="alert">{notice}</p>}
        <div className="urltools">
          <details className="modeoptions">
            <summary>문서로 보완{files.length > 0 && " · " + files.length + "개 선택됨"}</summary>
            <DocumentPicker disabled={!!busy} onChange={(next) => {
              setConfirm("");
              try {
                validFiles(next);
                setFiles(next);
                setNotice("");
              } catch (error) {
                setFiles([]);
                setNotice(errorText(error));
              }
            }} />
            {!!files.length && <button type="button" className="secondary" disabled={!!busy}
              onClick={() => { setFiles([]); setConfirm(""); }}>문서 선택 해제</button>}
          </details>
          {!blocked && (
            <button className="secondary" disabled={!!busy} aria-expanded={manual} onClick={() => setManual(!manual)}>
              <FileText size={15} />텍스트 직접 입력
            </button>
          )}
          <details className="modeoptions">
            <summary><Settings2 size={15} /> 분석 설정</summary>
            <label htmlFor="mode">분석 모드</label>
            <select id="mode" value={effectiveMode} disabled={!!busy || !initial.items.length}
              onChange={(event) => setMode(event.target.value as Mode)}>
              <option value="example">로컬 규칙 분석</option>
              <option value="llm" disabled={!initial.llm_enabled}>실제 AI 분석 · Gemini{initial.llm_enabled ? "" : " · 설정 확인 필요"}</option>
            </select>
          </details>
        </div>
        {!initial.llm_enabled && <p className="notice">{initial.llm_notice || "Gemini 설정 필요"} 현재는 로컬 규칙으로 분석합니다.</p>}
        {effectiveMode === "llm" && (
          <p className="notice">분석을 시작하면 식별 정보를 줄인 공고와 프로필 근거를 Google Gemini에 보냅니다. 무료 구간의 데이터는 Google의 서비스 개선에 사용될 수 있습니다.</p>
        )}
        {manual && (
          <section className="manual-entry" aria-label="직접 입력">
            <div className="sectionhead">
              <h2>공고 본문</h2>
              {!source && <button className="secondary" disabled={!!busy || (!!body.trim() && body !== initial.example.body)} onClick={() => {
                setBody(initial.example.body); setEditing(false);
              }}><FlaskConical size={15} />예시 공고</button>}
            </div>
            {body.trim() && <button className="secondary" disabled={!!busy} onClick={() => setEditing(!editing)}>
              {editing ? "섹션별 미리보기" : "전체 본문 편집"}
            </button>}
            {editing || !body.trim() ? (
              <>
                <label htmlFor="postingbody">채용공고 텍스트</label>
                <textarea id="postingbody" rows={11} maxLength={20000} value={body} disabled={!!busy} autoFocus
                  onChange={(event) => { setBody(event.target.value); setNotice(""); }} />
              </>
            ) : <SectionPreview body={body} method={method} source={source} original={source ? "" : null} onEdit={setBody} />}
            <button className="primary" disabled={!!busy || !body.trim()} onClick={() => submit("run")}>
              {busy === "run" ? "분석 준비 중…" : "이 본문으로 분석"} <ArrowRight size={16} />
            </button>
          </section>
        )}
      </div>
    </>
  );
}
