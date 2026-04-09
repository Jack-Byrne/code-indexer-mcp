from __future__ import annotations

import hashlib
from pathlib import Path

from code_indexer.config import IndexerConfig, write_config_snapshot
from code_indexer.embeddings.factory import make_embedding_provider
from code_indexer.graph.store import GraphStore
from code_indexer.index.git_util import git_head, is_git_repo
from code_indexer.index.manifest import Manifest, diff_files, load_manifest, save_manifest
from code_indexer.ingest.extract import extract_file
from code_indexer.ingest.hashutil import file_sha256
from code_indexer.ingest.walk import iter_source_files, language_for_path
from code_indexer.llm.cache import LLMCache
from code_indexer.llm.client import summarize_chunk
from code_indexer.paths import (
    artifact_root,
    chroma_path,
    graph_db_path,
    llm_cache_path,
    manifest_path,
    stable_repo_id,
)
from code_indexer.vector.chroma_store import ChromaIndex


def _module_stable_key(imp: str) -> str:
    base = imp.split()[0].split(",")[0].strip().strip("'\"")
    root = base.split(".")[0] if base else "unknown"
    return f"module:{root}"


class Indexer:
    def __init__(self, cfg: IndexerConfig) -> None:
        self.cfg = cfg
        self.repo_id = stable_repo_id(cfg.repo_root)
        self.art = artifact_root(cfg.repo_root, cfg.artifact_dir)
        self.graph = GraphStore(graph_db_path(self.art))
        self.embedder = make_embedding_provider(cfg)
        self.chroma = ChromaIndex(
            chroma_path(self.art),
            self.repo_id,
            cfg.embedding_model_id(),
        )
        self.llm_cache = LLMCache(llm_cache_path(self.art))

    def close(self) -> None:
        self.graph.close()
        self.llm_cache.close()

    def build_file_hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in iter_source_files(
            self.cfg.repo_root,
            self.cfg.extra_ignore_globs,
            max_file_bytes=self.cfg.max_file_bytes,
        ):
            rel = path.relative_to(self.cfg.repo_root).as_posix()
            hashes[rel] = file_sha256(path)
        return hashes

    def index_incremental(self) -> Manifest:
        self.art.mkdir(parents=True, exist_ok=True)
        write_config_snapshot(self.art, self.cfg)
        new_hashes = self.build_file_hashes()
        mpath = manifest_path(self.art)
        old = load_manifest(mpath)
        changed, removed, _ = diff_files(old, new_hashes)

        for rel in removed:
            deleted = self.graph.delete_nodes_for_path(self.repo_id, rel)
            self.chroma.delete_ids([str(i) for i in deleted])

        for rel in sorted(changed):
            path = self.cfg.repo_root / rel
            if path.is_file():
                self._index_one_file(path, rel)

        if is_git_repo(self.cfg.repo_root):
            head = git_head(self.cfg.repo_root)
        else:
            head = None
        new_manifest = Manifest(files=new_hashes, last_commit=head)
        save_manifest(mpath, new_manifest)
        return new_manifest

    def _index_one_file(self, path: Path, rel: str) -> None:
        deleted = self.graph.delete_nodes_for_path(self.repo_id, rel)
        self.chroma.delete_ids([str(i) for i in deleted])

        lang = language_for_path(path)
        fe = extract_file(self.cfg.repo_root, path, lang, self.cfg.chunk_max_chars)

        file_id = self.graph.upsert_node(
            self.repo_id,
            "file",
            fe.file_stable_key,
            path=rel,
            name=path.name,
            language=lang,
            content_sha256=fe.content_sha256,
            props={"is_test_file": fe.is_test_file},
        )

        module_ids: dict[str, int] = {}
        for imp in fe.imports:
            msk = _module_stable_key(imp)
            if msk not in module_ids:
                mid = self.graph.upsert_node(
                    self.repo_id,
                    "module",
                    msk,
                    path=None,
                    name=msk.removeprefix("module:"),
                    language=lang,
                    props={"import_source": imp[:300]},
                )
                module_ids[msk] = mid
            self.graph.add_edge(self.repo_id, file_id, module_ids[msk], "imports", {"raw": imp[:500]})

        sym_stable_to_id: dict[str, int] = {}
        name_to_ids: dict[str, list[int]] = {}
        for sym in fe.symbols:
            sid = self.graph.upsert_node(
                self.repo_id,
                "symbol",
                sym.stable_key,
                path=rel,
                name=sym.name,
                language=lang,
                start_line=sym.start_line,
                end_line=sym.end_line,
                props={"role": sym.kind, "is_test_file": fe.is_test_file},
            )
            sym_stable_to_id[sym.stable_key] = sid
            name_to_ids.setdefault(sym.name, []).append(sid)
            self.graph.add_edge(self.repo_id, file_id, sid, "contains")

        for caller_sk, callee in fe.calls:
            caller_id = sym_stable_to_id.get(caller_sk)
            if caller_id is None:
                continue
            targets = name_to_ids.get(callee, [])
            for tid in targets:
                if tid != caller_id:
                    self.graph.add_edge(self.repo_id, caller_id, tid, "calls", {"unresolved": False})
            if not targets:
                self.graph.add_edge(
                    self.repo_id,
                    caller_id,
                    file_id,
                    "references",
                    {"callee": callee, "unresolved": True},
                )

        texts: list[str] = []
        metas: list[dict[str, str | int | bool]] = []
        ids: list[str] = []
        model_id = self.cfg.embedding_model_id()

        for sym in fe.symbols:
            body = sym.snippet
            chunk_stable = f"chunk:{sym.stable_key}"
            chunk_hash = hashlib.sha256(body.encode("utf-8", errors="replace")).hexdigest()
            llm_props: dict[str, object] = {}
            if self.cfg.llm_enabled:
                cached = self.llm_cache.get(chunk_hash)
                if cached:
                    llm_props = {"llm": cached}
                else:
                    try:
                        summary = summarize_chunk(self.cfg, body, rel)
                        self.llm_cache.set(chunk_hash, summary)
                        llm_props = {"llm": summary}
                    except Exception:
                        llm_props = {}

            cid = self.graph.upsert_node(
                self.repo_id,
                "chunk",
                chunk_stable,
                path=rel,
                name=sym.name,
                language=lang,
                start_line=sym.start_line,
                end_line=sym.end_line,
                content_sha256=chunk_hash,
                props={"symbol_stable_key": sym.stable_key, **llm_props},
            )
            sym_id = sym_stable_to_id[sym.stable_key]
            self.graph.add_edge(self.repo_id, cid, sym_id, "chunk_of")

            texts.append(body)
            ids.append(str(cid))
            metas.append(
                {
                    "path": rel,
                    "symbol": sym.name,
                    "symbol_stable_key": sym.stable_key,
                    "start_line": sym.start_line,
                    "end_line": sym.end_line,
                    "language": lang,
                    "content_sha256": chunk_hash,
                    "embedding_model_id": model_id,
                    "is_test_file": fe.is_test_file,
                    "repo_id": self.repo_id,
                }
            )

        if texts:
            embs = self.embedder.embed_texts(texts)
            self.chroma.upsert_chunks(ids=ids, embeddings=embs, documents=texts, metadatas=metas)
