"use client";
import { useState, useEffect } from "react";
import { api, errorText, PostingDocument, PostingMethod } from "./model";

export function Sections({ doc }: { doc: PostingDocument }) {
  const found = doc.sections.filter((s) => s.state !== "미확보");
  const missing = doc.sections.filter((s) => s.state === "미확보");
  return (
    <div className="sectionsheet">
      {doc.partial && (
        <p className="notice">
          부분 수집 · {doc.missing.join(", ")} 섹션을 원문에서 확인하세요.
        </p>
      )}
      {found.map((s) => (
        <details
          key={s.name}
          open={s.name === "주요업무" || s.name === "필수조건"}
        >
          <summary>
            <b>{s.name}</b> {s.rows.length}개 <small>{s.state}</small>
          </summary>
          <ul>
            {s.rows.map((r) => (
              <li key={r.line}>{r.quote}</li>
            ))}
          </ul>
        </details>
      ))}
      {!!missing.length && (
        <p className="sourcenote">
          미확보 · {missing.map((s) => s.name).join(", ")}
        </p>
      )}
    </div>
  );
}
export function SectionPreview({
  body,
  method,
  source,
  original,
  onEdit,
}: {
  body: string;
  method: PostingMethod;
  source: string | null;
  original: string | null;
  onEdit: (body: string) => void;
}) {
  const [doc, setDoc] = useState<PostingDocument | null>(null),
    [err, setErr] = useState("");
  const [absent, setAbsent] = useState("");
  useEffect(() => {
    let alive = true;
    setDoc(null);
    setErr("");
    api<PostingDocument>("postings/sections", "POST", {
      body,
      method,
      source_url: source,
      original_body: original,
    })
      .then((v) => {
        if (alive) setDoc(v);
      })
      .catch((e) => {
        if (alive) setErr(errorText(e));
      });
    return () => {
      alive = false;
    };
  }, [body, method, source, original]);
  const nextBody = body.trimEnd() + "\n" + absent + "\n원문 미기재";
  return doc ? (
    <>
      <Sections doc={doc} />
      <details>
        <summary>원문에서 미기재를 확인한 항목 표시</summary>
        <label>
          대조한 섹션
          <select value={absent} onChange={(e) => setAbsent(e.target.value)}>
            <option value="">항목 선택</option>
            {doc.sections
              .filter((s) => s.state === "미확보")
              .map((s) => (
                <option key={s.name}>{s.name}</option>
              ))}
          </select>
        </label>
        <button
          className="secondary"
          disabled={!absent || nextBody.length > 20000}
          onClick={() => {
            onEdit(nextBody);
            setAbsent("");
          }}
        >
          원문 미기재로 표시
        </button>
      </details>
    </>
  ) : (
    <p role="status">{err || "공고 섹션을 확인하고 있습니다."}</p>
  );
}
