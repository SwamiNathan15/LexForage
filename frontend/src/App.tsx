import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  CircleAlert,
  Clock3,
  FileSearch,
  FolderOpen,
  LayoutDashboard,
  KeyRound,
  LoaderCircle,
  LogOut,
  Menu,
  Scale,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  API_DOCS_URL,
  logoutUser,
  setAccessToken,
  getAnalysis,
  getHealth,
  getRegulations,
  type AuthUser,
  type AnalysisResponse,
  type HealthResponse,
  type Regulation,
  type RegulationListResponse,
} from "./api";
import { AnalysisPanel } from "./components/AnalysisPanel";
import { AccountPanel } from "./components/AccountPanel";
import { AuthPanel } from "./components/AuthPanel";
import { LibraryPanel } from "./components/LibraryPanel";
import { TeamPanel } from "./components/TeamPanel";
import "./App.css";

type WorkspacePage = "overview" | "analysis" | "library" | "team" | "account";

interface RecentAnalysis {
  analysisId: string;
  productName: string;
  status: AnalysisResponse["analysis_status"];
  createdAt: string;
}

type WorkspaceLoad = [
  PromiseSettledResult<HealthResponse>,
  PromiseSettledResult<RegulationListResponse>,
];

const pageTitles: Record<WorkspacePage, string> = {
  overview: "Overview",
  analysis: "Feature analysis",
  library: "Legal library",
  team: "Team access",
  account: "My account",
};

function App() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [page, setPage] = useState<WorkspacePage>("overview");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [regulations, setRegulations] = useState<Regulation[]>([]);
  const [recentAnalyses, setRecentAnalyses] = useState<RecentAnalysis[]>([]);
  const [latestAnalysis, setLatestAnalysis] = useState<AnalysisResponse | null>(
    null,
  );
  const [workspaceError, setWorkspaceError] = useState("");
  const [loadingWorkspace, setLoadingWorkspace] = useState(true);
  const [loadingAnalysisId, setLoadingAnalysisId] = useState("");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const fetchWorkspace = useCallback(
    () => Promise.allSettled([getHealth(), getRegulations()] as const),
    [],
  );
  const applyWorkspaceResults = useCallback(
    ([healthResult, regulationResult]: WorkspaceLoad) => {
      const problems: string[] = [];
      if (healthResult.status === "fulfilled") {
        setHealth(healthResult.value);
      } else {
        problems.push(
          healthResult.reason instanceof Error
            ? healthResult.reason.message
            : "The backend health check failed.",
        );
      }

      if (regulationResult.status === "fulfilled") {
        setRegulations(regulationResult.value.regulations);
      } else {
        problems.push(
          regulationResult.reason instanceof Error
            ? regulationResult.reason.message
            : "Could not load the regulation library.",
        );
      }

      setWorkspaceError(problems.join(" "));
      setLoadingWorkspace(false);
    },
    [],
  );
  const refreshWorkspace = useCallback(async () => {
    applyWorkspaceResults(await fetchWorkspace());
  }, [applyWorkspaceResults, fetchWorkspace]);

  useEffect(() => {
    if (!user) return;
    let active = true;
    void fetchWorkspace().then((results) => {
      if (active) applyWorkspaceResults(results);
    });
    return () => {
      active = false;
    };
  }, [applyWorkspaceResults, fetchWorkspace, user]);

  useEffect(() => {
    const handleUnauthorized = () => {
      setUser(null);
      setPage("overview");
    };
    window.addEventListener("lexforge:unauthorized", handleUnauthorized);
    return () =>
      window.removeEventListener("lexforge:unauthorized", handleUnauthorized);
  }, []);

  const navigation = useMemo(
    () => {
      const items: { key: WorkspacePage; label: string; icon: typeof Users }[] = [
        { key: "overview" as const, label: "Overview", icon: LayoutDashboard },
        { key: "analysis" as const, label: "Analyze a feature", icon: FileSearch },
        { key: "library" as const, label: "Legal library", icon: FolderOpen },
        { key: "account" as const, label: "My account", icon: KeyRound },
      ];
      if (user?.role === "admin") {
        items.push({ key: "team", label: "Team access", icon: Users });
      }
      return items;
    },
    [user?.role],
  );

  const recordAnalysis = (analysis: AnalysisResponse) => {
    setLatestAnalysis(analysis);
    setRecentAnalyses((current) =>
      [
        {
          analysisId: analysis.analysis_id,
          productName: analysis.feature_analysis.product_name,
          status: analysis.analysis_status,
          createdAt: new Date().toISOString(),
        },
        ...current.filter((item) => item.analysisId !== analysis.analysis_id),
      ].slice(0, 6),
    );
  };

  const openSavedAnalysis = async (analysisId: string) => {
    setLoadingAnalysisId(analysisId);
    setWorkspaceError("");
    try {
      const saved = await getAnalysis(analysisId);
      setLatestAnalysis(saved);
      setPage("analysis");
      setMobileNavOpen(false);
    } catch (error) {
      setWorkspaceError(
        error instanceof ApiError
          ? error.message
          : "Could not load the saved analysis.",
      );
    } finally {
      setLoadingAnalysisId("");
    }
  };

  const changePage = (nextPage: WorkspacePage) => {
    setPage(nextPage);
    setMobileNavOpen(false);
  };

  const reloadWorkspace = () => {
    setLoadingWorkspace(true);
    void refreshWorkspace();
  };

  const handleAuthenticated = (authenticatedUser: AuthUser) => {
    setLoadingWorkspace(true);
    setUser(authenticatedUser);
  };

  const clearLocalSession = () => {
    setAccessToken(null);
    setUser(null);
    setHealth(null);
    setRegulations([]);
    setLatestAnalysis(null);
    setPage("overview");
    setLoadingWorkspace(false);
  };

  const signOut = async () => {
    try {
      await logoutUser();
    } catch (error) {
      setWorkspaceError(
        error instanceof ApiError
          ? error.message
          : "The session could not be revoked by the server.",
      );
    } finally {
      clearLocalSession();
    }
  };

  if (!user) {
    return <AuthPanel onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="app-shell">
      {mobileNavOpen && (
        <button
          aria-label="Close navigation"
          className="mobile-backdrop"
          onClick={() => setMobileNavOpen(false)}
          type="button"
        />
      )}
      <aside className={`sidebar${mobileNavOpen ? " sidebar-open" : ""}`}>
        <div className="brand-lockup">
          <div className="brand-mark">
            <Scale size={19} strokeWidth={2.25} />
          </div>
          <div>
            <span className="brand-name">LexForge</span>
            <span className="brand-caption">REGULATORY INTELLIGENCE</span>
          </div>
          <button
            aria-label="Close navigation"
            className="sidebar-close"
            onClick={() => setMobileNavOpen(false)}
            type="button"
          >
            <X size={18} />
          </button>
        </div>

        <div className="workspace-switcher">
          <div className="workspace-avatar">L</div>
          <div className="workspace-copy">
            <span>{user.role === "admin" ? "Administrator" : "Analyst"}</span>
            <strong>{user.email}</strong>
          </div>
          <ChevronRight className="workspace-chevron" size={15} />
        </div>

        <div className="sidebar-section-label">WORKSPACE</div>
        <nav aria-label="Main navigation" className="sidebar-nav">
          {navigation.map(({ key, label, icon: Icon }) => (
            <button
              aria-current={page === key ? "page" : undefined}
              className={`nav-item${page === key ? " nav-item-active" : ""}`}
              key={key}
              onClick={() => changePage(key)}
              type="button"
            >
              <Icon size={17} strokeWidth={1.9} />
              <span>{label}</span>
              {key === "library" && regulations.length > 0 && (
                <span className="nav-count">{regulations.length}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-section-label services-label">SYSTEM STATUS</div>
        <div className="service-list">
          <ServiceStatus
            label="API server"
            status={health?.status ?? "checking"}
            loading={!health && loadingWorkspace}
          />
          <ServiceStatus
            label="SQLite database"
            status={health?.database_status ?? "checking"}
            loading={!health && loadingWorkspace}
          />
          <ServiceStatus
            label="Vector database"
            status={health?.vector_database_status ?? "checking"}
            loading={!health && loadingWorkspace}
          />
          <ServiceStatus
            label="LLM provider"
            status={
              health?.llm.configured
                ? `${health.llm.provider} ready`
                : health
                  ? "not configured"
                  : "checking"
            }
            loading={!health && loadingWorkspace}
          />
        </div>

        <div className="sidebar-bottom">
          <div className="sidebar-note">
            <ShieldCheck size={17} />
            <div>
              <strong>Evidence before conclusions</strong>
              <span>Every legal result is linked to source text.</span>
            </div>
          </div>
          <a
            className="api-doc-link"
            href={API_DOCS_URL}
            rel="noreferrer"
            target="_blank"
          >
            API documentation
            <ArrowUpRight size={14} />
          </a>
        </div>
      </aside>

      <main className="main-shell">
        <header className="topbar">
          <button
            aria-label="Open navigation"
            className="mobile-menu-button"
            onClick={() => setMobileNavOpen(true)}
            type="button"
          >
            <Menu size={19} />
          </button>
          <div className="breadcrumb">
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>{pageTitles[page]}</strong>
          </div>
          <div className="topbar-actions">
            <div className="live-status">
              <span
                className={`live-indicator${
                  health?.status === "healthy" ? " online" : ""
                }`}
              />
              {health?.status === "healthy" ? "System operational" : "Connecting"}
            </div>
            <button
              aria-label="Refresh backend status and legal library"
              className="refresh-button"
              disabled={loadingWorkspace}
              onClick={reloadWorkspace}
              type="button"
            >
              {loadingWorkspace ? (
                <LoaderCircle className="spin" size={17} />
              ) : (
                <Activity size={17} />
              )}
            </button>
            <div className="user-avatar" title={user.email}>
              {user.email.slice(0, 1).toUpperCase()}
            </div>
            <button
              aria-label="Sign out"
              className="refresh-button sign-out-button"
              onClick={() => void signOut()}
              title="Sign out"
              type="button"
            >
              <LogOut size={16} />
            </button>
          </div>
        </header>

        <div className="page-content">
          {workspaceError && (
            <div className="workspace-alert" role="alert">
              <CircleAlert size={17} />
              <span>{workspaceError}</span>
              <button onClick={reloadWorkspace} type="button">
                Retry
              </button>
            </div>
          )}

          {page === "overview" && (
            <OverviewPage
              health={health}
              latestAnalysis={latestAnalysis}
              loadingAnalysisId={loadingAnalysisId}
              onAnalyze={() => changePage("analysis")}
              onOpenAnalysis={(id) => void openSavedAnalysis(id)}
              onOpenLibrary={() => changePage("library")}
              recentAnalyses={recentAnalyses}
              regulations={regulations}
            />
          )}
          {page === "analysis" && (
            <AnalysisPanel
              health={health}
              initialResult={latestAnalysis}
              onAnalysisComplete={recordAnalysis}
              regulations={regulations}
            />
          )}
          {page === "library" && (
            <LibraryPanel onRefresh={refreshWorkspace} regulations={regulations} />
          )}
          {page === "team" && user.role === "admin" && (
            <TeamPanel currentUserId={user.id} />
          )}
          {page === "account" && (
            <AccountPanel onPasswordChanged={clearLocalSession} />
          )}
        </div>

        <footer className="app-footer">
          <span>LEXFORGE · REGULATORY CONFLICT RESOLVER</span>
          <span>AI-assisted research · Human review required</span>
        </footer>
      </main>
    </div>
  );
}

function ServiceStatus({
  label,
  status,
  loading,
}: {
  label: string;
  status: string;
  loading: boolean;
}) {
  const unavailable =
    status === "not configured" || status.includes("unavailable");
  const healthy =
    !loading && !unavailable && !status.includes("error") && status !== "checking";
  return (
    <div className="service-status">
      <span
        className={`service-dot${healthy ? " service-healthy" : ""}${
          unavailable ? " service-warning" : ""
        }`}
      />
      <span className="service-label">{label}</span>
      <span className="service-value">
        {loading ? <LoaderCircle className="spin" size={11} /> : status}
      </span>
    </div>
  );
}

function OverviewPage({
  health,
  regulations,
  recentAnalyses,
  latestAnalysis,
  loadingAnalysisId,
  onAnalyze,
  onOpenLibrary,
  onOpenAnalysis,
}: {
  health: HealthResponse | null;
  regulations: Regulation[];
  recentAnalyses: RecentAnalysis[];
  latestAnalysis: AnalysisResponse | null;
  loadingAnalysisId: string;
  onAnalyze: () => void;
  onOpenLibrary: () => void;
  onOpenAnalysis: (id: string) => void;
}) {
  return (
    <div className="page-stack overview-page">
      <header className="page-heading overview-heading">
        <div>
          <div className="eyebrow">REGULATORY OPERATIONS</div>
          <h1>Workspace overview</h1>
          <p>Your regulatory analysis workspace is ready.</p>
        </div>
        <button className="button button-primary" onClick={onAnalyze} type="button">
          <FileSearch size={16} />
          New feature analysis
        </button>
      </header>

      <section className="welcome-banner">
        <div className="welcome-content">
          <span className="welcome-kicker">
            <span className="welcome-sparkle">✦</span>
            CROSS-JURISDICTIONAL INTELLIGENCE
          </span>
          <h2>Understand where regulations meet your product.</h2>
          <p>
            Analyze a feature against your indexed legal sources. LexForge
            surfaces potential obligations and conflicts with traceable evidence.
          </p>
          <button className="welcome-action" onClick={onAnalyze} type="button">
            Start an analysis
            <ArrowRight size={16} />
          </button>
        </div>
        <div aria-hidden="true" className="welcome-art">
          <div className="orbit orbit-one" />
          <div className="orbit orbit-two" />
          <div className="orbit orbit-three" />
          <div className="art-center">
            <Scale size={35} strokeWidth={1.5} />
          </div>
          <span className="orbit-node node-a">EU</span>
          <span className="orbit-node node-b">US</span>
          <span className="orbit-node node-c">IN</span>
          <span className="orbit-node node-d">UK</span>
        </div>
        <div className="welcome-glow" />
      </section>

      <section aria-label="Workspace metrics" className="metric-grid">
        <MetricCard
          icon={<BookOpen size={18} />}
          iconClass="metric-purple"
          label="Indexed regulations"
          value={String(regulations.length)}
          note={
            regulations.length === 0
              ? "Build your legal library"
              : "Available for analysis"
          }
        />
        <MetricCard
          icon={<FileSearch size={18} />}
          iconClass="metric-blue"
          label="Analyses this session"
          value={String(recentAnalyses.length)}
          note="Saved in the active session"
        />
        <MetricCard
          icon={<Scale size={18} />}
          iconClass="metric-amber"
          label="Potential conflicts"
          value={String(latestAnalysis?.conflicts.length ?? 0)}
          note={
            latestAnalysis
              ? "From the latest analysis"
              : "Run an analysis to review"
          }
        />
        <MetricCard
          icon={<ShieldCheck size={18} />}
          iconClass="metric-green"
          label="Citation checks"
          value={String(
            latestAnalysis?.citation_validation.validated_citation_count ?? 0,
          )}
          note={
            latestAnalysis
              ? `${latestAnalysis.citation_validation.status.replaceAll("_", " ")} status`
              : "Deterministic source checks"
          }
        />
      </section>

      <section className="overview-lower-grid">
        <div className="panel recent-panel">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">SESSION ACTIVITY</span>
              <h2>Recent analyses</h2>
            </div>
            <button className="subtle-link" onClick={onAnalyze} type="button">
              New analysis <ArrowRight size={14} />
            </button>
          </div>
          {recentAnalyses.length === 0 ? (
            <div className="empty-activity">
              <div className="empty-activity-icon">
                <Clock3 size={19} />
              </div>
              <strong>No analyses yet</strong>
              <p>
                Your recent runs will appear here for this browser session.
                Results are stored in the backend.
              </p>
              <button
                className="button button-secondary"
                onClick={onAnalyze}
                type="button"
              >
                Create first analysis
              </button>
            </div>
          ) : (
            <div className="recent-list">
              {recentAnalyses.map((analysis) => (
                <button
                  className="recent-row"
                  disabled={loadingAnalysisId === analysis.analysisId}
                  key={analysis.analysisId}
                  onClick={() => onOpenAnalysis(analysis.analysisId)}
                  type="button"
                >
                  <span className="recent-doc-icon">
                    <FileSearch size={17} />
                  </span>
                  <span className="recent-copy">
                    <strong>{analysis.productName}</strong>
                    <small>
                      {new Date(analysis.createdAt).toLocaleString()} ·{" "}
                      {analysis.analysisId.slice(0, 8)}
                    </small>
                  </span>
                  <span className={`status-pill small-status ${analysis.status}`}>
                    <span className="status-dot" />
                    {analysis.status.replaceAll("_", " ")}
                  </span>
                  {loadingAnalysisId === analysis.analysisId ? (
                    <LoaderCircle className="spin recent-arrow" size={16} />
                  ) : (
                    <ArrowRight className="recent-arrow" size={16} />
                  )}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="side-stack">
          <div className="panel library-summary">
            <div className="section-title-row">
              <div>
                <span className="eyebrow">SOURCE KNOWLEDGE</span>
                <h2>Your legal library</h2>
              </div>
              <div className="library-summary-icon">
                <BookOpen size={18} />
              </div>
            </div>
            {regulations.length === 0 ? (
              <>
                <p className="summary-copy">
                  Add statutes to ground your feature reviews in exact legal text.
                </p>
                <button
                  className="summary-action"
                  onClick={onOpenLibrary}
                  type="button"
                >
                  Add a regulation <ArrowRight size={15} />
                </button>
              </>
            ) : (
              <>
                <div className="library-summary-stat">
                  <strong>{regulations.length}</strong>
                  <span>
                    {regulations.length === 1 ? "regulation" : "regulations"} indexed
                  </span>
                </div>
                <div className="jurisdiction-mini-list">
                  {[...new Set(regulations.map((item) => item.jurisdiction))]
                    .slice(0, 4)
                    .map((item) => (
                      <span key={item}>{item}</span>
                    ))}
                </div>
                <button
                  className="summary-action"
                  onClick={onOpenLibrary}
                  type="button"
                >
                  Manage legal library <ArrowRight size={15} />
                </button>
              </>
            )}
          </div>

          <div className="panel service-summary">
            <div className="section-title-row">
              <div>
                <span className="eyebrow">PLATFORM</span>
                <h2>System health</h2>
              </div>
              <div className="health-icon">
                <Activity size={17} />
              </div>
            </div>
            <HealthSummaryRow
              label="Backend"
              ok={health?.status === "healthy"}
              value={health?.status ?? "Connecting"}
            />
            <HealthSummaryRow
              label="SQLite"
              ok={health?.database_status === "connected"}
              value={health?.database_status ?? "Connecting"}
            />
            <HealthSummaryRow
              label="Vector search"
              ok={health?.vector_database_status === "connected"}
              value={health?.vector_database_status ?? "Connecting"}
            />
            <HealthSummaryRow
              label="LLM provider"
              ok={health?.llm.configured ?? false}
              value={
                health?.llm.configured
                  ? `${health.llm.provider} ready`
                  : health
                    ? "Setup needed"
                    : "Connecting"
              }
            />
          </div>
        </div>
      </section>

      <div className="disclaimer-strip">
        <ShieldCheck size={16} />
        <span>
          Legal outputs are AI-assisted research for human review—not legal advice.
          Relevance does not establish legal applicability.
        </span>
      </div>
    </div>
  );
}

function MetricCard({
  icon,
  iconClass,
  label,
  value,
  note,
}: {
  icon: ReactNode;
  iconClass: string;
  label: string;
  value: string;
  note: string;
}) {
  return (
    <article className="metric-card">
      <div className="metric-top">
        <span className={`metric-icon ${iconClass}`}>{icon}</span>
        <span aria-hidden="true" className="metric-trend">
          <ArrowUpRight size={14} />
        </span>
      </div>
      <span className="metric-label">{label}</span>
      <strong className="metric-value">{value}</strong>
      <span className="metric-note">{note}</span>
    </article>
  );
}

function HealthSummaryRow({
  label,
  value,
  ok,
}: {
  label: string;
  value: string;
  ok: boolean;
}) {
  return (
    <div className="health-summary-row">
      <span className={`health-dot${ok ? " ok" : ""}`} />
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export default App;
