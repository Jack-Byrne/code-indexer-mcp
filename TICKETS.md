# Backlog tickets (from indexer plan + follow-ups)

Use your tracker (GitHub Issues, Jira, etc.) by copying titles/descriptions below. IDs are local references.

---

## P0 — Search quality

### TICKET-01 — Hybrid retrieval (BM25 / keyword + dense vectors)

**Source:** Plan “Open decisions” + Additional feature #1.

**Problem:** Vague prompts need vectors; exact symbols and identifiers need lexical match. Today search is dense-only on raw code chunks.

**Scope (pick one path in implementation):**

- SQLite FTS5 over chunk text and/or symbol names; merge ranks with Chroma scores, or  
- Chroma `where` + keyword pass, or  
- Small sidecar inverted index.

**Acceptance:** CLI `search` and MCP `code_search` accept a mode or blend weights; documented behavior for identifier-heavy queries.

---

### TICKET-02 — Vectorize LLM summaries (plain-language in semantic space)

**Source:** Product request (summaries exist in graph `props` but are not embedded).

**Current behavior:** With `--llm`, summaries are stored on chunk nodes (`props.llm`) and in `llm_cache.sqlite`. Chroma `documents` and embeddings are **code snippets only**, so natural-language queries like “where is auth handled?” under-hit unless wording appears in code.

**Proposed behavior (choose in design):**

1. **Single-vector (simplest):** Build an embedding string  
   `"{title}\n{description}\n{tags}\n\n---\n{code_excerpt}"`  
   (or prepend summary only when `--llm` ran). One Chroma row per chunk; `document` stores the same string for debugging.

2. **Dual-vector:** Second Chroma collection (or second document id per chunk) keyed by `summary:{chunk_stable_key}` embedding title+description+tags only; MCP merges results from both (max or RRF).

3. **Config flag:** `--embed-with-llm-text` / `embedding_document_mode: code | summary | concat`.

**Acceptance:** After index with `--llm`, `code_search` for a paraphrase of a summary returns the relevant chunk in top-k without that phrase in source code; `explore --json` shows which text was embedded; re-index invalidates when summary or code hash changes.

---

### TICKET-03 — Scoped search (directory / glob / language / test-only)

**Source:** Plan “Cross-cutting requirements” + representative prompts.

**Scope:** Extend `code_search` / CLI with `path_prefix`, `glob`, `language`, `tests_only` consistently; Chroma metadata already has several fields—ensure filters are documented and applied in MCP.

**Acceptance:** Documented examples; integration test for at least one filter path.

---

## P1 — Graph & incremental (plan gaps)

### TICKET-04 — Git-aware incremental file set (optional optimization)

**Source:** Plan “Change tracking” — use `git diff` between manifest commits to narrow changed paths.

**Current:** Manifest hashes every file; incremental diff is hash-based (correct but re-reads all files for hashing).

**Scope:** If `.git` present and `last_commit` stored, optionally use `git diff --name-only OLD..NEW` to prioritize or validate changed paths.

**Acceptance:** Documented; falls back to hash manifest if git unavailable.

---

### TICKET-05 — Flow-level LLM summaries (batched, not per line)

**Source:** Plan LLM pipeline #3 (“Flow summaries: subgraph → single LLM call per entrypoint”).

**Scope:** Detect entrypoints (e.g. CLI `main`, HTTP handlers if heuristics exist); build callees 1–2 hops; one LLM call per component; store on graph node or sidecar with **content hash** cache.

**Acceptance:** Off by default flag; does not run LLM on every symbol.

---

### TICKET-06 — `get_import_graph` / cycle hints (MCP)

**Source:** Plan MCP examples + Additional feature #3.

**Scope:** MCP tool returning import subgraph for a file/module; optional simple cycle listing for same-layer imports.

**Acceptance:** Returns JSON nodes/edges or file pairs; works on current SQLite schema.

---

## P2 — Product / agent UX

### TICKET-07 — Test linkage (`test` → code under test)

**Source:** Additional feature #4; representative prompt “write tests like ours”.

**Scope:** Heuristics (pytest, jest) to link test symbols to imported modules under test; optional `tests` edge.

---

### TICKET-08 — First-class doc nodes (README / ADR / markdown)

**Source:** Additional feature #5.

**Scope:** Ingest markdown as `file`/`doc` chunks with links to paths; include in vector search with clear `kind` metadata.

---

### TICKET-09 — Monorepo `project_id` / multiple roots

**Source:** Additional feature #7.

**Scope:** Config for multiple index roots; metadata on all chunks; scoped search.

---

### TICKET-10 — Provenance (commit / optional blame per chunk)

**Source:** Additional feature #8.

**Scope:** Manifest already stores `last_commit`; extend chunk metadata with commit at index time; optional `git blame` for chunk lines (expensive—behind flag).

---

### TICKET-11 — Privacy & cost controls

**Source:** Additional feature #6.

**Scope:** Denylist paths, max LLM tokens per run, dry-run structure-only index, redaction patterns.

---

### TICKET-12 — Evaluation / regression harness for retrieval

**Source:** Additional feature #10.

**Scope:** Small YAML/JSON of query → expected paths or symbol keys; pytest runs after index in CI (optional job).

---

## P3 — Later / optional

### TICKET-13 — DuckPGQ or external graph analytics

**Source:** Plan “Open decisions.”

**Scope:** Only if SQLite graph queries become a bottleneck; export or mirror for analytics.

---

## Done in v0.1 (reference)

- SQLite property graph + incremental hash manifest  
- Tree-sitter extractors + Chroma + local/API embeddings  
- FastMCP tools (`code_search`, `trace_flow`, callers/callees, `explore`, etc.)  
- LLM per-chunk summaries cached by content hash (graph only, **not** yet in vectors — see TICKET-02)  
- `code-indexer explore` for transparency  
