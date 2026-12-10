"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  Loader2,
  MessageSquareText,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import {
  API_URL,
  deleteVersion,
  fetchHealth,
  fetchPolicies,
  fetchVersionDetail,
  HealthStatus,
  Policy,
  PolicyVersionDetail,
  uploadPolicy,
} from "@/lib/api";

export default function HomePage() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<PolicyVersionDetail | null>(null);
  const [clauseSearch, setClauseSearch] = useState("");
  const [expandedClauseIds, setExpandedClauseIds] = useState<Record<string, boolean>>({});

  const [insurerName, setInsurerName] = useState("");
  const [policyName, setPolicyName] = useState("");
  const [policyYear, setPolicyYear] = useState(new Date().getFullYear());
  const [policyNumber, setPolicyNumber] = useState("");
  const [existingPolicyId, setExistingPolicyId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const refreshData = useCallback(async () => {
    try {
      const [h, p] = await Promise.all([fetchHealth(), fetchPolicies()]);
      setHealth(h);
      setHealthError(null);
      setPolicies(p);
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : "Backend unreachable");
    }
  }, []);

  useEffect(() => {
    refreshData();
  }, [refreshData]);

  // Poll automatically while any policy version is still PENDING or PROCESSING
  useEffect(() => {
    const hasActiveJobs = policies.some((p) =>
      p.versions.some((v) => v.ingestion_status === "PENDING" || v.ingestion_status === "PROCESSING")
    );
    if (!hasActiveJobs) return;
    const timer = setInterval(refreshData, 2000);
    return () => clearInterval(timer);
  }, [policies, refreshData]);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setUploadError("Please select a policy PDF file.");
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("insurer_name", insurerName || "Unknown Insurer");
      fd.append("policy_name", policyName || "Health Policy");
      fd.append("policy_year", String(policyYear));
      if (policyNumber.trim()) fd.append("policy_number", policyNumber.trim());
      if (existingPolicyId) fd.append("policy_id", existingPolicyId);

      await uploadPolicy(fd);
      setFile(null);
      setInsurerName("");
      setPolicyName("");
      setPolicyNumber("");
      setExistingPolicyId("");
      await refreshData();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleInspect(versionId: string) {
    try {
      const detail = await fetchVersionDetail(versionId);
      setSelectedDetail(detail);
      setClauseSearch("");
      setExpandedClauseIds({});
    } catch {
      setSelectedDetail(null);
    }
  }

  async function handleDelete(versionId: string) {
    await deleteVersion(versionId);
    if (selectedDetail?.id === versionId) setSelectedDetail(null);
    await refreshData();
  }

  return (
    <div className="mx-auto max-w-6xl px-6 py-8">
      <header className="mb-8 flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-6">
        <div>
          <div className="flex items-center gap-2 text-blue-700">
            <ShieldCheck className="h-6 w-6" />
            <span className="text-xs font-semibold uppercase tracking-wider">Zero-Trust Local Policy Assistant</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-slate-900">Your Health Insurance Library</h1>
          <p className="mt-1 text-sm text-slate-600">
            Upload your policy PDFs to extract exact page coordinates, tables, and plain-English answers backed by verbatim quotes.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {healthError ? (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-red-50 px-3 py-1.5 font-medium text-red-700">
              <AlertTriangle className="h-3.5 w-3.5" /> API Offline ({healthError})
            </span>
          ) : health ? (
            <>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium ${
                  health.database_ok ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700"
                }`}
              >
                <CheckCircle2 className="h-3.5 w-3.5" /> Postgres {health.database_ok ? "Ready" : "Down"}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium ${
                  health.ollama_ok && health.missing_models.length === 0
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-amber-50 text-amber-800"
                }`}
              >
                {health.ollama_ok ? (
                  health.missing_models.length === 0 ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" /> Ollama Ready
                    </>
                  ) : (
                    <>
                      <AlertTriangle className="h-3.5 w-3.5" /> Pull models: {health.missing_models.join(", ")}
                    </>
                  )
                ) : (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5" /> Ollama Not Running
                  </>
                )}
              </span>
            </>
          ) : null}
        </div>
      </header>

      <div className="grid gap-8 lg:grid-cols-12">
        {/* Upload Form */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm lg:col-span-5">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <Upload className="h-5 w-5 text-blue-600" />
            Upload Policy PDF
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Works for both digital PDFs and scanned pages. Files stay 100% on your Mac.
          </p>

          <form onSubmit={handleUpload} className="mt-5 space-y-4">
            {policies.length > 0 && (
              <div>
                <label className="block text-xs font-medium text-slate-700">Add to existing policy (optional renewal)</label>
                <select
                  value={existingPolicyId}
                  onChange={(e) => setExistingPolicyId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  <option value="">+ Create new policy</option>
                  {policies.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.insurer_name} — {p.policy_name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {!existingPolicyId && (
              <>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Insurer Name</label>
                  <input
                    required
                    value={insurerName}
                    onChange={(e) => setInsurerName(e.target.value)}
                    placeholder="e.g., HDFC ERGO, Aditya Birla"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Policy / Plan Name</label>
                  <input
                    required
                    value={policyName}
                    onChange={(e) => setPolicyName(e.target.value)}
                    placeholder="e.g., EquiCover Health, Activ Health"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                </div>
              </>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">Policy Year</label>
                <input
                  type="number"
                  required
                  min={2000}
                  max={2100}
                  value={policyYear}
                  onChange={(e) => setPolicyYear(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Policy No. (optional)</label>
                <input
                  value={policyNumber}
                  onChange={(e) => setPolicyNumber(e.target.value)}
                  placeholder="Optional"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700">Policy PDF</label>
              <input
                type="file"
                accept="application/pdf"
                required
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="mt-1 block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-blue-50 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-blue-700 hover:file:bg-blue-100"
              />
            </div>

            {uploadError && (
              <div className="rounded-lg bg-red-50 p-3 text-xs text-red-700">{uploadError}</div>
            )}

            <button
              type="submit"
              disabled={uploading}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:opacity-60"
            >
              {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
              {uploading ? "Uploading..." : "Ingest Policy PDF"}
            </button>
          </form>
        </section>

        {/* Policy List */}
        <section className="space-y-4 lg:col-span-7">
          {policies.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
              <FileText className="mx-auto h-10 w-10 text-slate-400" />
              <h3 className="mt-3 text-base font-medium text-slate-900">No policies uploaded yet</h3>
              <p className="mt-1 text-sm text-slate-500">
                Upload a Policy Wording or Schedule PDF on the left to extract tables, clauses, and bounding boxes.
              </p>
            </div>
          ) : (
            policies.map((policy) => (
              <div key={policy.id} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-start justify-between">
                  <div>
                    <span className="text-xs font-semibold uppercase tracking-wide text-blue-600">
                      {policy.insurer_name}
                    </span>
                    <h3 className="text-lg font-semibold text-slate-900">{policy.policy_name}</h3>
                    {policy.policy_number && (
                      <p className="text-xs text-slate-500">Policy No: {policy.policy_number}</p>
                    )}
                  </div>
                </div>

                <div className="mt-4 divide-y divide-slate-100">
                  {policy.versions.map((v) => (
                    <div key={v.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-bold text-slate-800">
                            {v.policy_year}
                          </span>
                          <span className="text-sm font-medium text-slate-800">{v.original_filename}</span>
                          <StatusBadge status={v.ingestion_status} />
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          {v.total_pages > 0
                            ? `${v.total_pages} pages · ${v.clause_count} sections · ${v.chunk_count} searchable chunks`
                            : "Waiting for ingestion..."}
                        </p>
                        {v.ingestion_error && (
                          <p className="mt-1 text-xs text-red-600">{v.ingestion_error}</p>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        {v.ingestion_status === "READY" && (
                          <>
                            <Link
                              href={`/policies/${v.id}`}
                              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
                            >
                              <MessageSquareText className="h-3.5 w-3.5" />
                              Ask Questions
                            </Link>
                            <button
                              onClick={() => handleInspect(v.id)}
                              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                            >
                              Inspect Clauses
                            </button>
                            <a
                              href={`${API_URL}/api/policies/versions/${v.id}/pdf`}
                              target="_blank"
                              rel="noreferrer"
                              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                            >
                              PDF
                            </a>
                          </>
                        )}
                        <button
                          onClick={() => handleDelete(v.id)}
                          title="Delete version"
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))
          )}

          {selectedDetail && (
            <div className="rounded-xl border border-blue-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <h4 className="font-semibold text-slate-900">
                    {selectedDetail.policy_name} ({selectedDetail.policy_year}) — All Parsed Sections ({selectedDetail.sample_clauses.length})
                  </h4>
                  <p className="text-xs text-slate-500">
                    {selectedDetail.total_pages} pages ({selectedDetail.ocr_pages} OCR) · {selectedDetail.table_clauses} table sections · {selectedDetail.chunk_count} chunks
                  </p>
                </div>
                <button
                  onClick={() => setSelectedDetail(null)}
                  className="text-xs font-medium text-slate-500 hover:text-slate-800"
                >
                  Close
                </button>
              </div>
              <input
                type="search"
                value={clauseSearch}
                onChange={(e) => setClauseSearch(e.target.value)}
                placeholder="Filter sections or keywords (e.g., 4.6, cataract, waiting, table, co-payment)..."
                className="mt-3 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
              />
              <div className="mt-3 max-h-[32rem] space-y-2 overflow-y-auto pr-1">
                {selectedDetail.sample_clauses
                  .filter((cl) => {
                    const q = clauseSearch.trim().toLowerCase();
                    if (!q) return true;
                    return (
                      cl.section_path.toLowerCase().includes(q) ||
                      (cl.content || cl.content_preview).toLowerCase().includes(q)
                    );
                  })
                  .map((cl) => {
                    const isExpanded = !!expandedClauseIds[cl.id];
                    const fullText = cl.content || cl.content_preview;
                    const canExpand = fullText.length > cl.content_preview.length;
                    return (
                      <div key={cl.id} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-slate-800">{cl.section_path}</span>
                          <span className="shrink-0 rounded bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600">
                            p.{cl.page_start}
                            {cl.page_end > cl.page_start ? `-${cl.page_end}` : ""} · {cl.content_type}
                          </span>
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-xs text-slate-600">
                          {isExpanded ? fullText : cl.content_preview}
                        </p>
                        {canExpand && (
                          <button
                            onClick={() =>
                              setExpandedClauseIds((prev) => ({ ...prev, [cl.id]: !prev[cl.id] }))
                            }
                            className="mt-1 text-[11px] font-medium text-blue-600 hover:underline"
                          >
                            {isExpanded ? "Show less" : "Show full section"}
                          </button>
                        )}
                      </div>
                    );
                  })}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  if (status === "READY") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
        <CheckCircle2 className="h-3 w-3" /> Ready
      </span>
    );
  }
  if (status === "FAILED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700">
        <AlertTriangle className="h-3 w-3" /> Failed
      </span>
    );
  }
  if (status === "PROCESSING") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
        <Loader2 className="h-3 w-3 animate-spin" /> Processing
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
      <Clock className="h-3 w-3" /> Queued
    </span>
  );
}
