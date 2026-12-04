"use client";
import { Analysis, Citation, Condition, Evidence, Insights, profilePaths } from "./model";
import { SourceLocation } from "./materials";

type Row = Condition | Evidence;
function guidance(quote: string) {
  if (/학력|학사|석사|박사|전공|졸업|학위/.test(quote)) return {category: "학력", question: "요구 학위·전공과 졸업 상태를 확인하세요."};
  if (/경력|재직|근무 기간/.test(quote)) return {category: "경력", question: "유관 경력의 입·퇴사일과 직접 담당한 업무를 확인하세요."};
  if (/자격증|자격명|면허|기사|인증/.test(quote)) return {category: "자격증", question: "해당 자격의 정확한 명칭과 취득일·유효기간을 확인하세요."};
  return {category: "프로젝트", question: "요구 업무에서 실제 사용한 기술, 본인 역할과 결과를 확인하세요."};
}


function verdict(row: Row) {
  if ("verdict" in row) return row.verdict;
  if (row.kind === "명시적 경험 없음" && row.evidence.length) return row.kind;
  return row.kind === "연결 경험" && row.evidence.length ? "직접 관련" : row.kind === "부분 연결" && row.evidence.length ? "일부 관련" : "확인 필요";
}

function jump(event: React.MouseEvent, id: string) {
  event.preventDefault();
  document.getElementById(id)?.scrollIntoView({ block: "center" });
}

function experience(data: Analysis, id: string) {
  const item = data.profile.find(p => p.id === id);
  return item?.fields["프로젝트명"] || item?.fields["회사명"] || item?.fields["기술·도구명"] || item?.category;
}
function ProfileQuotes({data, refs}: {data: Analysis; refs: Citation[]}) {
  const groups = new Map<string, Citation[]>();
  for (const ref of refs) {
    const group = groups.get(ref.item_id) ?? [];
    if (!group.some(r => r.field === ref.field && r.quote === ref.quote)) group.push(ref);
    groups.set(ref.item_id, group);
  }
  if (!groups.size) return <span>입력된 프로필에서 관련 근거 미확인</span>;
  return [...groups].map(([id, group]) => {
    const item = data.profile.find(p => p.id === id);
    const education = item?.category === "학력";
    const career = item?.category === "경력";
    const fields = education ? ["전공", "학위", "상태"] : career ? ["입사 연월", "퇴사 연월", "재직 여부"] : [];
    const compact = fields.flatMap(field => group.filter(ref => ref.field === field));
    const other = group.filter(ref => !fields.includes(ref.field));
    const months = data.result?.career_months?.[id];
    return <blockquote key={id} className="profile-quote-group">
      <small>{education ? item.fields["학교명"] || "학력" : experience(data, id)}</small>
      {compact.length > 0 && <div>{compact.map((ref, i) => <span key={ref.field + i}>
        {i > 0 && " · "}{career && <small className="inline-label">{ref.field} </small>}<span title={ref.field} aria-label={ref.field + " " + ref.quote}>{ref.quote}</span>
      </span>)}{career && !!months && <> · 등록 기간 {months}개월</>}</div>}
      {other.map((ref, i) => <div key={ref.field + i}><small>{ref.field}</small>{ref.quote}</div>)}
    </blockquote>;
  });
}

function EvidenceLink({id, label = "근거로 이동"}: {id: string; label?: string}) {
  return <a href={`#evidence-${id}`} onClick={e => jump(e, `evidence-${id}`)}>{label}</a>;
}

function DeepPrep({insights, data}: {insights: Insights; data: Analysis}) {
  return <>
    {!!insights.highlights.length && <section className="review-section">
      <h2>지원서에서 앞세울 경험</h2>
      <ol className="analysis-notes">{insights.highlights.map(note => <li key={note.ref + note.title}>
        <h3>{note.title}</h3><p>{note.why}</p><ProfileQuotes refs={note.evidence} data={data} />
        <p><strong>지원서에 추가할 내용</strong> · {note.missing}</p><EvidenceLink id={note.ref}/>
      </li>)}</ol>
    </section>}
    {!!insights.priorities.length && <section className="review-section" id="review-priorities">
      <h2>보완 우선순위</h2>
      <ol className="analysis-notes">{[...insights.priorities].sort((a,b) => Number(b.kind === "필수요건 확인") - Number(a.kind === "필수요건 확인")).map(note => <li key={note.ref}>
        <h3>{note.kind}</h3><p>{note.current}</p>
        <p><strong>빠진 근거</strong> · {note.missing}</p><p><strong>다음 행동</strong> · {note.next_step}</p>
        <EvidenceLink id={note.ref}/>
        {note.evidence.length > 0 && <span> · {note.evidence.map(ref => experience(data, ref.item_id)).filter((value, i, values) => !!value && values.indexOf(value) === i).join(", ")}</span>}
      </li>)}</ol>
    </section>}
    <section className="review-section">
      <h2>면접과 회사에 확인할 질문</h2>
      <h3>면접 연습 질문</h3>
      {insights.interview.length ? <ol className="analysis-notes">{insights.interview.map(note => <li key={note.ref + note.question}>
        <strong>{note.question}</strong><p>{note.why}</p>
        {note.evidence.length > 0 && <ProfileQuotes data={data} refs={note.evidence} />}
        <p>답변 준비 · {note.preparation}</p><EvidenceLink id={note.ref}/>
      </li>)}</ol> : <p>{!data.result?.relevance.length
        ? "공고의 주요업무가 확보되지 않아 질문을 만들지 못했습니다. 공고 본문이나 직무기술서를 확인하세요."
        : "이번 AI 응답에 면접 연습 질문이 포함되지 않았습니다. 업무와 연결되는 경험을 확인한 뒤 재분석할 수 있습니다."}</p>}
      <h3>회사에 확인할 질문</h3>
      {insights.employer.length ? <ol className="analysis-notes">{insights.employer.map(note => <li key={note.ref + note.question}>
        <strong>{note.question}</strong><p>{note.why}</p><EvidenceLink id={note.ref}/>
      </li>)}</ol> : <p>이번 AI 응답에 별도의 회사 확인 질문이 포함되지 않았습니다.</p>}
    </section>
  </>;
}
function Comparison({ title, rows, data, duties = false }: {title: string; rows: Row[]; data: Analysis; duties?: boolean}) {
  const labels = duties ? ["공고의 업무", "연결되는 경험", "연결 설명"] : ["공고 조건", "내 프로필 근거", "판정·이유"];
  return <section className="review-section">
    <h2>{title}</h2>
    {rows.length ? <table className="review-comparison" role="table">
      <thead><tr>{labels.map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody role="rowgroup">{rows.map(row => {
        const status = verdict(row);
        const origins = data.materials?.origins[String(row.line)] ?? [];
        const reason = "reason" in row ? row.reason : row.description;
        const limit = duties ? data.result?.insights?.work_notes.find(note => note.line === row.line)?.connection_limit : undefined;
        return <tr role="row" key={row.id ?? row.line} id={`evidence-${row.id ?? row.line}`}>
          <td role="cell" data-label={labels[0]}><strong>{row.quote}</strong>
            <small>{origins.length ? origins.map((origin, i) => <SourceLocation key={i} origin={origin} />) : `분석 본문 ${row.line}행`}</small></td>
          <td role="cell" data-label={labels[1]}><ProfileQuotes data={data} refs={row.evidence}/></td>
          <td role="cell" data-label={labels[2]}><span className={"badge " + (status === "미충족" ? "failed" : status === "확인 필요" ? "unknown" : ["일부 관련", "명시적 경험 없음"].includes(status) ? "neutral" : "done")}>{duties && status === "확인 필요" ? "정보 부족" : status}</span>
          <p>{reason}</p>
          {limit && <p><small>연결의 한계</small>{limit}</p>}</td>
        </tr>;
      })}</tbody>
    </table> : <p>확보한 자료에서 확인된 항목이 없습니다.</p>}
  </section>;
}

export function DecisionReport({ data }: { data: Analysis }) {
  const r = data.result!, doc = r.document!;
  const required = r.conditions.filter(row => row.kind === "필수조건");
  const preferred = r.conditions.filter(row => row.kind === "우대사항");
  const other = r.conditions.filter(row => row.kind !== "필수조건" && row.kind !== "우대사항");
  const mismatches = required.filter(row => row.verdict === "미충족");
  const unknown = required.filter(row => row.verdict === "확인 필요");
  const met = required.filter(row => row.verdict === "충족");
  const primary = mismatches[0] ?? unknown[0];
  const insights = data.mode === "llm" ? r.insights : undefined;
  const directCount = r.relevance.filter(row => verdict(row) === "직접 관련").length;
  const partialCount = r.relevance.filter(row => verdict(row) === "일부 관련").length;
  const match = r.relevance.find(row => row.evidence.length && row.kind === "연결 경험")
    ?? r.relevance.find(row => row.evidence.length && row.kind === "부분 연결");
  const incomplete = doc.partial || other.length > 0 || data.materials?.coverage?.incomplete
    || data.materials?.role_required || data.materials?.role_unresolved || data.materials?.coverage?.qualifications === false
    || data.materials?.conflicts.some(c => c.field === "필수조건");
  const heading = mismatches.length ? "필수 지원자격에 확인된 불일치가 있어요."
    : unknown.length ? "지원 전에 필수조건을 확인해야 해요."
    : incomplete || !required.length ? "확보한 자료만으로 지원자격을 확정하기 어려워요."
    : "확인한 필수 지원자격을 충족해요.";
  const actionTypes = new Set<string>();
  const actions = [...mismatches, ...unknown, ...preferred.filter(p => p.verdict === "확인 필요")]
    .flatMap(row => {
      const action = guidance(row.quote);
      if (actionTypes.has(action.category)) return [];
      actionTypes.add(action.category);
      return [{ ...action, row, question: row.follow_up || action.question }];
    });
  const strengths = new Map<string, { row: Evidence; label: string }>();
  for (const row of [...r.relevance].sort((a,b) => Number(b.kind === "연결 경험") - Number(a.kind === "연결 경험"))) {
    if (!["연결 경험", "부분 연결"].includes(row.kind)) continue;
    for (const ref of row.evidence) {
      const label = experience(data, ref.item_id);
      if (label && !strengths.has(ref.item_id)) strengths.set(ref.item_id, {row, label});
    }
  }
  const normalize = (value: string) => value.replace(/^[\sㆍ•·-]+/, "").replace(/\s+/g, "");
  const compared = new Set([...r.conditions, ...r.relevance].map(row => normalize(row.quote)));
  const otherSections = doc.sections.filter(s => !["직무명","회사","필수조건","우대사항","주요업무","마감"].includes(s.name))
    .map(s => ({...s, rows: s.rows.filter(row => !compared.has(normalize(row.quote)))})).filter(s => s.rows.length);
  const traits = /^(?:성실성|창의성|계획성|성취지향성|적응성|책임감|협업|의사소통|소통능력|꼼꼼함)$/;
  const extra = otherSections.flatMap(s => {
    if (s.name !== "기술·도구") return [s];
    const technical: typeof s.rows = [], general: typeof s.rows = [];
    for (const row of s.rows) {
      const tokens = row.quote.replace(/^[\sㆍ•·-]+/, "").split(/[,，]/).map(value => value.trim()).filter(Boolean);
      if (!tokens.some(token => traits.test(token))) { technical.push(row); continue; }
      const groups = [tokens.filter(token => !traits.test(token)), tokens.filter(token => traits.test(token))];
      groups.forEach((values, idx) => { if (values.length) (idx ? general : technical).push({...row,quote:values.join(", ")}); });
    }
    return [{...s, rows:technical}, {...s, name:"일반 역량", rows:general}].filter(group => group.rows.length);
  });
  return <div className="review-body">
    <section className="review-summary">
      <h2>{heading}</h2>
      {primary && <p><strong>먼저 확인:</strong> <EvidenceLink id={primary.id} label={primary.description} /></p>}
      {!primary && insights?.priorities[0] && <p><strong>다음 준비:</strong> <a href="#review-priorities" onClick={e => jump(e,"review-priorities")}>{insights.priorities[0].kind}</a></p>}
      <p>{match ? `확인한 업무 중 직접 연결 ${directCount}건, 일부 연결 ${partialCount}건이에요.`
        : "입력된 프로필에서 업무 수행 근거를 연결하지 못했어요."}</p>
      {insights?.highlights[0] && <p><strong>앞세울 경험:</strong> <EvidenceLink id={insights.highlights[0].ref} label={insights.highlights[0].title}/></p>}
      {!insights && match && <p><strong>연결된 경험:</strong> {[...new Set(match.evidence.map(ref => experience(data, ref.item_id)).filter(Boolean))].join(" · ")}</p>}
      <div className="review-counts"><span>필수 충족 {met.length}</span><span>미충족 {mismatches.length}</span><span>확인 필요 {unknown.length}</span></div>
    </section>
    {!!insights?.work_notes.length && <section className="review-section">
      <h2>이 공고의 핵심 해석</h2>
      <ol className="analysis-notes">{insights.work_notes.map(note => <li key={note.ref}>
        <h3><EvidenceLink id={note.ref} label={r.relevance.find(row => row.id === note.ref)?.quote ?? "공고 업무"} /></h3>
        <p><strong>가능한 실제 작업</strong> · {note.interpretation}</p>
        <p><strong>공고만으로 알 수 없는 부분</strong> · {note.uncertainty}</p>
      </li>)}</ol>
    </section>}
    <Comparison title="주요업무와 내 경험" rows={r.relevance} data={data} duties />
    {insights ? <DeepPrep insights={insights} data={data} /> : strengths.size > 0 && <section className="review-section">
      <h2>지원서와 면접에서 앞세울 경험</h2>
      <ul className="review-actions">{[...strengths].slice(0, 2).map(([id, {row, label}]) => <li key={id}>
        <span><strong>{row.quote.replace(/^[\sㆍ•·-]+/, "")}</strong> · {verdict(row)}<br />{label}</span>
        <a href={`#evidence-${row.id ?? row.line}`} onClick={e => jump(e, `evidence-${row.id ?? row.line}`)}>비교 근거로 이동</a>
      </li>)}</ul>
    </section>}
    {!insights && <section className="review-section">
      <h2>지원 전 할 일</h2>
      <ul className="review-actions">{actions.slice(0, incomplete ? 2 : 3).map(a => <li key={a.category}>
        <span><small>{a.row.kind === "필수조건" ? "지원 전 확인" : "지원서 보완"}</small><br />{a.question}
          {" · "}<a href={`#evidence-${a.row.id}`} onClick={e => jump(e, `evidence-${a.row.id}`)}>관련 조건</a></span>
        <a className="secondary" href={"#profile/" + profilePaths[a.category]}>{a.category} 수정</a></li>)}
        {incomplete && <li><span>빠진 공고 자료를 원문과 대조하세요.</span><a className="secondary" href="#supplement-analysis" onClick={e => jump(e, "supplement-analysis")}>자료 보완</a></li>}
        {!actions.length && !incomplete && <li>공고 원문에서 접수 마감과 제출 서류를 확인하세요.</li>}
      </ul>
    </section>}
    {!insights && <section className="review-section">
      <h2>면접 연습 질문</h2>
      <p>{data.mode === "example" ? "로컬 규칙으로 분석한 결과라 AI 면접 질문을 생성하지 않았습니다."
        : "이전 AI 결과에는 면접 질문이 저장되지 않았습니다. 새 실제 AI 분석에서 포함 여부를 확인할 수 있습니다."}</p>
    </section>}
    <Comparison title="필수 지원자격" rows={required} data={data} />
    <Comparison title="우대사항" rows={preferred} data={data} />
    {other.length > 0 && <Comparison title="구분을 확인할 조건" rows={other} data={data} />}
    {extra.length > 0 && <section className="review-section"><h2>공고의 기타 정보</h2>
      <dl className="review-extra">{extra.map(s => <div key={s.name}><dt>{s.name}</dt>{s.rows.map(row => <dd key={row.line}>{row.quote}</dd>)}</div>)}</dl>
    </section>}
  </div>;
}
