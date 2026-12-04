export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1"
).replace(/\/$/, "");
export const API_DOCS_URL = `${API_BASE_URL.replace(/\/api\/v1$/, "")}/docs`;

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export interface AuthUser {
  id: string;
  email: string;
  role: "admin" | "analyst";
  is_active: boolean;
  created_at: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  user: AuthUser;
}

export interface HealthResponse {
  status: string;
  database_status: string;
  vector_database_status: string;
  llm: {
    provider: string;
    configured: boolean;
  };
}

export interface Regulation {
  id: string;
  title: string;
  jurisdiction: string;
  document_type: string;
  source_filename: string;
  version: string;
  effective_date: string | null;
  ingestion_status: string;
  created_at: string;
}

export interface RegulationListResponse {
  regulations: Regulation[];
  total: number;
}

export interface RegulationClause {
  id: string;
  clause_id?: string;
  section_number: string | null;
  subsection_number: string | null;
  exact_text: string;
  page_number: number | null;
  content_hash?: string;
}

export interface RegulationSectionsResponse {
  sections: RegulationClause[];
  total: number;
}

export interface IngestionResponse {
  regulation_id: string;
  title: string;
  jurisdiction: string;
  document_version: string;
  total_pages: number;
  total_clauses: number;
  indexed_clauses: number;
  unclassified_chunks: number;
  warnings: string[];
}

export interface FeatureAnalysis {
  product_name: string;
  feature_name: string;
  product_functionality: string;
  data_collected: string[];
  data_processing_activities: string[];
  storage_locations: string[];
  data_sharing_behavior: string[];
  affected_user_types: string[];
  relevant_jurisdictions: string[];
  potential_regulatory_concerns: string[];
  unknown_fields: string[];
}

export interface LegalObligation {
  id: string;
  regulation_id: string;
  regulation_name: string;
  jurisdiction: string;
  section_reference: string;
  obligation_summary: string;
  exact_legal_text: string;
  obligated_entity: string;
  action_required: string;
  applicability_conditions: string[];
  obligation_type: string;
  obligation_nature: string;
  source_clause_id: string;
  validation_status: string;
}

export interface ConflictEvidence {
  clause_id: string;
  exact_text: string;
  page_number: number | null;
}

export interface LegalConflict {
  id: string;
  conflict_type: "direct" | "conditional" | "apparent";
  conflict_category: string;
  regulation_a: {
    regulation_id: string;
    regulation_name: string;
    jurisdiction: string;
    section_reference: string;
  };
  regulation_b: {
    regulation_id: string;
    regulation_name: string;
    jurisdiction: string;
    section_reference: string;
  };
  obligation_a: {
    id: string;
    obligation_summary: string;
    action_required: string;
    source_clause_id: string;
  };
  obligation_b: {
    id: string;
    obligation_summary: string;
    action_required: string;
    source_clause_id: string;
  };
  explanation: string;
  evidence: ConflictEvidence[];
  severity: string;
  confidence: number;
  conditions: string[];
  technical_implications: string;
  conflict_status: string;
}

export interface AnalysisResponse {
  analysis_id: string;
  feature_analysis: FeatureAnalysis;
  obligations: LegalObligation[];
  conflicts: LegalConflict[];
  conflict_assessment_status:
    | "conflicts_detected"
    | "no_conflicts_detected"
    | "insufficient_evidence";
  citation_validation: {
    status: "valid" | "invalid" | "not_applicable";
    errors: Array<{ code: string; message: string; citation_id: string | null }>;
    validated_citation_count: number;
  };
  analysis_status: "completed" | "requires_review" | "insufficient_evidence";
  insufficient_evidence_reason: string | null;
  disclaimer: string;
}

export interface RetrievedEvidence {
  clause_id: string;
  regulation_id: string;
  statute_name: string;
  jurisdiction: string;
  section_number: string | null;
  subsection_number: string | null;
  exact_text: string;
  document_version: string;
  content_hash: string;
  relevance_score: number;
  source_page: number | null;
}

export interface SearchResponse {
  query: string;
  results: RetrievedEvidence[];
  total_results: number;
  insufficient_evidence: boolean;
  message: string | null;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    const headers = new Headers(init?.headers);
    if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(
      "Could not reach the LexForge API. Check that the backend is running.",
      0,
    );
  }

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && accessToken) {
      accessToken = null;
      window.dispatchEvent(new Event("lexforge:unauthorized"));
    }
    const body = payload as { detail?: unknown } | null;
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail
              .map((item) =>
                typeof item === "object" && item !== null && "msg" in item
                  ? String(item.msg)
                  : "Invalid request",
              )
              .join("; ")
          : `Request failed with status ${response.status}.`;
    throw new ApiError(message, response.status);
  }
  return payload as T;
}

export function loginUser(payload: {
  email: string;
  password: string;
}): Promise<LoginResponse> {
  return request("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function logoutUser(): Promise<void> {
  return request("/auth/logout", { method: "POST" });
}

export function listUsers(): Promise<AuthUser[]> {
  return request("/auth/users");
}

export function createUser(payload: {
  email: string;
  password: string;
  role: AuthUser["role"];
}): Promise<AuthUser> {
  return request("/auth/users", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function setUserActive(userId: string, isActive: boolean): Promise<AuthUser> {
  return request(`/auth/users/${encodeURIComponent(userId)}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_active: isActive }),
  });
}

export function changePassword(payload: {
  current_password: string;
  new_password: string;
}): Promise<void> {
  return request("/auth/password", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getHealth(): Promise<HealthResponse> {
  return request("/health");
}

export function getRegulations(): Promise<RegulationListResponse> {
  return request("/regulations");
}

export function getRegulationSections(
  regulationId: string,
): Promise<RegulationSectionsResponse> {
  return request(`/regulations/${encodeURIComponent(regulationId)}/sections`);
}

export function ingestRegulation(formData: FormData): Promise<IngestionResponse> {
  return request("/regulations/ingest", { method: "POST", body: formData });
}

export function searchRegulations(payload: {
  query: string;
  jurisdictions: string[];
  regulation_ids: string[];
  top_k: number;
  minimum_relevance: number;
}): Promise<SearchResponse> {
  return request("/regulations/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createAnalysis(payload: {
  product_name: string;
  feature_description: string;
  target_jurisdictions: string[];
  regulation_ids: string[];
}): Promise<AnalysisResponse> {
  return request("/analysis", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getAnalysis(analysisId: string): Promise<AnalysisResponse> {
  return request(`/analysis/${encodeURIComponent(analysisId)}`);
}
