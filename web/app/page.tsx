"use client";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BriefcaseBusiness,
  Check,
  ChevronRight,
  CircleCheck,
  ClipboardList,
  FileSearch,
  FileText,
  FlaskConical,
  FolderClock,
  GraduationCap,
  Layers3,
  LayoutDashboard,
  ListChecks,
  PanelLeft,
  Plus,
  ListFilter,
  Route,
  ScanLine,
  UserRound,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Workspace, api, errorText, go, statuses, profilePaths, Platform, platforms } from "./model";
import { ProfileEditor, PostingEditor } from "./editors";
import { Review } from "./review";
import { Heading } from "./heading";
import { Catalog, CatalogDetail } from "./catalog";

const nav = [
  { key: "catalog", label: "채용공고", Icon: ListFilter },
  { key: "home", label: "대시보드", Icon: LayoutDashboard },
  { key: "profile", label: "내 프로필", Icon: UserRound },
  { key: "posting", label: "공고 분석", Icon: ScanLine },
  { key: "history", label: "분석 기록", Icon: FolderClock },
];
function Brand() {
  return (
    <div className="brand">
      <span className="mark">
        <Route size={24} strokeWidth={2.5} />
      </span>
      JobPilot <b>AI</b>
    </div>
  );
}
export default function Page() {
  const [path, setPath] = useState("catalog"),
    [menu, setMenu] = useState(false);
  const [ws, setWs] = useState<Workspace | null>(null),
    [error, setError] = useState("");
  const refresh = useCallback(async () => {
    const data = await api<Workspace>("workspace");
    setWs(data);
    setError("");
  }, []);
  useEffect(() => {
    const read = () => {
      setPath(location.hash.slice(1) || "catalog");
      setMenu(false);
      window.scrollTo(0, 0);
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  useEffect(() => {
    refresh().catch((e) => setError(errorText(e)));
  }, [path, refresh]);
  const section = path.startsWith("review/") ? "history" : path.split("/")[0];
  const label = nav.find((n) => n.key === section)?.label || "대시보드";
  return (
    <div className="shell">
      {menu && (
        <button
          className="scrim"
          aria-label="메뉴 닫기"
          onClick={() => setMenu(false)}
        />
      )}
      <aside className={menu ? "sidebar opened" : "sidebar"}>
        <a href="#home" aria-label="JobPilot AI 대시보드">
          <Brand />
        </a>
        <div className="navlabel">워크스페이스</div>
        <nav>
          {nav.map(({ key, label, Icon }) => (
            <a
              key={key}
              href={"#" + key}
              aria-current={section === key ? "page" : undefined}
              className={section === key ? "current" : ""}
            >
              <Icon size={18} />
              {label}
              {section === key && <span />}
            </a>
          ))}
        </nav>
        <div className="asidefoot">
          <span className="avatar">
            <UserRound size={19} />
          </span>
          <div>
            <strong>개발용 사용자</strong>
            <small>로컬 워크스페이스</small>
          </div>
        </div>
      </aside>
      <div className="main">
        <header className="bar">
          <button
            className="mobile icon"
            title="메뉴"
            aria-label="메뉴"
            onClick={() => setMenu(!menu)}
          >
            {menu ? <X /> : <PanelLeft />}
          </button>
          <span>워크스페이스</span>
          <ChevronRight size={14} />
          <b>{path.startsWith("review/") ? "분석 결과" : label}</b>
          <span className="local">
            <i /> 로컬 환경
          </span>
        </header>
        <main>
          {error && (
            <p role="alert" className="notice">
              {error}{" "}
              <button
                onClick={() => refresh().catch((e) => setError(errorText(e)))}
              >
                다시 연결
              </button>
            </p>
          )}
          {!ws ? (
            <p role="status">
              {error ? "연결 대기 중" : "워크스페이스를 불러오는 중…"}
            </p>
          ) : path === "catalog" ? (
            <Catalog />
          ) : path.startsWith("catalog/") ? (
            <CatalogDetail key={path.split("/")[1]} id={path.split("/")[1]} workspace={ws} openSupplement={path.endsWith("/supplement")} />
          ) : section === "profile" ? (
            <ProfileEditor
              initial={ws}
              refresh={refresh}
              category={Object.keys(profilePaths).find(
                (k) => profilePaths[k] === path.split("/")[1],
              )}
            />
          ) : path === "posting" ? (
            <PostingEditor initial={ws} refresh={refresh} />
          ) : path.startsWith("review/") ? (
            <Review key={path} id={path.split("/")[1]} openMaterials={path.endsWith("/materials")} refresh={refresh} />
          ) : path === "history" ? (
            <>
              <Heading
                title="분석 기록"
                sub="저장된 분석과 당시의 근거를 다시 확인하세요."
              />
              <History data={ws} />
            </>
          ) : (
            <Dashboard data={ws} />
          )}
        </main>
      </div>
    </div>
  );
}
function Dashboard({ data }: { data: Workspace }) {
  const total = data.history.length,
    complete = data.history.filter((h) => h.status === "done").length;
  return (
    <>
      <Heading
        title="분석 대시보드"
        sub="내 프로필과 채용공고를 한곳에서 비교하세요."
        action={
          <button className="primary" onClick={() => go("posting")}>
            <Plus size={17} />새 공고 분석
          </button>
        }
      />
      <section className="sampleband">
        <div className="bandcopy">
          <span className="sampletag">
            <FlaskConical size={13} />
            예시 워크스페이스
          </span>
          <h2>예시로 살펴보는 공고 분석</h2>
          <p>
            백엔드 개발자 공고의 필수조건과 우대사항을
            <br className="wide" /> 예시 프로필의 근거와 함께 확인해 보세요.
          </p>
          <a className="bandlink" href="#profile">
            프로필부터 시작하기 <ArrowRight size={16} />
          </a>
        </div>
        <div className="diagram" aria-hidden="true">
          <div className="diagramline" />
          <div className="sheet back">
            <BriefcaseBusiness />
            <i />
            <i />
            <i />
          </div>
          <div className="sheet front">
            <div className="docicon">
              <FileSearch size={22} />
            </div>
            <i />
            <i />
            <div className="checkline">
              <Check size={14} />
              <i />
            </div>
          </div>
          <div className="seal">
            <ListChecks size={23} />
          </div>
        </div>
      </section>
      <h2 className="sectiontitle">워크스페이스 현황</h2>
      <div className="stats">
        <Stat
          icon={GraduationCap}
          name="프로필 항목"
          value={data.items.length}
          unit="개"
          link="profile"
          color="mint"
        />
        <Stat
          icon={ClipboardList}
          name="최근 분석 요청"
          value={total}
          unit="건"
          link="history"
          color="blue"
        />
        <Stat
          icon={CircleCheck}
          name="최근 완료 분석"
          value={complete}
          unit="건"
          link="history"
          color="ochre"
        />
      </div>
      <div className="sectionhead">
        <h2>최근 분석 기록</h2>
        <a href="#history">
          전체 보기 <ChevronRight size={15} />
        </a>
      </div>
      <History data={data} limit={5} />
    </>
  );
}
function Stat({
  icon: Icon,
  name,
  value,
  unit,
  link,
  color,
}: {
  icon: LucideIcon;
  name: string;
  value: number;
  unit: string;
  link: string;
  color: string;
}) {
  return (
    <a className="stat" href={"#" + link}>
      <span className={"tile " + color}>
        <Icon size={19} />
      </span>
      <ArrowUpRight className="corner" size={15} />
      <span>{name}</span>
      <strong>
        {value}
        <small>{unit}</small>
      </strong>
    </a>
  );
}
function History({ data, limit = 50 }: { data: Workspace; limit?: number }) {
  const [filter, setFilter] = useState<"전체" | Platform>("전체");
  const entries = data.history.filter((h) => filter === "전체" || h.platform === filter).slice(0, limit);
  return (
    <div className="history">
      {limit === 50 && (
        <div className="history-filters" role="group" aria-label="플랫폼 필터">
          {(["전체", ...platforms] as const).map((p) => (
            <button key={p} aria-pressed={p === filter} onClick={() => setFilter(p)}>
              {p} <b>{p === "전체" ? data.history.length : data.history.filter((h) => h.platform === p).length}</b>
            </button>
          ))}
        </div>
      )}
      <div className="tablehead">
        <span>채용공고</span>
        <span>플랫폼</span>
        <span>상태</span>
        <span>요청일</span>
      </div>
      {!entries.length ? (
        <div className="empty">
          <span className="emptyicon">
            <Layers3 size={23} />
          </span>
          <strong>{filter === "전체" ? "아직 분석 기록이 없습니다" : `${filter} 분석 기록이 없습니다`}</strong>
          {filter === "전체" && <a href="#posting">첫 공고 입력하기 <ArrowRight size={14} /></a>}
        </div>
      ) : (
        entries.map((h) => (
          <a className="tablerow" key={h.id} href={"#review/" + h.id}>
            <b>
              <FileText size={16} />
              <span>{h.title}<small className="history-company">{h.company || "회사 정보 미확보"}</small></span>
            </b>
            <span className="history-platform">{h.platform}</span>
            <span>
              <em className={"badge " + (h.partial === "true" ? "unknown" : h.status)}>
                {h.partial === "true" ? "부분 수집" : h.partial === "false" ? (h.method === "url" ? "수집 완료" : "직접 입력") : statuses[h.status]}
              </em>
            </span>
            <time>{new Date(h.created_at).toLocaleDateString("ko-KR")}</time>
          </a>
        ))
      )}
    </div>
  );
}
