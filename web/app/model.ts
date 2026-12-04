export type Item = {
  id: string;
  category: string;
  fields: Record<string, string>;
};
export type Mode = "example" | "llm";
export const platforms = ["원티드", "사람인", "잡코리아", "잡알리오", "Lever", "기타"] as const;
export type Platform = (typeof platforms)[number];
export type PostingMethod = "paste" | "url" | "url_edited";
export const methodNames: Record<PostingMethod, string> = {
  paste: "직접 입력",
  url: "URL 수집",
  url_edited: "URL 수집 후 편집",
};
export type Status = "queued" | "running" | "done" | "failed";
export const statuses: Record<Status, string> = {
  queued: "대기",
  running: "분석 중",
  done: "완료",
  failed: "실패",
};
export type Workspace = {
  items: Item[];
  posting: {
    id: string;
    body: string;
    method: PostingMethod;
    source_url: string | null;
    original_body?: string | null;
  } | null;
  history: {
    id: string;
    title: string;
    mode: Mode;
    status: Status;
    platform: Platform;
    method: PostingMethod;
    partial: "true" | "false" | null;
    company: string | null;
    created_at: string;
  }[];
  categories: Record<string, string[]>;
  llm_enabled: boolean;
  llm_notice?: string;
  example: { items: Item[]; body: string };
};
export type Citation = { item_id: string; field: string; quote: string };
type ReportLink = { line: number; ref: string };
type ProfileReportLink = ReportLink & { evidence: Citation[] };
export type Insights = {
  work_notes: (ReportLink & {interpretation: string; uncertainty: string; connection_limit: string})[];
  highlights: (ProfileReportLink & {title: string; why: string; missing: string})[];
  priorities: (ProfileReportLink & {kind: string; current: string; missing: string; next_step: string})[];
  interview: (ProfileReportLink & {question: string; why: string; preparation: string})[];
  employer: (ReportLink & {question: string; why: string})[];
};
export type Evidence = {
  section?: string;
  id?: string;
  description: string;
  kind: string;
  line: number;
  quote: string;
  evidence: Citation[];
};
export type Condition = Evidence & {
  question?: string;
  id: string;
  verdict: string;
  reason: string;
  follow_up: string;
};
export type Origin = { name: string; page: number | null; line: number; ocr: boolean; url: string | null; image_region?: number[] | null };
export type Coverage = { duties: boolean; qualifications: boolean; incomplete: boolean };
export type Materials = {
  url_status: string;
  origins: Record<string, Origin[]>;
  roles: string[];
  role: string | null;
  role_required: boolean;
  role_unresolved?: boolean;
  coverage?: Coverage | null;
  omitted_sections?: string[] | null;
  conflicts: { field: string; values: { quote: string; origin: Origin }[] }[];
  issues: { name: string; status: string; reason: string }[];
  unclassified: string[];
  files: {
    name: string; kind: string; format: string; url: string | null;
    confirmed: boolean;
    review_only?: boolean;
    page_total?: number;
    limit_reason?: string | null;
    pages: { number: number; method: string; complete: boolean; read: boolean }[];
  }[];
};
export type Analysis = {
  reanalysis_needed?: boolean;
  profile_changed?: boolean;
  profile_saved_at?: string | null;
  source_url: string | null;
  source_manual?: boolean;
  parent_id?: string | null;
  catalog_id?: string | null;
  materials?: Materials;
  changes?: {
    sources_added?: string[];
    added: string[];
    removed: string[];
    changed: { quote: string; before: string; after: string }[];
    match_before: number | null;
    match_after: number | null;
  };
  platform: Platform;
  method: PostingMethod;
  id: string;
  mode: Mode;
  body: string;
  model?: string;
  created_at?: string;
  profile: Item[];
  as_of: string;
  status: Status;
  attempts: number;
  error: string | null;
  result: {
    version?: number;
    insights?: Insights;
    verification_only?: boolean;
    career_months?: Record<string, number>;
    document?: PostingDocument;
    match?: {
      direct: number;
      total: number;
      percent: number | null;
      hold: string;
    };
    distribution?: Record<string, Record<string, number>>;
    actions?: {
      group: string;
      ref: string;
      category: string;
      reason: string;
      action: string;
      title?: string;
    }[];
    conditions: Condition[];
    relevance: Evidence[];
    counts: Record<string, number>;
    summary: string;
  } | null;
};
export function sectionValue(doc: PostingDocument | undefined, name: string) {
  const section = doc?.sections.find((part) => part.name === name);
  return section && (section.state === "수집됨" || section.state === "사용자 입력")
    ? section.rows[0]?.quote
    : undefined;
}
export type PostingDocument = {
  sections: {
    name: string;
    state: string;
    rows: { line: number; quote: string }[];
  }[];
  missing: string[];
  partial: boolean;
};
export const profilePaths: Record<string, string> = {
  경력: "career",
  프로젝트: "projects",
  기술스택: "skills",
  자격증: "certificates",
  학력: "education",
};
export async function api<T>(
  path: string,
  method = "GET",
  payload?: unknown,
): Promise<T> {
  const res = await fetch("/api/" + path, {
    method,
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => null);
    throw new Error(
      typeof error?.detail === "string"
        ? error.detail
        : "요청에 실패했습니다. 다시 시도하세요.",
    );
  }
  return res.json();
}
export function go(path: string) {
  window.location.hash = path;
}
export function errorText(error: unknown) {
  return error instanceof Error ? error.message : "다시 시도하세요.";
}
