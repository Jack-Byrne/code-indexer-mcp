---
name: Python Code Indexer
overview: "Design a Python-based code indexing system for AI agents: structural parsing into a SQLite-backed property graph, semantic chunking in ChromaDB with pluggable local and API embeddings, LLM-assisted summaries with hash caching, git-aware incremental updates, plus a CLI to scan/index and a FastMCP server over the same artifact directory."
todos:
  - id: scaffold-project
    content: Scaffold pyproject.toml, package layout, CLI (Typer), `.code-indexer/` workspace dir layout, config (paths, ignores, LLM, stores, embedding mode)
    status: completed
  - id: parse-and-graph
    content: Tree-sitter extraction + symbol/call/import graph + SQLite relational-graph persistence (nodes/edges schema, indexes, recursive CTE helpers)
    status: completed
  - id: chunk-embed
    content: Chunk builder; ChromaDB vector store (persistent client, collection per repo+embedding_model_id); dual EmbeddingProvider (local sentence-transformers + OpenAI-compatible API); hybrid optional BM25; dimension/metadata consistency per collection
    status: completed
  - id: llm-cache
    content: LLM batching + content-hash cache + flow summarization for entrypoints
    status: completed
  - id: incremental
    content: Git + non-git manifests, diff-driven reindex, vector/graph tombstones
    status: completed
  - id: mcp-fastmcp
    content: FastMCP server (stdio) with tools aligned to real workflows — code_search, graph walks/trace_flow, callers/callees, test discovery/similar_tests, outline_file/outline_component, index_refresh/status
    status: pending
isProject: false
---

# Python code indexer for agentic coding

## Goals (from you)

- **Ingest**: path to a git repo or plain directory.
- **Knowledge graph**: relationships among types, functions, modules, and higher-level “features” (user-defined groupings or inferred clusters).
- **Semantic search**: chunk files and logical units (functions/classes) into embeddings in a vector DB; bridge vague natural language to similar code.
- **LLM assistance**: classify/describe flows, symbols, and chunks in plain English during indexing.
- **Efficient freshness**: track code changes and update graph + vectors without re-running the LLM on unchanged content.

## Recommended architecture

```mermaid
flowchart LR
  subgraph ingest [Ingest]
    GitOrDir[GitOrDir]
    Walk[Walk_and_filter]
  end
  subgraph parse [Parse]
    TS[Tree_sitter_AST]
    Sym[Symbols_and_edges]
  end
  subgraph store [Stores]
    Graph[(Graph_DB)]
    Vec[(Vector_DB)]
    Meta[(Manifest_and_hashes)]
  end
  subgraph llm [LLM_layer]
    Cache[Content_hash_cache]
    Batch[Batched_descriptions]
  end
  GitOrDir --> Walk
  Walk --> TS
  TS --> Sym
  Sym --> Graph
  Sym --> Chunk[Chunk_builder]
  Chunk --> Vec
  Chunk --> Batch
  Batch --> Cache
  Cache --> Graph
  Cache --> Vec
  Meta --> Walk
  Meta --> Chunk
```

- **Structural layer**: [Tree-sitter](https://tree-sitter.github.io/tree-sitter/) (and language grammars) for a consistent AST across many languages; build symbols, scopes, `imports`, `calls`, `extends/implements`, and reference edges. This is the backbone of the graph and stable across LLM choices.
- **Graph store**: **SQLite as a relational property graph** (default). Kùzu was **archived** in late 2025; SQLite keeps dependencies minimal, is easy to ship with agents, and supports complex traversals via SQL. Optional later: external Neo4j, [DuckPGQ](https://duckdb.org/docs/stable/extensions/duckpgq) (if you adopt DuckDB for analytics), or a community Kùzu fork — not required for v1.
- **Vector store**: **[ChromaDB](https://www.trychroma.com/)** (embedded / persistent client) — collections live under the repo **artifact directory** (e.g. `.code-indexer/chroma/`). Use **one Chroma collection per logical index namespace** (recommended: `{repo_id}__{embedding_model_id}`) so dimensions and model lineage never collide. Store per-document metadata: chunk text (or retrieve from SQLite by id), path, symbol FQN / `chunk_node_id`, line range, language, **content_sha256**, **embedding_model_id**, `kind` (e.g. test vs prod), optional `is_test_file`.
- **Embeddings**: **two implementations behind one interface** — (1) **local**: `sentence-transformers` / compatible ONNX models; (2) **API**: OpenAI-compatible `/v1/embeddings` (OpenAI, Azure, many gateways). Config chooses provider + model; re-index required when switching model (new column or new vector table keyed by `embedding_model_id`).

## SQLite graph database: how it works

SQLite has no native “graph type”; you model **nodes and edges as tables** and query with joins or **recursive CTEs** for reachability. This is standard for embedded tooling (similar in spirit to how many ORMs store graphs).

**Core tables**

- **`nodes`**: `id` (integer PK), `repo_id` (text), `kind` (text enum: `file`, `module`, `symbol`, `chunk`, …), `stable_key` (text, unique per repo — e.g. FQN or `path#line`), `path` (nullable), `name`, `language`, `start_line`, `end_line`, `content_sha256` (nullable), `props` (JSON for extensibility — docstring excerpt, LLM summary fields, etc.).
- **`edges`**: `id`, `repo_id`, `src_id`, `dst_id`, `kind` (text: `imports`, `defines`, `calls`, `contains`, `chunk_of`, …), `props` (JSON optional).

**Indexes**

- `nodes(repo_id, stable_key)` unique; `nodes(repo_id, kind)`; `nodes(path)`; `edges(src_id)`, `edges(dst_id)`, `edges(repo_id, kind)` for fast neighborhood listing.

**Graph queries**

- **One hop**: `SELECT n.* FROM edges e JOIN nodes n ON n.id = e.dst_id WHERE e.src_id = ? AND e.kind = 'calls'`.
- **Multi-hop / reachability** (call chain, importers): SQLite **[recursive CTEs](https://www.sqlite.org/lang_with.html)** — seed with the start node, repeatedly join `edges` until the horizon or cycle guard. Wrap common patterns in small Python helpers (`neighbors`, `walk`, `callers(depth)`).

**Why this is enough for agents**

- MCP tools map naturally to **parameterized SQL** (symbol by FQN, callers, callees, file outline) without running another database process.
- You can add **`symbols` denormalized view** or materialized excerpts later if some queries get hot.

**Consistency with vectors**

- `chunks` can be rows in `nodes` (`kind='chunk'`) with `edges(kind='chunk_of')` to `symbol`/`file`, while **embedding vectors live in Chroma** with document ids aligned to **`chunk` node id** (or a deterministic `stable_key`) — same logical ID in SQLite and Chroma.

## Knowledge graph model (minimal but useful)

- **Nodes**: `File`, `Module`, `Symbol` (function/class/type/const), optionally `Feature` (see below), `Chunk` (embedding unit), `Commit` (optional provenance).
- **Edges**: `IMPORTS`, `DEFINES`, `CALLS`, `REFERENCES`, `INHERITS`, `CONTAINS` (file/module hierarchy), `CHUNK_OF` (chunk → symbol/file). Optionally `TESTS` if you parse test frameworks.
- **Features**: either manual tags in config, or **community detection / clustering** on the call graph + doc similarity; LLM can *name* clusters in a second pass (rare) rather than per symbol.

## Chunking strategy

- **Primary chunks**: one per top-level symbol (class/method/function) with trimmed body + signature + docstring + imports header (bounded size).
- **Secondary chunks**: file-level “overview” for small files; sliding windows only for huge functions (with overlap metadata to dedupe hits).
- **Metadata on every chunk**: `repo_id`, `rev` or `working_tree_hash`, `path`, `start_line`, `end_line`, `symbol_id`, `language`, `content_sha256`.

## LLM usage (efficient and deterministic)

- **Never key cache on path alone** — use `content_sha256` of the canonical chunk text (and optionally parent symbol list for “flow” summaries).
- **Pipeline**:
  1. Structural index + graph edges without LLM (cheap, always on).
  2. New or changed chunks only → optional **one-line title** + **2–4 sentence description** + **tags** (stored on graph node or sidecar table).
  3. **Flow summaries**: build a small subgraph (e.g. callees 1–2 hops) → single LLM call per *connected component* or per entrypoint, not per line.
- **Batch requests** and cap tokens; **skip** LLM for generated/vendor paths via ignore rules (`.gitignore` + extra denylist).

## Change tracking and incremental index

- **Git mode**: index at a **specific commit** or `HEAD`; store `commit_sha` in manifest. On update:
  - `git diff --name-only` / rename detection between old and new revision.
  - For changed paths only: re-parse, patch graph (delete stale symbol IDs for that file subtree), re-chunk, re-embed changed chunks, run LLM only for chunks whose `content_sha256` is new.
- **Directory mode (no git)**: maintain a **manifest** of `{path → mtime, size, content_sha256}` (hash after filter); same incremental logic.
- **Deletions**: tombstone or purge symbols/chunks/vectors for removed paths.
- **Optional**: periodic **full reconcile** (e.g. weekly) to fix drift.

## CLI and MCP (FastMCP)

- **Artifact directory** (per targeted repo): e.g. `.code-indexer/` or configurable — contains `graph.sqlite`, **Chroma persistence path** (`chroma/` or similar), manifest (`last_commit`, file hashes), config snapshot, optional LLM cache SQLite. CLI and MCP both read/write **the same paths** so a scan/index updates what the server sees on the next tool call (or expose `refresh` that reopen connections).

- **CLI commands** (Typer): `scan` / `index` (full or incremental), `status`, `search` (hybrid/vector/keyword), `graph query` helpers or exported SQL paths, `embeddings reindex` (when changing model). One binary entrypoint, e.g. `code-indexer`.

- **MCP with [FastMCP](https://github.com/PrefectHQ/fastmcp)** ([docs](https://gofastmcp.com/)): Python package `fastmcp` — define tools with `@mcp.tool`, run **stdio** by default for Cursor/Claude Desktop. Example tools: `code_search` (vector + optional keyword), `get_symbol`, `get_callers` / `get_callees`, `outline_file`, `get_import_graph` (subgraph), `trace_flow` (bounded path / subgraph between entry and sinks), `find_tests` / `similar_tests` (path + vector filters), `index_refresh` / `index_status`. Use **resources** optionally for “read index metadata” or small static snippets.

- **Process model**: MCP server process receives env or args pointing at **which index directory / repo root**; for multiple projects use multiple MCP server entries in the client config or a wrapper that selects `repo_id`.

## Representative user prompts (what you want agents to do)

These are **concrete workflows** the index and MCP should support; they drive which metadata we store and which tools get first-class support.

### 1. “Write unit tests for this new feature — follow our DB patterns.”

- **Retrieval**: hybrid **semantic search** over chunks tagged or path-matched as **tests** (e.g. `**/test_*`, `**/*.test.*`, `**/*.spec.*`, framework heuristics) plus **keyword/BM25** for tokens like table names, ORM, fixtures.
- **Graph**: link **`tests`** edges or `references` from test symbols to modules they import; optional **“similar test”** = nearest neighbors in vector space restricted to `kind=test` nodes.
- **Agent loop**: `code_search` (natural language feature) → open implementation files → `find_tests` / `similar_tests` for the same package or DB layer → return **snippets + paths + naming/setup patterns** so the model copies conventions (factories, DB truncation, transaction patterns).
- **Indexer**: persist `node.props.test_framework` / `is_test_file` from path + ast hints during ingest.

### 2. “Update this auth flow end-to-end for this parameter change.”

- **Retrieval**: start from **user-named symbol or vague phrase** → vector search for “auth”, “login”, “session”, middleware names; narrow with graph.
- **Graph**: **subgraph extraction** — from seed nodes (route handler, middleware, guard), walk `imports`, `calls`, `references` with depth and branch caps; produce an **ordered-ish impact set** (files + symbols). MCP: `trace_flow(seed, direction, depth)` or `get_auth_subgraph` implemented as parameterized graph walk + filters on path/symbol name.
- **Agent loop**: identify all nodes on path from HTTP entry to DB/session → apply parameter change consistently → `get_callers` on changed symbols to catch missed call sites.
- **Indexer**: optional **LLM or rules-generated `flow_summary`** on hot entrypoints (stored in `props`) to speed “where does auth live?” without extra LLM calls at query time.

### 3. “Flatten this component structure.”

- **Retrieval**: outline **one file** (`outline_file`) listing child components / imports; **vector search** for “wrapper” or the parent component name.
- **Graph**: **`contains` / `imports` / `references`** between TS/TSX files and exported symbols; child components as nodes with `defines` edges from file. Useful for listing **intermediate wrappers** to remove.
- **Agent loop**: map tree depth and duplication → refactor plan; impact via `get_callers` on removed components.

### 4. “Simplify React components — UI only; move logic into custom … hooks.”

- **Note on React idiom**: the maintainable pattern is usually **custom hooks** (e.g. `useAuthForm`) that encapsulate state, effects, and data fetching, with components mostly rendering JSX — not literally putting **all** logic into `useEffect`, which becomes hard to test and reason about. The indexer should still surface **hook calls vs render-only** structure so agents can split files confidently.

- **Retrieval / structure**: TS/TSX AST via tree-sitter — classify top-level **hook calls** (`use*`), event handlers, and **inline non-trivial logic** (heuristic: large callbacks, nested functions); chunk by component function or `function`/`const` export.

- **Graph**: component symbol → `calls` hook symbols (same file or imported); `imports` from `components/` vs `hooks/`. MCP: `outline_component(path)` returning **hooks used, child components, props**.

- **Agent loop**: agent proposes split: presentational component + `useXxx` hook file; index helps list **all call sites** and **tests** touching the component.

### Cross-cutting requirements from these prompts

- **Scoped search**: limit `code_search` by **directory, glob, language, or `kind` (test vs prod)**.
- **Impact before edit**: `callers`, `callees`, small **bounded subgraph** export (JSON) for “touch these files.”
- **Stable symbols for TS/React**: `stable_key` should include **exported name + file** (and namespace) so renames are detectable via hashes, not ambiguous paths alone.

## Additional features worth including (high value for coding agents)

1. **Hybrid retrieval**: BM25/ripgrep-style keyword index **plus** vectors — vague prompts use vectors; exact identifiers use keywords (language servers do this for a reason).
2. **Callers/callees and “impact” queries**: essential for refactors and “what breaks if I change X?”.
3. **Import graph and layered architecture hints**: detect cycles, suggest module boundaries.
4. **Test linkage**: map `test_*` / `describe` blocks to code under test when inferable.
5. **`README`/ADR/doc nodes**: ingest markdown as first-class nodes linked to paths — agents often need product context, not just code.
6. **Privacy and cost controls**: `.env` for secrets patterns, redact or exclude; max LLM spend per run; dry-run mode (structure only).
7. **Monorepo support**: multiple roots + `project_id` in metadata so searches can be scoped.
8. **Provenance**: store commit + optional blame for a chunk — helps agents reason about freshness and ownership.
9. **Confidence and versioning for LLM text**: label summaries as machine-generated; invalidate when `content_sha256` changes.
10. **Evaluation hooks**: small golden set of queries + expected files/symbols to regression-test retrieval after index changes.

## Suggested Python project layout (when you implement)

- `src/code_indexer/` — ingest, tree-sitter extractors per language, graph builder, chunker, `embeddings/` (local + API providers + protocol), vector store adapter, manifest/incremental, LLM client + cache.
- `src/code_indexer/mcp/server.py` — FastMCP app wiring tools to the core `Index` / `GraphStore` / `VectorStore` APIs.
- `pyproject.toml` dependencies: `fastmcp`, `typer`, `chromadb`, `sqlite3` (stdlib), tree-sitter stack. Optional extras: `local-embed` pulls `sentence-transformers` / `torch` (heavier); API path only needs `httpx` for embeddings if not using an official SDK.

## Resolved defaults (current plan)

- **Graph**: SQLite node/edge tables + indexes + recursive CTE helpers.
- **Vectors**: **ChromaDB** (persistent), collection naming tied to `repo_id` + `embedding_model_id`.
- **Embeddings**: support **both** local and OpenAI-compatible API via config; never mix vectors from different models in the same collection without explicit reindex.
- **Surfaces**: **CLI + FastMCP** sharing one artifact directory.

## Open decisions (optional later)

- Whether **hybrid BM25** is implemented via SQLite FTS, Chroma’s built-in where filters + manual keyword pass, or a small sidecar index.
- Whether to add DuckPGQ for heavy graph analytics in a separate phase.
