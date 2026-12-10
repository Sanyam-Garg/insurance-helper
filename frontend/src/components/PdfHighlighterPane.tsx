"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Loader2, ZoomIn, ZoomOut } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { BBox } from "@/lib/api";

interface PdfHighlighterPaneProps {
  pdfUrl: string;
  activePage: number;
  highlights: BBox[];
  onPageChange: (page: number) => void;
}

export default function PdfHighlighterPane({
  pdfUrl,
  activePage,
  highlights,
  onPageChange,
}: PdfHighlighterPaneProps) {
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [totalPages, setTotalPages] = useState(0);
  const [scale, setScale] = useState(1.15);
  const [loadingDoc, setLoadingDoc] = useState(true);
  const [docError, setDocError] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 });

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const firstHighlightRef = useRef<HTMLDivElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    let loadingTask: { destroy: () => Promise<void>; promise: Promise<PDFDocumentProxy> } | null = null;

    async function load() {
      setLoadingDoc(true);
      setDocError(null);
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
        loadingTask = pdfjs.getDocument({ url: pdfUrl });
        const loadedDoc = await loadingTask.promise;
        if (!cancelled) {
          setPdfDoc(loadedDoc);
          setTotalPages(loadedDoc.numPages);
        }
      } catch (err) {
        if (!cancelled) {
          setDocError(err instanceof Error ? err.message : "Failed to load PDF");
        }
      } finally {
        if (!cancelled) setLoadingDoc(false);
      }
    }

    load();
    return () => {
      cancelled = true;
      void loadingTask?.destroy();
    };
  }, [pdfUrl]);

  useEffect(() => {
    if (!pdfDoc || activePage < 1 || activePage > pdfDoc.numPages) return;
    let cancelled = false;
    let renderTask: { cancel: () => void; promise: Promise<void> } | null = null;

    async function renderPage() {
      if (!pdfDoc) return;
      const page = await pdfDoc.getPage(activePage);
      if (cancelled) return;

      const viewport = page.getViewport({ scale });
      const dpr = window.devicePixelRatio || 1;
      const canvas = canvasRef.current;
      if (!canvas) return;

      canvas.width = Math.floor(viewport.width * dpr);
      canvas.height = Math.floor(viewport.height * dpr);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      setPageSize({ width: viewport.width, height: viewport.height });

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      renderTask = page.render({ canvasContext: ctx, viewport, canvas });
      try {
        await renderTask.promise;
      } catch {
        // Ignore cancelled render tasks during rapid page/zoom switches
      }
    }

    renderPage();
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pdfDoc, activePage, scale]);

  const pageHighlights = highlights.filter((h) => h.page_number === activePage);

  useEffect(() => {
    if (pageHighlights.length > 0 && firstHighlightRef.current) {
      firstHighlightRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, [activePage, highlights, pageHighlights.length]);

  return (
    <div className="flex h-full flex-col bg-slate-200">
      <div className="flex items-center justify-between border-b border-slate-300 bg-white px-4 py-2.5 text-xs">
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => onPageChange(Math.max(1, activePage - 1))}
            disabled={activePage <= 1}
            className="rounded border border-slate-200 p-1 hover:bg-slate-100 disabled:opacity-40"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="min-w-[90px] text-center font-medium text-slate-700">
            Page {activePage} / {totalPages || "—"}
          </span>
          <button
            onClick={() => onPageChange(Math.min(totalPages || 1, activePage + 1))}
            disabled={!totalPages || activePage >= totalPages}
            className="rounded border border-slate-200 p-1 hover:bg-slate-100 disabled:opacity-40"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          {pageHighlights.length > 0 && (
            <span className="mr-2 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800">
              {pageHighlights.length} highlighted spot{pageHighlights.length > 1 ? "s" : ""}
            </span>
          )}
          <button
            onClick={() => setScale((s) => Math.max(0.6, Number((s - 0.15).toFixed(2))))}
            className="rounded border border-slate-200 p-1 hover:bg-slate-100"
            title="Zoom out"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="min-w-[46px] text-center font-medium text-slate-700">{Math.round(scale * 100)}%</span>
          <button
            onClick={() => setScale((s) => Math.min(2.4, Number((s + 0.15).toFixed(2))))}
            className="rounded border border-slate-200 p-1 hover:bg-slate-100"
            title="Zoom in"
          >
            <ZoomIn className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div ref={scrollContainerRef} className="flex-1 overflow-auto p-6">
        {loadingDoc ? (
          <div className="flex h-64 items-center justify-center gap-2 text-sm text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin" /> Loading policy PDF...
          </div>
        ) : docError ? (
          <div className="mx-auto max-w-md rounded-lg bg-red-50 p-4 text-xs text-red-700">{docError}</div>
        ) : (
          <div className="mx-auto flex justify-center">
            <div
              className="relative bg-white shadow-lg"
              style={{ width: pageSize.width || "auto", height: pageSize.height || "auto" }}
            >
              <canvas ref={canvasRef} className="block" />
              {pageSize.width > 0 && (
                <div className="pointer-events-none absolute inset-0">
                  {pageHighlights.map((box, idx) => (
                    <div
                      key={`${box.page_number}-${idx}-${box.x0}-${box.y0}`}
                      ref={idx === 0 ? firstHighlightRef : undefined}
                      className="absolute rounded-sm bg-amber-300/45 ring-2 ring-amber-500 transition-all"
                      style={{
                        left: `${box.x0 * 100}%`,
                        top: `${box.y0 * 100}%`,
                        width: `${Math.max(0.01, box.x1 - box.x0) * 100}%`,
                        height: `${Math.max(0.01, box.y1 - box.y0) * 100}%`,
                      }}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
