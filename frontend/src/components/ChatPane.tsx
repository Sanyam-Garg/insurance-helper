"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Loader2,
  MapPin,
  Plus,
  Send,
  ShieldAlert,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import { VerifiedCitation, VerifiedPolicyAnswer } from "@/lib/api";

export interface UiChatTurn {
  id: string;
  role: "user" | "assistant";
  question?: string;
  answer?: VerifiedPolicyAnswer;
}

interface ChatPaneProps {
  turns: UiChatTurn[];
  loading: boolean;
  error: string | null;
  activeCitationKey: string | null;
  onAsk: (question: string) => void;
  onNewChat: () => void;
  onSelectCitation: (citation: VerifiedCitation, key: string) => void;
}

const STARTER_QUESTIONS = [
  "What are the waiting periods before I can make a claim?",
  "Am I covered for kidney stones or cataract surgery?",
  "What happens if I choose a private room above my limit?",
  "Can I get admitted just for an MRI scan or blood tests?",
  "Are gloves, masks, and medical consumables covered?",
];

export default function ChatPane({
  turns,
  loading,
  error,
  activeCitationKey,
  onAsk,
  onNewChat,
  onSelectCitation,
}: ChatPaneProps) {
  const [input, setInput] = useState("");
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns.length, loading]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = input.trim();
    if (!q || loading) return;
    setInput("");
    onAsk(q);
  }

  return (
    <div className="flex h-full flex-col bg-slate-50">
      <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Plain-English Policy Q&A</h2>
          <p className="text-[11px] text-slate-500">
            Every claim is checked word-for-word against your PDF before display.
          </p>
        </div>
        <button
          onClick={onNewChat}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <Plus className="h-3.5 w-3.5" /> New Chat
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {turns.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 text-blue-700">
              <Sparkles className="h-4 w-4" />
              <span className="text-xs font-semibold uppercase tracking-wide">Common-Man Mode</span>
            </div>
            <h3 className="mt-1.5 text-base font-semibold text-slate-900">
              Ask in everyday words — no medical jargon needed
            </h3>
            <p className="mt-1 text-xs text-slate-600">
              Ask about symptoms, surgeries, waiting times, or hospital bills. Every answer translates medical terms and links directly to the exact page and highlighted quote.
            </p>
            <div className="mt-4 flex flex-col gap-2">
              {STARTER_QUESTIONS.map((q) => (
                <button
                  key={q}
                  onClick={() => onAsk(q)}
                  disabled={loading}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs font-medium text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/50 hover:text-blue-800"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((turn) =>
            turn.role === "user" ? (
              <div key={turn.id} className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-blue-600 px-4 py-2.5 text-sm text-white shadow-sm">
                  {turn.question}
                </div>
              </div>
            ) : turn.answer ? (
              <AnswerCard
                key={turn.id}
                turnId={turn.id}
                answer={turn.answer}
                activeCitationKey={activeCitationKey}
                onSelectCitation={onSelectCitation}
              />
            ) : null
          )
        )}

        {loading && (
          <div className="flex items-center gap-2.5 rounded-xl border border-blue-100 bg-white p-4 text-xs text-slate-600 shadow-sm">
            <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
            Searching policy sections, checking verbatim quotes, and translating jargon...
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      <form onSubmit={handleSubmit} className="border-t border-slate-200 bg-white p-3">
        <div className="flex items-center gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask in plain English (e.g., 'Am I covered for kidney stones?')..."
            disabled={loading}
            className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-blue-500 focus:outline-none disabled:bg-slate-100"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </form>
    </div>
  );
}

function AnswerCard({
  turnId,
  answer,
  activeCitationKey,
  onSelectCitation,
}: {
  turnId: string;
  answer: VerifiedPolicyAnswer;
  activeCitationKey: string | null;
  onSelectCitation: (citation: VerifiedCitation, key: string) => void;
}) {
  if (answer.status === "NOT_MENTIONED_IN_POLICY") {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-amber-800">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span className="text-xs font-bold uppercase tracking-wide">Not Stated in Your Policy</span>
        </div>
        <p className="mt-2 text-sm text-slate-800">{answer.direct_answer}</p>
        {answer.not_found_reason && (
          <p className="mt-1 text-xs text-amber-900/80">{answer.not_found_reason}</p>
        )}
        {(answer.searched_section_refs?.length || answer.searched_sections.length > 0) && (
          <div className="mt-3 border-t border-amber-200/70 pt-2">
            <p className="text-[11px] font-medium text-amber-900">Sections checked (click to view in PDF):</p>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {answer.searched_section_refs && answer.searched_section_refs.length > 0
                ? answer.searched_section_refs.slice(0, 5).map((ref, idx) => {
                    const key = `${turnId}-sec-${idx}`;
                    const isActive = activeCitationKey === key;
                    return (
                      <button
                        key={key}
                        onClick={() =>
                          onSelectCitation(
                            {
                              page_number: ref.page_number,
                              source_quote: ref.section_path,
                              matched_text: ref.section_path,
                              match_score: 100,
                              verified: true,
                              bboxes: ref.bboxes,
                            },
                            key
                          )
                        }
                        className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition ${
                          isActive
                            ? "border-amber-500 bg-amber-100 text-amber-950 ring-1 ring-amber-500"
                            : "border-amber-200 bg-white text-amber-900 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-800"
                        }`}
                      >
                        <MapPin className="h-3 w-3 shrink-0" />
                        <span>{ref.section_path}</span>
                        <span className="text-amber-700/80">(p.{ref.page_number})</span>
                      </button>
                    );
                  })
                : answer.searched_sections.slice(0, 4).map((sec, idx) => (
                    <span
                      key={idx}
                      className="rounded-md border border-amber-200/80 bg-white/70 px-2 py-0.5 text-[11px] text-amber-900"
                    >
                      {sec}
                    </span>
                  ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {answer.status === "AMBIGUOUS" ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
            <BookOpen className="h-3.5 w-3.5" /> General Policy Rules Apply (Verified)
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
            <CheckCircle2 className="h-3.5 w-3.5" /> Zero-Trust Verified
          </span>
        )}
        {answer.expanded_terms.length > 0 && (
          <span className="text-[11px] text-slate-500">
            Also searched medical terms: <span className="font-medium text-slate-700">{answer.expanded_terms.slice(0, 5).join(", ")}</span>
          </span>
        )}
      </div>

      <p className="text-sm font-medium leading-relaxed text-slate-900">{answer.direct_answer}</p>

      <div className="space-y-3">
        {answer.claims.map((claim, ci) => (
          <div key={ci} className="rounded-lg border border-slate-100 bg-slate-50/80 p-3">
            <p className="text-xs font-semibold text-slate-900">{claim.claim_text}</p>
            <p className="mt-1 text-xs leading-relaxed text-slate-700">{claim.plain_english_explanation}</p>

            {claim.jargon_terms.length > 0 && (
              <div className="mt-2.5 grid gap-1.5">
                {claim.jargon_terms.map((jt, ji) => (
                  <div
                    key={ji}
                    className={`flex items-start gap-2 rounded-md px-2.5 py-1.5 text-[11px] ${
                      jt.category === "MEDICAL"
                        ? "bg-purple-50 text-purple-900"
                        : "bg-sky-50 text-sky-900"
                    }`}
                  >
                    {jt.category === "MEDICAL" ? (
                      <Stethoscope className="mt-0.5 h-3.5 w-3.5 shrink-0 text-purple-600" />
                    ) : (
                      <BookOpen className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-600" />
                    )}
                    <div>
                      <span className="font-semibold">{jt.term}:</span> {jt.plain_english_meaning}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="mt-2.5 space-y-1.5">
              {claim.citations.map((cit, qi) => {
                const key = `${turnId}-${ci}-${qi}`;
                const isActive = activeCitationKey === key;
                return (
                  <button
                    key={key}
                    onClick={() => onSelectCitation(cit, key)}
                    className={`w-full rounded-lg border p-2 text-left transition ${
                      isActive
                        ? "border-amber-400 bg-amber-50 ring-1 ring-amber-400"
                        : "border-slate-200 bg-white hover:border-blue-300 hover:bg-blue-50/40"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="inline-flex items-center gap-1 font-semibold text-blue-700">
                        <MapPin className="h-3 w-3" /> Page {cit.page_number} · Click to highlight in PDF
                      </span>
                      <span className="text-emerald-700 font-medium">{Math.round(cit.match_score)}% match</span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] italic text-slate-600">
                      &ldquo;{cit.matched_text || cit.source_quote}&rdquo;
                    </p>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {answer.dropped_unverified_claims > 0 && (
        <p className="text-[11px] text-amber-700">
          Note: {answer.dropped_unverified_claims} unverified statement(s) were filtered out because an exact PDF quote could not be confirmed.
        </p>
      )}
    </div>
  );
}
