"use client";

import { useEffect, useMemo, useState } from "react";
import type { FormEvent, CSSProperties } from "react";
import {
  Activity,
  AlertCircle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  ExternalLink,
  FileSearch,
  GitBranch,
  LayoutDashboard,
  Loader2,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  Workflow,
  X,
  Zap,
  LockKeyhole,
  Globe,
  Clock3,
  GitCommitHorizontal,
} from "lucide-react";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001"
).replace(/\/$/, "");

type ApiState = "checking" | "online" | "offline";
type ResultValue =
  | Record<string, unknown>
  | unknown[]
  | string
  | number
  | boolean
  | null;

type GitHubRepository = {
  id: number;
  owner: string;
  name: string;
  full_name: string;
  private: boolean;
  html_url: string;
};

type WorkflowRun = {
  id: number;
  name: string;
  display_title?: string | null;
  status: string;
  conclusion?: string | null;
  html_url: string;
  created_at?: string | null;
  updated_at?: string | null;
  head_branch?: string | null;
  head_sha?: string | null;
};

type FindingEvidence = {
  line_number: number;
  excerpt: string;
  rule_id: string;
};

type Finding = {
  category: string;
  probable_root_cause: string;
  confidence: number;
  evidence: FindingEvidence[];
  limitations: string;
};

type WorkflowAnalysis = {
  repository: string;
  workflow_run: WorkflowRun;
  log_files_processed: string[];
  analysis: {
    line_count: number;
    secrets_redacted: boolean;
    findings: Finding[];
    analysis_method?: string;
  };
};

const navigation = [
  { label: "Overview", icon: LayoutDashboard },
  { label: "Analyze logs", icon: FileSearch },
  { label: "Repositories", icon: GitBranch },
  { label: "Workflows", icon: Workflow },
  { label: "Investigations", icon: Search },
];

const management = [
  { label: "Approvals", icon: ShieldCheck },
  { label: "Audit logs", icon: BookOpen },
  { label: "Settings", icon: Activity },
];

const starterLogs = `2026-12-05T08:14:21Z INFO  Starting CI pipeline
2026-12-05T08:14:22Z INFO  Installing dependencies
2026-12-05T08:14:28Z ERROR Could not resolve dependency: example-package==4.2.0
2026-12-05T08:14:28Z ERROR No matching distribution found
2026-12-05T08:14:29Z ERROR Process completed with exit code 1`;

const panelStyle: CSSProperties = {
  background: "rgba(15, 23, 42, 0.58)",
  border: "1px solid rgba(148, 163, 184, 0.14)",
  borderRadius: 16,
  padding: 20,
  minWidth: 0,
};

const mutedText: CSSProperties = {
  color: "#94a3b8",
  fontSize: 13,
};

const selectStyle: CSSProperties = {
  width: "100%",
  minWidth: 220,
  maxWidth: 420,
  padding: "11px 13px",
  borderRadius: 10,
  color: "#e2e8f0",
  background: "#111c2e",
  border: "1px solid rgba(148,163,184,.22)",
  outline: "none",
};

function pretty(value: ResultValue) {
  if (typeof value === "string") return value;
  return JSON.stringify(value, null, 2);
}

function getMessage(value: ResultValue) {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const record = value as Record<string, unknown>;
    const candidate =
      record.message ?? record.detail ?? record.error ?? record.summary;

    if (typeof candidate === "string") return candidate;

    if (Array.isArray(candidate)) {
      return candidate
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as { msg: unknown }).msg);
          }
          return String(item);
        })
        .join("; ");
    }
  }

  return "";
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });

  const body = (await response.json().catch(() => null)) as ResultValue;

  if (!response.ok) {
    const detail = getMessage(body);
    throw new Error(
      detail || `API request failed with status ${response.status}.`
    );
  }

  return body as T;
}

function formatDate(value?: string | null) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function statusLabel(run: WorkflowRun) {
  return run.conclusion || run.status || "unknown";
}

function statusColor(status: string) {
  const normalized = status.toLowerCase();

  if (normalized === "success") return "#34d399";
  if (normalized === "failure" || normalized === "timed_out") return "#fb7185";
  if (
    normalized === "in_progress" ||
    normalized === "queued" ||
    normalized === "waiting"
  ) {
    return "#fbbf24";
  }

  return "#94a3b8";
}

function titleCase(value: string) {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function Home() {
  const [activeNav, setActiveNav] = useState("Overview");
  const [apiState, setApiState] = useState<ApiState>("checking");
  const [logInput, setLogInput] = useState("");
  const [result, setResult] = useState<ResultValue>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [checkedAt, setCheckedAt] = useState("");

  const [repositories, setRepositories] = useState<GitHubRepository[]>([]);
  const [repositoriesLoading, setRepositoriesLoading] = useState(false);
  const [repositoriesError, setRepositoriesError] = useState("");
  const [selectedRepo, setSelectedRepo] = useState("");
  const [workflowRuns, setWorkflowRuns] = useState<WorkflowRun[]>([]);
  const [workflowsLoading, setWorkflowsLoading] = useState(false);
  const [workflowsError, setWorkflowsError] = useState("");
  const [workflowFilter, setWorkflowFilter] = useState("all");
  const [selectedRun, setSelectedRun] = useState<WorkflowRun | null>(null);
  const [workflowAnalysis, setWorkflowAnalysis] =
    useState<WorkflowAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState("");

  async function checkApi() {
    setApiState("checking");

    try {
      await apiRequest<Record<string, unknown>>("/health");
      setApiState("online");
      setCheckedAt(new Date().toLocaleTimeString());
    } catch {
      setApiState("offline");
      setCheckedAt(new Date().toLocaleTimeString());
    }
  }

  async function loadRepositories() {
    setRepositoriesLoading(true);
    setRepositoriesError("");

    try {
      const data = await apiRequest<{
        repositories: GitHubRepository[];
        page: number;
        per_page: number;
      }>("/api/v1/github/repositories?page=1&per_page=100");

      setRepositories(data.repositories || []);

      if (
        data.repositories?.length &&
        !data.repositories.some((repo) => repo.full_name === selectedRepo)
      ) {
        setSelectedRepo(data.repositories[0].full_name);
      }
    } catch (cause) {
      setRepositoriesError(
        cause instanceof Error
          ? cause.message
          : "Could not load GitHub repositories."
      );
    } finally {
      setRepositoriesLoading(false);
    }
  }

  async function loadWorkflowRuns(repositoryName = selectedRepo) {
    if (!repositoryName) {
      setWorkflowRuns([]);
      return;
    }

    const repository = repositories.find(
      (item) => item.full_name === repositoryName
    );

    const [ownerFromName, repoFromName] = repositoryName.split("/");
    const owner = repository?.owner || ownerFromName;
    const repo = repository?.name || repoFromName;

    if (!owner || !repo) {
      setWorkflowsError("Select a valid repository first.");
      return;
    }

    setWorkflowsLoading(true);
    setWorkflowsError("");
    setWorkflowAnalysis(null);
    setSelectedRun(null);
    setAnalysisError("");

    try {
      const data = await apiRequest<{
        workflow_runs: WorkflowRun[];
        total_count: number;
        page: number;
        per_page: number;
      }>(
        `/api/v1/github/repositories/${encodeURIComponent(
          owner
        )}/${encodeURIComponent(repo)}/workflow-runs?page=1&per_page=100`
      );

      setWorkflowRuns(data.workflow_runs || []);
    } catch (cause) {
      setWorkflowsError(
        cause instanceof Error
          ? cause.message
          : "Could not load workflow runs."
      );
      setWorkflowRuns([]);
    } finally {
      setWorkflowsLoading(false);
    }
  }

  async function investigateWorkflow(run: WorkflowRun) {
    if (!selectedRepo) return;

    const repository = repositories.find(
      (item) => item.full_name === selectedRepo
    );
    const [ownerFromName, repoFromName] = selectedRepo.split("/");
    const owner = repository?.owner || ownerFromName;
    const repo = repository?.name || repoFromName;

    if (!owner || !repo) {
      setAnalysisError("Select a valid repository first.");
      return;
    }

    setSelectedRun(run);
    setWorkflowAnalysis(null);
    setAnalysisError("");
    setAnalysisLoading(true);
    setActiveNav("Investigations");

    try {
      const data = await apiRequest<WorkflowAnalysis>(
        `/api/v1/github/repositories/${encodeURIComponent(
          owner
        )}/${encodeURIComponent(repo)}/workflow-runs/${run.id}/analysis`
      );

      setWorkflowAnalysis(data);
    } catch (cause) {
      setAnalysisError(
        cause instanceof Error
          ? cause.message
          : "Could not analyze this workflow run."
      );
    } finally {
      setAnalysisLoading(false);
    }
  }

  useEffect(() => {
    void checkApi();
  }, []);

  useEffect(() => {
    if (
      (activeNav === "Repositories" ||
        activeNav === "Workflows" ||
        activeNav === "Investigations") &&
      repositories.length === 0 &&
      !repositoriesLoading &&
      !repositoriesError
    ) {
      void loadRepositories();
    }
    // Load repositories when the user first opens a GitHub-backed section.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeNav]);

  useEffect(() => {
    if (
      (activeNav === "Workflows" || activeNav === "Investigations") &&
      selectedRepo
    ) {
      void loadWorkflowRuns(selectedRepo);
    }
    // Refresh workflow data when the selected repository or section changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeNav, selectedRepo]);

  async function analyzeLogs(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!logInput.trim()) {
      setError("Paste CI/CD logs before starting an investigation.");
      return;
    }

    setLoading(true);
    setError("");
    setResult(null);
    setActiveNav("Analyze logs");

    try {
      const body = await apiRequest<ResultValue>("/api/v1/analyze-logs", {
        method: "POST",
        body: JSON.stringify({ logs: logInput.trim() }),
      });

      setResult(body);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not reach the DevTrace API. Confirm that the backend is running on port 8001."
      );
    } finally {
      setLoading(false);
    }
  }

  const resultText = useMemo(
    () => (result === null ? "" : pretty(result)),
    [result]
  );

  const selectedRepository = repositories.find(
    (repo) => repo.full_name === selectedRepo
  );

  const filteredRuns = workflowRuns.filter((run) => {
    if (workflowFilter === "all") return true;
    if (workflowFilter === "failed") return run.conclusion === "failure";
    if (workflowFilter === "successful") return run.conclusion === "success";
    if (workflowFilter === "running") return run.status === "in_progress";
    return true;
  });

  const openGitHubRepository = (url: string) => {
    window.open(url, "_blank", "noopener,noreferrer");
  };

  const renderRepositoryPicker = () => (
    <div style={{ display: "grid", gap: 8, maxWidth: 520 }}>
      <label
        htmlFor="repository-picker"
        style={{ ...mutedText, fontWeight: 700, letterSpacing: ".08em" }}
      >
        SELECT REPOSITORY
      </label>
      <select
        id="repository-picker"
        value={selectedRepo}
        onChange={(event) => {
          setSelectedRepo(event.target.value);
          setWorkflowRuns([]);
          setWorkflowAnalysis(null);
          setSelectedRun(null);
          setAnalysisError("");
        }}
        style={selectStyle}
        disabled={repositoriesLoading || repositories.length === 0}
      >
        {repositories.length === 0 ? (
          <option value="">No repositories loaded</option>
        ) : (
          repositories.map((repo) => (
            <option key={repo.id} value={repo.full_name}>
              {repo.full_name}
            </option>
          ))
        )}
      </select>
    </div>
  );

  const renderLoadError = (message: string, retry: () => void) => (
    <div className="error-banner" style={{ marginTop: 16 }}>
      <AlertCircle size={16} />
      <span style={{ flex: 1 }}>{message}</span>
      <button type="button" className="subtle-button" onClick={retry}>
        <RefreshCw size={13} />
        Retry
      </button>
    </div>
  );

  const renderGitHubPageHeader = (
    eyebrow: string,
    title: string,
    description: string,
    onRefresh: () => void,
    isLoading: boolean
  ) => (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-end",
        gap: 20,
        flexWrap: "wrap",
        marginBottom: 26,
      }}
    >
      <div>
        <div className="eyebrow">
          <span className="eyebrow-line" />
          {eyebrow}
        </div>
        <h1 style={{ margin: "12px 0 8px", fontSize: 34 }}>{title}</h1>
        <p className="page-description" style={{ maxWidth: 650 }}>
          {description}
        </p>
      </div>
      <button
        type="button"
        className="subtle-button"
        onClick={onRefresh}
        disabled={isLoading}
      >
        {isLoading ? (
          <Loader2 size={14} className="spin" />
        ) : (
          <RefreshCw size={14} />
        )}
        Refresh
      </button>
    </div>
  );

  const renderRepositoriesPage = () => (
    <>
      {renderGitHubPageHeader(
        "GITHUB INTEGRATION",
        "Repositories",
        "Browse repositories accessible to your configured GitHub token. DevTrace only reads repository metadata and workflow data.",
        () => void loadRepositories(),
        repositoriesLoading
      )}

      {repositoriesError &&
        renderLoadError(repositoriesError, () => void loadRepositories())}

      {repositoriesLoading && repositories.length === 0 ? (
        <div className="panel" style={{ ...panelStyle, padding: 28 }}>
          <div className="loading-state">
            <Loader2 size={18} className="spin" />
            <div>
              <strong>Loading GitHub repositories</strong>
              <span>Fetching repositories from your configured token...</span>
            </div>
          </div>
        </div>
      ) : repositories.length === 0 && !repositoriesError ? (
        <div className="panel" style={panelStyle}>
          <div style={{ display: "flex", gap: 14, alignItems: "center" }}>
            <div className="panel-icon">
              <GitBranch size={18} />
            </div>
            <div>
              <h3 style={{ margin: 0 }}>No repositories found</h3>
              <p style={{ ...mutedText, marginBottom: 0 }}>
                Check that DEVTRACE_GITHUB_TOKEN is configured and has access
                to at least one repository.
              </p>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div
            style={{
              display: "flex",
              gap: 12,
              alignItems: "center",
              marginBottom: 16,
              flexWrap: "wrap",
            }}
          >
            <div className="api-state-inline">
              <span className="state-dot online" />
              {repositories.length} repositories loaded
            </div>
            <span style={mutedText}>Read-only GitHub access</span>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))",
              gap: 14,
            }}
          >
            {repositories.map((repo) => (
              <article
                key={repo.id}
                className="panel"
                style={{
                  ...panelStyle,
                  display: "flex",
                  flexDirection: "column",
                  gap: 16,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    justifyContent: "space-between",
                    gap: 10,
                  }}
                >
                  <div style={{ display: "flex", gap: 11, minWidth: 0 }}>
                    <div className="panel-icon">
                      <GitBranch size={17} />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <h3
                        style={{
                          margin: "0 0 5px",
                          fontSize: 15,
                          overflowWrap: "anywhere",
                        }}
                      >
                        {repo.name}
                      </h3>
                      <p style={{ ...mutedText, margin: 0 }}>{repo.owner}</p>
                    </div>
                  </div>
                  <span
                    style={{
                      color: repo.private ? "#fbbf24" : "#34d399",
                      fontSize: 11,
                      fontWeight: 700,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {repo.private ? (
                      <>
                        <LockKeyhole
                          size={11}
                          style={{ display: "inline", marginRight: 4 }}
                        />
                        PRIVATE
                      </>
                    ) : (
                      <>
                        <Globe
                          size={11}
                          style={{ display: "inline", marginRight: 4 }}
                        />
                        PUBLIC
                      </>
                    )}
                  </span>
                </div>

                <div style={{ ...mutedText, overflowWrap: "anywhere" }}>
                  {repo.full_name}
                </div>

                <div
                  style={{
                    display: "flex",
                    gap: 9,
                    flexWrap: "wrap",
                    marginTop: "auto",
                  }}
                >
                  <button
                    type="button"
                    className="primary-button"
                    onClick={() => {
                      setSelectedRepo(repo.full_name);
                      setActiveNav("Workflows");
                    }}
                  >
                    View workflows
                    <ChevronRight size={14} />
                  </button>
                  <button
                    type="button"
                    className="subtle-button"
                    onClick={() => openGitHubRepository(repo.html_url)}
                    aria-label={`Open ${repo.full_name} on GitHub`}
                  >
                    <ExternalLink size={13} />
                    GitHub
                  </button>
                </div>
              </article>
            ))}
          </div>
        </>
      )}
    </>
  );

  const renderWorkflowsPage = () => (
    <>
      {renderGitHubPageHeader(
        "GITHUB ACTIONS",
        "Workflow runs",
        "Inspect recent GitHub Actions runs. Failed runs can be sent to DevTrace for evidence-based log analysis.",
        () => void loadWorkflowRuns(),
        workflowsLoading
      )}

      <div style={{ ...panelStyle, marginBottom: 18 }}>
        {repositoriesError &&
          renderLoadError(repositoriesError, () => void loadRepositories())}
        {repositoriesLoading && repositories.length === 0 ? (
          <div className="loading-state">
            <Loader2 size={18} className="spin" />
            <div>
              <strong>Loading repositories</strong>
              <span>Fetching your GitHub repository list...</span>
            </div>
          </div>
        ) : (
          renderRepositoryPicker()
        )}
      </div>

      {workflowsError &&
        renderLoadError(workflowsError, () => void loadWorkflowRuns())}

      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 14,
          flexWrap: "wrap",
          marginBottom: 14,
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>
            Recent runs
            {selectedRepository ? ` · ${selectedRepository.name}` : ""}
          </h2>
          <p style={{ ...mutedText, margin: "5px 0 0" }}>
            {workflowRuns.length} runs returned by the backend
          </p>
        </div>

        <select
          aria-label="Filter workflow runs"
          value={workflowFilter}
          onChange={(event) => setWorkflowFilter(event.target.value)}
          style={{ ...selectStyle, minWidth: 160, maxWidth: 190 }}
        >
          <option value="all">All runs</option>
          <option value="failed">Failed</option>
          <option value="successful">Successful</option>
          <option value="running">In progress</option>
        </select>
      </div>

      {workflowsLoading ? (
        <div className="panel" style={panelStyle}>
          <div className="loading-state">
            <Loader2 size={18} className="spin" />
            <div>
              <strong>Loading workflow runs</strong>
              <span>Reading GitHub Actions run metadata...</span>
            </div>
          </div>
        </div>
      ) : filteredRuns.length === 0 ? (
        <div className="panel" style={panelStyle}>
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <div className="panel-icon">
              <Workflow size={18} />
            </div>
            <div>
              <h3 style={{ margin: 0 }}>No workflow runs to display</h3>
              <p style={{ ...mutedText, margin: "5px 0 0" }}>
                Choose another repository or filter, or refresh to fetch the
                latest runs.
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div style={{ display: "grid", gap: 12 }}>
          {filteredRuns.map((run) => {
            const state = statusLabel(run);
            const failed = run.conclusion === "failure";

            return (
              <article
                key={run.id}
                className="panel"
                style={{
                  ...panelStyle,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 18,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ display: "flex", gap: 13, minWidth: 0 }}>
                  <div
                    style={{
                      width: 38,
                      height: 38,
                      flex: "0 0 38px",
                      borderRadius: 11,
                      display: "grid",
                      placeItems: "center",
                      background: "rgba(148,163,184,.10)",
                      color: statusColor(state),
                    }}
                  >
                    {failed ? (
                      <AlertCircle size={18} />
                    ) : state === "success" ? (
                      <CheckCircle2 size={18} />
                    ) : (
                      <Workflow size={18} />
                    )}
                  </div>

                  <div style={{ minWidth: 0 }}>
                    <h3
                      style={{
                        margin: "0 0 6px",
                        fontSize: 15,
                        overflowWrap: "anywhere",
                      }}
                    >
                      {run.display_title || run.name}
                    </h3>

                    <div
                      style={{
                        display: "flex",
                        gap: 12,
                        flexWrap: "wrap",
                        ...mutedText,
                      }}
                    >
                      <span>#{run.id}</span>
                      {run.head_branch && (
                        <span>
                          <GitBranch
                            size={11}
                            style={{ display: "inline", marginRight: 4 }}
                          />
                          {run.head_branch}
                        </span>
                      )}
                      {run.created_at && (
                        <span>
                          <Clock3
                            size={11}
                            style={{ display: "inline", marginRight: 4 }}
                          />
                          {formatDate(run.created_at)}
                        </span>
                      )}
                    </div>

                    {run.head_sha && (
                      <div style={{ ...mutedText, marginTop: 6 }}>
                        <GitCommitHorizontal
                          size={11}
                          style={{ display: "inline", marginRight: 4 }}
                        />
                        {run.head_sha.slice(0, 7)}
                      </div>
                    )}
                  </div>
                </div>

                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    style={{
                      color: statusColor(state),
                      background: `${statusColor(state)}18`,
                      border: `1px solid ${statusColor(state)}44`,
                      padding: "6px 9px",
                      borderRadius: 99,
                      fontSize: 11,
                      fontWeight: 800,
                      textTransform: "uppercase",
                    }}
                  >
                    {titleCase(state)}
                  </span>

                  {failed && (
                    <button
                      type="button"
                      className="primary-button"
                      onClick={() => void investigateWorkflow(run)}
                    >
                      <Search size={13} />
                      Investigate
                      <ArrowUpRight size={13} />
                    </button>
                  )}

                  <button
                    type="button"
                    className="subtle-button"
                    onClick={() => openGitHubRepository(run.html_url)}
                  >
                    <ExternalLink size={13} />
                    Open run
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </>
  );

  const renderInvestigationsPage = () => (
    <>
      {renderGitHubPageHeader(
        "FAILURE INVESTIGATION",
        "Investigations",
        "Select a repository and a failed GitHub Actions run. DevTrace downloads the run logs and returns deterministic findings with supporting evidence.",
        () => void loadWorkflowRuns(),
        workflowsLoading || analysisLoading
      )}

      <div style={{ ...panelStyle, marginBottom: 18 }}>
        {repositoriesError &&
          renderLoadError(repositoriesError, () => void loadRepositories())}
        {renderRepositoryPicker()}
      </div>

      {workflowsError &&
        renderLoadError(workflowsError, () => void loadWorkflowRuns())}

      {analysisError && (
        <div className="error-banner" style={{ marginBottom: 18 }}>
          <AlertCircle size={16} />
          <span>{analysisError}</span>
        </div>
      )}

      {analysisLoading && (
        <div className="panel" style={{ ...panelStyle, marginBottom: 18 }}>
          <div className="loading-state">
            <Loader2 size={18} className="spin" />
            <div>
              <strong>Investigating workflow run #{selectedRun?.id}</strong>
              <span>
                Downloading available workflow logs, redacting secrets, and
                analyzing failure signatures...
              </span>
            </div>
          </div>
        </div>
      )}

      {workflowAnalysis ? (
        <div style={{ display: "grid", gap: 16 }}>
          <section className="panel" style={panelStyle}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "flex-start",
                gap: 14,
                flexWrap: "wrap",
              }}
            >
              <div>
                <div className="eyebrow">ANALYSIS COMPLETE</div>
                <h2 style={{ margin: "8px 0 5px", fontSize: 21 }}>
                  {workflowAnalysis.workflow_run.display_title ||
                    workflowAnalysis.workflow_run.name}
                </h2>
                <p style={{ ...mutedText, margin: 0 }}>
                  {workflowAnalysis.repository} · Run #
                  {workflowAnalysis.workflow_run.id}
                </p>
              </div>
              <span
                style={{
                  color: "#34d399",
                  background: "rgba(52,211,153,.10)",
                  border: "1px solid rgba(52,211,153,.25)",
                  padding: "7px 10px",
                  borderRadius: 99,
                  fontSize: 11,
                  fontWeight: 800,
                }}
              >
                READ-ONLY ANALYSIS
              </span>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
                gap: 10,
                marginTop: 20,
              }}
            >
              {[
                {
                  label: "Log lines",
                  value: workflowAnalysis.analysis.line_count,
                },
                {
                  label: "Findings",
                  value: workflowAnalysis.analysis.findings.length,
                },
                {
                  label: "Log files",
                  value: workflowAnalysis.log_files_processed.length,
                },
                {
                  label: "Secrets redacted",
                  value: workflowAnalysis.analysis.secrets_redacted
                    ? "Yes"
                    : "No",
                },
              ].map((metric) => (
                <div
                  key={metric.label}
                  style={{
                    padding: 13,
                    borderRadius: 11,
                    background: "rgba(148,163,184,.07)",
                    border: "1px solid rgba(148,163,184,.10)",
                  }}
                >
                  <div style={mutedText}>{metric.label}</div>
                  <strong style={{ display: "block", marginTop: 5, fontSize: 20 }}>
                    {metric.value}
                  </strong>
                </div>
              ))}
            </div>
          </section>

          {workflowAnalysis.log_files_processed.length > 0 && (
            <section className="panel" style={panelStyle}>
              <h3 style={{ margin: "0 0 12px", fontSize: 15 }}>
                Processed log files
              </h3>
              <div style={{ display: "grid", gap: 7 }}>
                {workflowAnalysis.log_files_processed.map((file) => (
                  <div
                    key={file}
                    style={{
                      ...mutedText,
                      padding: "9px 11px",
                      background: "rgba(148,163,184,.06)",
                      borderRadius: 8,
                      overflowWrap: "anywhere",
                    }}
                  >
                    <Terminal
                      size={12}
                      style={{ display: "inline", marginRight: 7 }}
                    />
                    {file}
                  </div>
                ))}
              </div>
            </section>
          )}

          <section>
            <div style={{ marginBottom: 12 }}>
              <div className="eyebrow">DETERMINISTIC ANALYSIS</div>
              <h2 style={{ margin: "7px 0 0", fontSize: 20 }}>
                Findings and evidence
              </h2>
            </div>

            {workflowAnalysis.analysis.findings.length === 0 ? (
              <div className="panel" style={panelStyle}>
                <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
                  <CheckCircle2 size={20} color="#34d399" />
                  <div>
                    <strong>No known failure signature detected</strong>
                    <p style={{ ...mutedText, margin: "5px 0 0" }}>
                      The analyzer did not find a matching deterministic rule
                      in the processed logs.
                    </p>
                  </div>
                </div>
              </div>
            ) : (
              <div style={{ display: "grid", gap: 12 }}>
                {workflowAnalysis.analysis.findings.map((finding, index) => (
                  <article
                    key={`${finding.category}-${index}`}
                    className="panel"
                    style={panelStyle}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 12,
                        flexWrap: "wrap",
                      }}
                    >
                      <span className="method-tag">
                        {titleCase(finding.category)}
                      </span>
                      <span style={{ ...mutedText, fontWeight: 700 }}>
                        {Math.round(finding.confidence * 100)}% confidence
                      </span>
                    </div>

                    <h3 style={{ fontSize: 16, margin: "13px 0 8px" }}>
                      {finding.probable_root_cause}
                    </h3>

                    <div style={{ ...mutedText, marginBottom: 14 }}>
                      Supporting evidence
                    </div>

                    <div style={{ display: "grid", gap: 8 }}>
                      {finding.evidence.map((evidence, evidenceIndex) => (
                        <div
                          key={`${evidence.rule_id}-${evidence.line_number}-${evidenceIndex}`}
                          style={{
                            padding: 12,
                            borderRadius: 10,
                            background: "rgba(2,6,23,.48)",
                            border: "1px solid rgba(148,163,184,.12)",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              gap: 10,
                              flexWrap: "wrap",
                              marginBottom: 7,
                            }}
                          >
                            <span style={{ color: "#a5b4fc", fontSize: 11 }}>
                              LINE {evidence.line_number}
                            </span>
                            <span style={mutedText}>{evidence.rule_id}</span>
                          </div>
                          <code
                            style={{
                              color: "#e2e8f0",
                              fontSize: 12,
                              whiteSpace: "pre-wrap",
                              overflowWrap: "anywhere",
                            }}
                          >
                            {evidence.excerpt}
                          </code>
                        </div>
                      ))}
                    </div>

                    {finding.limitations && (
                      <p style={{ ...mutedText, margin: "13px 0 0" }}>
                        Limitation: {finding.limitations}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              className="subtle-button"
              onClick={() => {
                setWorkflowAnalysis(null);
                setSelectedRun(null);
              }}
            >
              Clear investigation
            </button>
            {workflowAnalysis.workflow_run.html_url && (
              <button
                type="button"
                className="subtle-button"
                onClick={() =>
                  openGitHubRepository(workflowAnalysis.workflow_run.html_url)
                }
              >
                <ExternalLink size={13} />
                Open original GitHub run
              </button>
            )}
          </div>
        </div>
      ) : !analysisLoading ? (
        <div className="panel" style={panelStyle}>
          <div style={{ display: "flex", gap: 13, alignItems: "flex-start" }}>
            <div className="panel-icon">
              <Search size={18} />
            </div>
            <div>
              <h3 style={{ margin: "0 0 6px" }}>Choose a failed workflow run</h3>
              <p style={{ ...mutedText, margin: 0 }}>
                {workflowRuns.length
                  ? "Select a failed run below to start its investigation."
                  : "No workflow runs are loaded yet. Select a repository above and wait for its runs to load."}
              </p>
            </div>
          </div>

          {workflowRuns.filter((run) => run.conclusion === "failure").length >
            0 && (
            <div style={{ display: "grid", gap: 9, marginTop: 18 }}>
              {workflowRuns
                .filter((run) => run.conclusion === "failure")
                .map((run) => (
                  <div
                    key={run.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 12,
                      flexWrap: "wrap",
                      padding: 12,
                      borderRadius: 10,
                      background: "rgba(148,163,184,.06)",
                    }}
                  >
                    <div>
                      <strong style={{ fontSize: 13 }}>
                        {run.display_title || run.name}
                      </strong>
                      <div style={{ ...mutedText, marginTop: 4 }}>
                        Run #{run.id} · {run.head_branch || "branch unavailable"}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="primary-button"
                      onClick={() => void investigateWorkflow(run)}
                    >
                      <Search size={13} />
                      Investigate
                    </button>
                  </div>
                ))}
            </div>
          )}
        </div>
      ) : null}
    </>
  );

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <Activity size={19} strokeWidth={2.4} />
          </div>

          <div>
            <div className="brand-name">
              devtrace<span>.</span>
            </div>
            <div className="brand-caption">ENGINEERING INTELLIGENCE</div>
          </div>
        </div>

        <button className="workspace-switch" type="button">
          <div className="workspace-avatar">D</div>
          <div className="workspace-info">
            <strong>Personal workspace</strong>
            <span>Local development</span>
          </div>
          <ChevronDown size={15} />
        </button>

        <div className="nav-section">
          <div className="nav-label">WORKSPACE</div>
          {navigation.map((item) => (
            <button
              key={item.label}
              type="button"
              onClick={() => setActiveNav(item.label)}
              className={`nav-item ${
                activeNav === item.label ? "nav-active" : ""
              }`}
            >
              <item.icon size={17} />
              <span>{item.label}</span>
              {item.label === "Analyze logs" && (
                <span className="nav-shortcut">NEW</span>
              )}
            </button>
          ))}
        </div>

        <div className="nav-section">
          <div className="nav-label">GOVERNANCE</div>
          {management.map((item) => (
            <button
              key={item.label}
              type="button"
              onClick={() => setActiveNav(item.label)}
              className={`nav-item ${
                activeNav === item.label ? "nav-active" : ""
              }`}
            >
              <item.icon size={17} />
              <span>{item.label}</span>
            </button>
          ))}
        </div>

        <div className="sidebar-bottom">
          <div className="connection-card">
            <div className="connection-heading">
              <span className={`connection-indicator ${apiState}`} />
              {apiState === "online"
                ? "API connected"
                : apiState === "offline"
                  ? "API unavailable"
                  : "Checking API"}
            </div>
            <p>
              {apiState === "online"
                ? `Backend responded${checkedAt ? ` at ${checkedAt}` : ""}.`
                : apiState === "offline"
                  ? "Start the FastAPI backend on port 8001."
                  : "Checking your local DevTrace service."}
            </p>
            <button type="button" onClick={() => void checkApi()}>
              <RefreshCw size={12} />
              Refresh status
            </button>
          </div>

          <div className="profile-button">
            <div className="profile-avatar">KT</div>
            <div className="profile-info">
              <strong>Developer</strong>
              <span>Personal account</span>
            </div>
            <span className="profile-dot" />
          </div>
        </div>
      </aside>

      <section className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>{activeNav}</strong>
          </div>

          <div className="topbar-actions">
            <div className={`environment-tag ${apiState}`}>
              <span />
              {apiState === "online"
                ? "LOCAL API CONNECTED"
                : apiState === "offline"
                  ? "API DISCONNECTED"
                  : "CONNECTING"}
            </div>
            <div className="topbar-divider" />
            <div className="avatar-small">KT</div>
          </div>
        </header>

        <div className="page-content">
          {activeNav === "Overview" || activeNav === "Analyze logs" ? (
            <>
              <div className="hero">
                <div className="hero-copy">
                  <div className="eyebrow">
                    <span className="eyebrow-line" />
                    CI/CD FAILURE INTELLIGENCE
                  </div>

                  <h1>
                    Builds fail.
                    <br />
                    <span>Find out why.</span>
                  </h1>

                  <p className="page-description">
                    Turn noisy pipeline logs into evidence-backed explanations
                    and actionable next steps.
                  </p>

                  <div className="hero-points">
                    <span>
                      <CheckCircle2 size={14} />
                      Deterministic log analysis
                    </span>
                    <span>
                      <ShieldCheck size={14} />
                      Read-only by default
                    </span>
                    <span>
                      <Zap size={14} />
                      AI-assisted investigation
                    </span>
                  </div>
                </div>

                <div className="hero-visual" aria-hidden="true">
                  <div className="orbit orbit-one" />
                  <div className="orbit orbit-two" />
                  <div className="visual-core">
                    <Activity size={30} />
                  </div>
                  <div className="visual-node node-one">
                    <Terminal size={15} />
                  </div>
                  <div className="visual-node node-two">
                    <GitBranch size={15} />
                  </div>
                  <div className="visual-node node-three">
                    <ShieldCheck size={15} />
                  </div>
                  <div className="visual-caption">SIGNAL → ROOT CAUSE</div>
                </div>
              </div>

              <div className="section-heading">
                <div>
                  <div className="eyebrow">INVESTIGATION WORKSPACE</div>
                  <h2>Start with the evidence</h2>
                  <p>
                    Paste a failed build log. DevTrace will analyze the failure
                    using your local API.
                  </p>
                </div>
                <div className="api-state-inline">
                  <span className={`state-dot ${apiState}`} />
                  {apiState === "online"
                    ? "Backend ready"
                    : apiState === "offline"
                      ? "Backend offline"
                      : "Checking connection"}
                </div>
              </div>

              <div className="workspace-grid">
                <section className="panel analyzer-panel">
                  <div className="panel-heading">
                    <div className="panel-title-wrap">
                      <div className="panel-icon">
                        <Terminal size={17} />
                      </div>
                      <div>
                        <h3>Log analyzer</h3>
                        <p>Analyze a CI/CD failure</p>
                      </div>
                    </div>
                    <span className="method-tag">
                      POST /api/v1/analyze-logs
                    </span>
                  </div>

                  <form onSubmit={analyzeLogs}>
                    <div className="editor-topline">
                      <span>
                        <span className="live-dot" />
                        LOG INPUT
                      </span>
                      <span>Plain text · Max 1 MB</span>
                    </div>

                    <textarea
                      value={logInput}
                      onChange={(event) => setLogInput(event.target.value)}
                      placeholder="Paste GitHub Actions, Docker, test, build, or deployment logs here..."
                      spellCheck={false}
                      aria-label="CI/CD log input"
                    />

                    <div className="editor-footer">
                      <span>{logInput.length.toLocaleString()} characters</span>
                      <div className="editor-actions">
                        <button
                          type="button"
                          className="subtle-button"
                          onClick={() => {
                            setLogInput("");
                            setResult(null);
                            setError("");
                          }}
                        >
                          <X size={13} />
                          Clear
                        </button>
                        <button
                          type="button"
                          className="subtle-button"
                          onClick={() => setLogInput(starterLogs)}
                        >
                          <Code2 size={13} />
                          Load sample
                        </button>
                        <button
                          className="primary-button"
                          type="submit"
                          disabled={loading || !logInput.trim()}
                        >
                          {loading ? (
                            <Loader2 className="spin" size={15} />
                          ) : (
                            <Play size={14} fill="currentColor" />
                          )}
                          {loading ? "Analyzing..." : "Analyze logs"}
                          {!loading && <ArrowUpRight size={14} />}
                        </button>
                      </div>
                    </div>
                  </form>

                  {error && (
                    <div className="error-banner">
                      <AlertCircle size={16} />
                      <span>{error}</span>
                    </div>
                  )}

                  {loading && (
                    <div className="loading-state">
                      <Loader2 className="spin" size={18} />
                      <div>
                        <strong>Analyzing pipeline output</strong>
                        <span>
                          Checking failure patterns and extracting evidence...
                        </span>
                      </div>
                    </div>
                  )}

                  {result !== null && (
                    <div className="result-section">
                      <div className="result-heading">
                        <div>
                          <CheckCircle2 size={16} />
                          <strong>Analysis response</strong>
                        </div>
                        <button
                          type="button"
                          className="subtle-button"
                          onClick={() => setResult(null)}
                        >
                          Dismiss
                        </button>
                      </div>
                      {getMessage(result) && (
                        <p className="result-summary">{getMessage(result)}</p>
                      )}
                      <pre className="result-output">{resultText}</pre>
                    </div>
                  )}
                </section>

                <aside className="side-stack">
                  <section className="panel quick-panel">
                    <div className="panel-heading compact">
                      <div>
                        <div className="eyebrow">HOW IT WORKS</div>
                        <h3>From logs to clarity</h3>
                      </div>
                    </div>

                    <div className="steps-list">
                      <div className="step">
                        <span className="step-number">01</span>
                        <div>
                          <strong>Ingest</strong>
                          <p>Paste pipeline output or connect a workflow.</p>
                        </div>
                      </div>
                      <div className="step">
                        <span className="step-number">02</span>
                        <div>
                          <strong>Classify</strong>
                          <p>
                            Detect dependency, test, build, Docker, and runtime
                            failures.
                          </p>
                        </div>
                      </div>
                      <div className="step">
                        <span className="step-number">03</span>
                        <div>
                          <strong>Investigate</strong>
                          <p>
                            Use retrieved guidance and AI reasoning to explain
                            the evidence.
                          </p>
                        </div>
                      </div>
                    </div>
                  </section>

                  <section className="panel safety-panel">
                    <div className="safety-icon">
                      <ShieldCheck size={18} />
                    </div>
                    <div>
                      <strong>Safe by design</strong>
                      <p>
                        DevTrace integrations are read-only. No deployment or
                        repository changes are triggered by log analysis.
                      </p>
                    </div>
                  </section>
                </aside>
              </div>

              <div className="bottom-strip">
                <div>
                  <span className="strip-icon">
                    <Activity size={15} />
                  </span>
                  <div>
                    <strong>Deterministic first</strong>
                    <span>Rules identify known failure signatures.</span>
                  </div>
                </div>
                <div>
                  <span className="strip-icon">
                    <BookOpen size={15} />
                  </span>
                  <div>
                    <strong>Grounded answers</strong>
                    <span>
                      Relevant CI/CD references support investigation.
                    </span>
                  </div>
                </div>
                <div>
                  <span className="strip-icon">
                    <ShieldCheck size={15} />
                  </span>
                  <div>
                    <strong>Human control</strong>
                    <span>Tool permissions default to deny.</span>
                  </div>
                </div>
              </div>
            </>
          ) : activeNav === "Repositories" ? (
            renderRepositoriesPage()
          ) : activeNav === "Workflows" ? (
            renderWorkflowsPage()
          ) : activeNav === "Investigations" ? (
            renderInvestigationsPage()
          ) : (
            <div className="placeholder-page">
              <div className="placeholder-icon">
                <Activity size={22} />
              </div>
              <div className="eyebrow">DEVTRACE WORKSPACE</div>
              <h1>{activeNav}</h1>
              <p>
                This section is not connected to a backend endpoint yet. Your
                repository, workflow, and investigation screens are available.
              </p>
              <button
                type="button"
                className="primary-button"
                onClick={() => setActiveNav("Analyze logs")}
              >
                Open log analyzer
                <ChevronRight size={15} />
              </button>
            </div>
          )}

          <footer className="page-footer">
            <span>
              DEVTRACE <i>/</i> ENGINEERING INTELLIGENCE
            </span>
            <span>
              <span className="footer-status" />
              Local development · Read-only integrations
            </span>
          </footer>
        </div>
      </section>
    </main>
  );
}
