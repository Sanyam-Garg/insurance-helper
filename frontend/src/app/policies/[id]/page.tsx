"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ShieldCheck } from "lucide-react";
import ChatPane, { UiChatTurn } from "@/components/ChatPane";
import PdfHighlighterPane from "@/components/PdfHighlighterPane";
import {
  API_URL,
  askPolicyQuestion,
  BBox,
  fetchChatMessages,
  fetchChatSessions,
  fetchVersionDetail,
  PolicyVersionDetail,
  VerifiedCitation,
  VerifiedPolicyAnswer,
} from "@/lib/api";

export default function PolicyWorkspacePage({ params }: { params: Promise<{ id: string }> }) {
  const { id: versionId } = use(params);

  const [detail, setDetail] = useState<PolicyVersionDetail | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<UiChatTurn[]>([]);
  const [loadingAsk, setLoadingAsk] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);

  const [activePage, setActivePage] = useState(1);
  const [highlights, setHighlights] = useState<BBox[]>([]);
  const [activeCitationKey, setActiveCitationKey] = useState<string | null>(null);

  useEffect(() => {
    async function init() {
      try {
        const [vDetail, sessions] = await Promise.all([
          fetchVersionDetail(versionId),
          fetchChatSessions(versionId),
        ]);
        setDetail(vDetail);
        if (sessions.length > 0) {
          const latest = sessions[0];
          setSessionId(latest.id);
          const msgs = await fetchChatMessages(latest.id);
          setTurns(
            msgs.map((m) =>
              m.role === "user"
                ? { id: m.id, role: "user", question: m.content_json.question || "" }
                : { id: m.id, role: "assistant", answer: m.content_json as VerifiedPolicyAnswer }
            )
          );
        }
      } catch (err) {
        setAskError(err instanceof Error ? err.message : "Failed to load policy");
      }
    }
    init();
  }, [versionId]);

  async function handleAsk(question: string) {
    const tempUserId = `user-${Date.now()}`;
    setTurns((prev) => [...prev, { id: tempUserId, role: "user", question }]);
    setLoadingAsk(true);
    setAskError(null);

    try {
      const res = await askPolicyQuestion(versionId, question, sessionId);
      setSessionId(res.session_id);
      setTurns((prev) => [...prev, { id: res.message_id, role: "assistant", answer: res.answer }]);

      // Auto-jump to the first verified citation so the user immediately sees the proof
      const firstCit = res.answer.claims?.[0]?.citations?.[0];
      if (firstCit) {
        setActivePage(firstCit.page_number);
        setHighlights(firstCit.bboxes);
        setActiveCitationKey(`${res.message_id}-0-0`);
      }
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Failed to ask question");
    } finally {
      setLoadingAsk(false);
    }
  }

  function handleSelectCitation(cit: VerifiedCitation, key: string) {
    setActivePage(cit.page_number);
    setHighlights(cit.bboxes);
    setActiveCitationKey(key);
  }

  function handleNewChat() {
    setSessionId(null);
    setTurns([]);
    setHighlights([]);
    setActiveCitationKey(null);
    setAskError(null);
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Library
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold text-slate-900">
                {detail ? `${detail.insurer_name} — ${detail.policy_name}` : "Loading Policy..."}
              </h1>
              {detail && (
                <span className="rounded bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700">
                  {detail.policy_year}
                </span>
              )}
            </div>
            {detail && (
              <p className="text-[11px] text-slate-500">
                {detail.original_filename} · {detail.total_pages} pages
              </p>
            )}
          </div>
        </div>

        <div className="hidden items-center gap-1.5 text-xs font-medium text-emerald-700 sm:flex">
          <ShieldCheck className="h-4 w-4" /> Zero-Trust Verifier Active
        </div>
      </header>

      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12">
        <div className="min-h-0 border-r border-slate-200 lg:col-span-5">
          <ChatPane
            turns={turns}
            loading={loadingAsk}
            error={askError}
            activeCitationKey={activeCitationKey}
            onAsk={handleAsk}
            onNewChat={handleNewChat}
            onSelectCitation={handleSelectCitation}
          />
        </div>
        <div className="min-h-0 lg:col-span-7">
          <PdfHighlighterPane
            pdfUrl={`${API_URL}/api/policies/versions/${versionId}/pdf`}
            activePage={activePage}
            highlights={highlights}
            onPageChange={setActivePage}
          />
        </div>
      </main>
    </div>
  );
}
