from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("sentence_transformers")

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import TextContent

from code_indexer.config import IndexerConfig, write_config_snapshot
from code_indexer.index.indexer import Indexer
from code_indexer.paths import artifact_root

pytestmark = pytest.mark.integration

ARTIFACT_DIR = ".code-indexer-it"


@pytest.fixture(scope="module")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def indexed_repo(repo_root: Path) -> Path:
    """Build graph + Chroma index for this repository under a dedicated artifact dir."""
    cfg = IndexerConfig.from_env_and_cli(
        repo_root,
        artifact_dir=ARTIFACT_DIR,
        embedding_provider="local",
        embedding_model="all-MiniLM-L6-v2",
    )
    art = artifact_root(repo_root, ARTIFACT_DIR)
    art.mkdir(parents=True, exist_ok=True)
    write_config_snapshot(art, cfg)
    ix = Indexer(cfg)
    try:
        ix.index_incremental()
    finally:
        ix.close()
    return repo_root


def _tool_text(result) -> str:
    assert not result.isError
    parts: list[str] = []
    for block in result.content:
        if isinstance(block, TextContent):
            parts.append(block.text)
    return "\n".join(parts)


@pytest.mark.asyncio
async def test_mcp_stdio_tools(indexed_repo: Path) -> None:
    env = {**os.environ, "CODE_INDEXER_ROOT": str(indexed_repo), "CODE_INDEXER_ARTIFACT": ARTIFACT_DIR}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "code_indexer", "mcp"],
        env=env,
        cwd=str(indexed_repo),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert "code_search" in names
            assert "index_status" in names

            st = await session.call_tool("index_status", {})
            body = _tool_text(st)
            manifest = json.loads(body)
            assert "files" in manifest
            assert len(manifest["files"]) >= 1

            sr = await session.call_tool(
                "code_search",
                {"query": "FastMCP stdio MCP server", "k": 3, "tests_only": False},
            )
            search_json = json.loads(_tool_text(sr))
            assert "documents" in search_json
            assert search_json["documents"] and len(search_json["documents"][0]) >= 1

            sym = await session.call_tool("find_symbols", {"name_substring": "Indexer", "limit": 5})
            sym_body = _tool_text(sym)
            syms = json.loads(sym_body)
            assert isinstance(syms, list)
