from __future__ import annotations

import json
import os
from pathlib import Path

import typer

from code_indexer.config import IndexerConfig, write_config_snapshot
from code_indexer.index.indexer import Indexer
from code_indexer.index.manifest import load_manifest
from code_indexer.paths import artifact_root, manifest_path
from code_indexer.explore import build_report, export_full_graph
from code_indexer.runtime import IndexRuntime

app = typer.Typer(no_args_is_help=True, help="Code indexer: SQLite graph + ChromaDB + MCP.")


@app.callback()
def main() -> None:
    pass


@app.command("index")
def index_cmd(
    root: Path = typer.Option(Path("."), "--root", "-r", help="Repository root"),
    artifact_dir: str = typer.Option(".code-indexer", "--artifact", help="Artifact directory name under root"),
    embedding_provider: str = typer.Option(
        None, "--embedding-provider", help="api | local (default env or api)"
    ),
    embedding_model: str = typer.Option(None, "--embedding-model"),
    llm: bool = typer.Option(False, "--llm", help="Run LLM summaries for new chunks (needs API key)"),
) -> None:
    root = root.resolve()
    cfg = IndexerConfig.from_env_and_cli(
        root,
        artifact_dir=artifact_dir,
        embedding_provider=embedding_provider,
        embedding_model=embedding_model,
        llm=llm,
    )
    art = artifact_root(root, artifact_dir)
    art.mkdir(parents=True, exist_ok=True)
    write_config_snapshot(art, cfg)
    ix = Indexer(cfg)
    try:
        m = ix.index_incremental()
    finally:
        ix.close()
    typer.echo(f"Indexed. Files={len(m.files)} commit={m.last_commit!r}")


@app.command("explore")
def explore_cmd(
    root: Path = typer.Option(Path("."), "--root", "-r"),
    artifact_dir: str = typer.Option(".code-indexer", "--artifact"),
    json_out: bool = typer.Option(False, "--json", help="Print full report as JSON"),
    sample: int = typer.Option(25, "--sample", help="How many nodes/edges to preview"),
    export_graph: Path | None = typer.Option(
        None,
        "--export-graph",
        help="Write nodes+edges JSON for external graph viewers (Graphviz, D3, etc.)",
    ),
) -> None:
    """Show where the index lives, counts, and sample rows so nothing feels like a black box."""
    root = root.resolve()
    if export_graph:
        data = export_full_graph(root, artifact_dir)
        export_graph.parent.mkdir(parents=True, exist_ok=True)
        export_graph.write_text(json.dumps(data, indent=2), encoding="utf-8")
        typer.echo(f"Wrote graph export ({len(data['nodes'])} nodes, {len(data['edges'])} edges) to {export_graph}")
    report = build_report(root, artifact_dir, sample_limit=sample, edge_sample_limit=sample)
    if json_out:
        typer.echo(json.dumps(report, indent=2, default=str))
        return
    if "error" in report and "graph" not in report:
        typer.secho(report.get("error", "missing index"), fg=typer.colors.RED)
        raise typer.Exit(1)
    typer.secho(f"repo_id: {report['repo_id']}", bold=True)
    typer.echo(f"artifact: {report['artifact_dir']}")
    typer.echo("paths:")
    for k, v in report["paths"].items():
        typer.echo(f"  {k}: {v}")
    g = report.get("graph", {})
    if g:
        typer.echo(f"\ngraph: {g.get('total_nodes', 0)} nodes, {g.get('total_edges', 0)} edges")
        typer.echo("  nodes by kind: " + ", ".join(f"{k}={v}" for k, v in g.get("nodes_by_kind", {}).items()))
        typer.echo("  edges by kind: " + ", ".join(f"{k}={v}" for k, v in g.get("edges_by_kind", {}).items()))
    ch = report.get("chroma", {})
    if ch and "error" not in ch:
        typer.echo(f"\nchroma: {ch.get('document_count', 0)} vectors in collection {ch.get('collection_name')!r}")
        typer.echo(f"  persist: {ch.get('persist_path')}")
    elif ch:
        typer.echo(f"\nchroma: {ch.get('error')} ({ch.get('path')})")
    typer.echo("\n--- sample nodes (trimmed) ---")
    for row in report.get("sample_nodes", [])[: sample]:
        typer.echo(
            f"  [{row['id']}] {row['kind']:<8} {row.get('path') or ''}:{row.get('start_line') or ''}  {row.get('name') or ''}"
        )
    typer.echo("\n--- sample edges ---")
    for row in report.get("sample_edges", [])[: sample]:
        typer.echo(
            f"  {row['kind']:<12} {row.get('src_name')} ({row.get('src_path')}) -> {row.get('dst_name')} ({row.get('dst_path')})"
        )
    typer.echo(
        "\nTip: open graph.sqlite with DB Browser for SQLite, or run:\n"
        f"  sqlite3 {report['paths']['graph_sqlite']} \"SELECT kind,count(*) FROM nodes GROUP BY kind;\""
    )
    if not export_graph:
        typer.echo('Tip: `code-indexer explore --json` dumps everything including Chroma peek; `--export-graph out.json` for graphs.')


@app.command("status")
def status_cmd(
    root: Path = typer.Option(Path("."), "--root", "-r"),
    artifact_dir: str = typer.Option(".code-indexer", "--artifact"),
) -> None:
    root = root.resolve()
    m = load_manifest(manifest_path(artifact_root(root, artifact_dir)))
    typer.echo(json.dumps(m.to_dict(), indent=2))


@app.command("search")
def search_cmd(
    query: str = typer.Argument(..., help="Natural language query"),
    root: Path = typer.Option(Path("."), "--root", "-r"),
    artifact_dir: str = typer.Option(".code-indexer", "--artifact"),
    k: int = typer.Option(10, "--k"),
    tests_only: bool = typer.Option(False, "--tests-only"),
) -> None:
    root = root.resolve()
    rt = IndexRuntime.from_root(root, artifact_dir=artifact_dir)
    try:
        qv = rt.embedder.embed_texts([query])
        where = {"is_test_file": True} if tests_only else None
        res = rt.chroma.query(qv, n_results=k, where=where)
        typer.echo(json.dumps(res, indent=2))
    finally:
        rt.close()


@app.command("mcp")
def mcp_cmd(
    root: Path = typer.Option(
        None,
        "--root",
        "-r",
        help="Repository root (default: CODE_INDEXER_ROOT or cwd)",
    ),
    artifact_dir: str = typer.Option(".code-indexer", "--artifact"),
) -> None:
    """Run MCP server (stdio). Uses same artifact dir as index."""
    r = root or Path(os.environ.get("CODE_INDEXER_ROOT", ".")).resolve()
    os.environ["CODE_INDEXER_ROOT"] = str(r)
    os.environ["CODE_INDEXER_ARTIFACT"] = artifact_dir
    from code_indexer.mcp.server import run_mcp

    run_mcp()


def run() -> None:
    app()


if __name__ == "__main__":
    run()
