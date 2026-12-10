# PolicyLens — Health Insurance Policy Assistant

A local-first web application that helps a layperson read, understand, and verify their health insurance policy with zero guesswork.

## Implemented So Far (Phases 1 & 2)

- **Hybrid Digital + OCR Policy Ingestion**: Extracts word-level bounding-box coordinates (`PyMuPDF`), multi-column tables (`pdfplumber`), repeating header/footer stripping, and scanned-page OCR fallback (`RapidOCR`).
- **Zero-Trust Hybrid RAG & Verifier**: Combines `pgvector` semantic search and PostgreSQL `tsvector` keyword search (RRF), expands everyday layperson queries (*kidney stones*, *MRI scan*, *heart stents*) to clinical terminology on retrieval, verifies every `source_quote` verbatim against the source PDF page before display, and enforces fail-closed negative rejection.
- **Plain-English Split-Screen UI**: Interactive `pdfjs-dist` PDF viewer paired with plain-English Q&A, Medical & Insurance jargon cards, and click-to-highlight citation & section pills.

## Quickstart (Local on macOS / Apple Silicon)

1. Start PostgreSQL (`pgvector`) and apply migrations:
   ```bash
   cp .env.example .env
   make db-up
   make migrate
   ```
2. Install dependencies and pull local Ollama models:
   ```bash
   ollama pull nomic-embed-text
   ollama pull qwen2.5:7b-instruct
   python3 -m venv backend/.venv
   backend/.venv/bin/pip install -e "backend[dev]"
   cd frontend && npm install && cd ..
   ```
3. Run backend and frontend in two terminals:
   ```bash
   make backend
   make frontend
   ```
4. Run tests:
   ```bash
   make test
   cd frontend && npm run typecheck
   ```
