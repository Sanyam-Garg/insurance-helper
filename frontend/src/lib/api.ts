export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface PolicyVersionSummary {
  id: string;
  policy_id: string;
  policy_year: number;
  effective_from: string | null;
  effective_to: string | null;
  original_filename: string;
  total_pages: number;
  ingestion_status: "PENDING" | "PROCESSING" | "READY" | "FAILED";
  ingestion_error: string | null;
  chunk_count: number;
  clause_count: number;
  created_at: string;
}

export interface Policy {
  id: string;
  insurer_name: string;
  policy_name: string;
  policy_number: string | null;
  created_at: string;
  versions: PolicyVersionSummary[];
}

export interface HealthStatus {
  status: string;
  database_ok: boolean;
  ollama_ok: boolean;
  ollama_models: string[];
  missing_models: string[];
}

export interface ClausePreview {
  id: string;
  section_path: string;
  title: string;
  content_type: string;
  page_start: number;
  page_end: number;
  content_preview: string;
  content?: string;
}

export interface PolicyVersionDetail extends PolicyVersionSummary {
  insurer_name: string;
  policy_name: string;
  extracted_profile: Record<string, unknown>;
  ocr_pages: number;
  table_clauses: number;
  sample_clauses: ClausePreview[];
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(`${API_URL}/api/health`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to check backend health");
  return res.json();
}

export async function fetchPolicies(): Promise<Policy[]> {
  const res = await fetch(`${API_URL}/api/policies`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load policies");
  return res.json();
}

export async function fetchVersionDetail(versionId: string): Promise<PolicyVersionDetail> {
  const res = await fetch(`${API_URL}/api/policies/versions/${versionId}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load version details");
  return res.json();
}

export async function uploadPolicy(formData: FormData): Promise<{ version_id: string; ingestion_status: string }> {
  const res = await fetch(`${API_URL}/api/policies/upload`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Upload failed");
  }
  return res.json();
}

export async function deleteVersion(versionId: string): Promise<void> {
  const res = await fetch(`${API_URL}/api/policies/versions/${versionId}`, { method: "DELETE" });
  if (!res.ok) throw new Error("Failed to delete policy version");
}

export interface BBox {
  page_number: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface VerifiedCitation {
  page_number: number;
  source_quote: string;
  matched_text: string;
  match_score: number;
  verified: boolean;
  bboxes: BBox[];
  failure_reason?: string | null;
}

export interface JargonTerm {
  term: string;
  category: "MEDICAL" | "INSURANCE";
  plain_english_meaning: string;
}

export interface VerifiedClaim {
  claim_text: string;
  plain_english_explanation: string;
  jargon_terms: JargonTerm[];
  citations: VerifiedCitation[];
}

export interface SearchedSectionRef {
  section_path: string;
  page_number: number;
  bboxes: BBox[];
}

export interface VerifiedPolicyAnswer {
  status: "ANSWERED" | "NOT_MENTIONED_IN_POLICY" | "AMBIGUOUS";
  direct_answer: string;
  claims: VerifiedClaim[];
  not_found_reason: string | null;
  expanded_terms: string[];
  searched_sections: string[];
  searched_section_refs?: SearchedSectionRef[];
  dropped_unverified_claims: number;
}

export interface AskResponse {
  session_id: string;
  message_id: string;
  question: string;
  answer: VerifiedPolicyAnswer;
}

export interface ChatSession {
  id: string;
  version_id: string;
  title: string;
  created_at: string;
}

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content_json: { question?: string } & Partial<VerifiedPolicyAnswer>;
  created_at: string;
}

export async function askPolicyQuestion(
  versionId: string,
  question: string,
  sessionId?: string | null
): Promise<AskResponse> {
  const res = await fetch(`${API_URL}/api/chat/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version_id: versionId, question, session_id: sessionId || null }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Failed to get answer");
  }
  return res.json();
}

export async function fetchChatSessions(versionId: string): Promise<ChatSession[]> {
  const res = await fetch(`${API_URL}/api/chat/sessions/${versionId}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load chat sessions");
  return res.json();
}

export async function fetchChatMessages(sessionId: string): Promise<ChatMessageItem[]> {
  const res = await fetch(`${API_URL}/api/chat/sessions/${sessionId}/messages`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load chat messages");
  return res.json();
}
