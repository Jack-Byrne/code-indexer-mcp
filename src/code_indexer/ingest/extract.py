from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tree_sitter import Language, Node, Parser


@dataclass
class ExtractedSymbol:
    name: str
    kind: str  # function | class | module
    start_line: int
    end_line: int
    stable_key: str
    snippet: str


@dataclass
class FileExtraction:
    rel_path: str
    language: str
    file_stable_key: str
    content_sha256: str
    symbols: list[ExtractedSymbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    calls: list[tuple[str, str]] = field(default_factory=list)  # (caller_stable_key, callee_name)
    is_test_file: bool = False


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _line(node: Node) -> int:
    return node.start_point[0] + 1


def _hash_content(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _make_stable_key(rel_path: str, name: str, line: int, kind: str) -> str:
    return f"{rel_path}::{kind}::{name}@{line}"


def _detect_test_path(rel_path: str) -> bool:
    lower = rel_path.lower()
    parts = lower.replace("\\", "/").split("/")
    if any(
        p.startswith("test_") or p.endswith("_test.py") or ".test." in p or ".spec." in p
        for p in parts
    ):
        return True
    if "tests/" in lower or "/tests/" in lower or lower.startswith("tests/"):
        return True
    if "__tests__" in lower:
        return True
    return False


_parsers: dict[str, Parser] = {}
_languages: dict[str, Language] = {}


def _lang_python() -> Language:
    if "python" not in _languages:
        import tree_sitter_python as tsp

        _languages["python"] = Language(tsp.language())
    return _languages["python"]


def _lang_ts() -> Language:
    if "typescript" not in _languages:
        import tree_sitter_typescript as tst

        _languages["typescript"] = Language(tst.language_typescript())
    return _languages["typescript"]


def _lang_tsx() -> Language:
    if "tsx" not in _languages:
        import tree_sitter_typescript as tst

        _languages["tsx"] = Language(tst.language_tsx())
    return _languages["tsx"]


def _lang_js() -> Language:
    if "javascript" not in _languages:
        import tree_sitter_javascript as tsj

        _languages["javascript"] = Language(tsj.language())
    return _languages["javascript"]


def _parser_for(language: str) -> Parser | None:
    if language == "python":
        key = "python"
        lang = _lang_python()
    elif language == "typescript":
        key = "typescript"
        lang = _lang_ts()
    elif language == "tsx":
        key = "tsx"
        lang = _lang_tsx()
    elif language == "javascript":
        key = "javascript"
        lang = _lang_js()
    else:
        return None
    if key not in _parsers:
        p = Parser()
        p.language = lang
        _parsers[key] = p
    return _parsers[key]


def extract_file(repo_root: Path, path: Path, language: str, chunk_max_chars: int) -> FileExtraction:
    rel = path.relative_to(repo_root).as_posix()
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    h = _hash_content(text)
    file_sk = f"file:{rel}"
    fe = FileExtraction(
        rel_path=rel,
        language=language,
        file_stable_key=file_sk,
        content_sha256=h,
        is_test_file=_detect_test_path(rel),
    )
    parser = _parser_for(language)
    if parser is None:
        sym = ExtractedSymbol(
            name=path.name,
            kind="file_fallback",
            start_line=1,
            end_line=text.count("\n") + 1,
            stable_key=f"{rel}::file_fallback@{1}",
            snippet=text[:chunk_max_chars],
        )
        fe.symbols.append(sym)
        return fe
    tree = parser.parse(raw)
    if language == "python":
        _extract_python(tree.root_node, raw, rel, fe, chunk_max_chars)
    else:
        _extract_js_like(tree.root_node, raw, rel, language, fe, chunk_max_chars)
    return fe


def _extract_python(root: Node, source: bytes, rel: str, fe: FileExtraction, chunk_max: int) -> None:
    stack: list[tuple[str, str]] = []  # (stable_key, name)

    def visit(node: Node) -> None:
        t = node.type
        if t == "import_from_statement":
            mod = node.child_by_field_name("module_name")
            if mod:
                fe.imports.append(_text(mod, source))
        elif t == "import_statement":
            for ch in node.children:
                if ch.type == "dotted_as_names" or ch.type == "dotted_name":
                    fe.imports.append(_text(ch, source).split()[0])
        elif t in ("function_definition", "async_function_definition"):
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = _text(name_n, source)
            sl = _line(node)
            sk = _make_stable_key(rel, name, sl, "function")
            body = node.child_by_field_name("body")
            snippet = _text(node if body is None else node, source)[:chunk_max]
            fe.symbols.append(
                ExtractedSymbol(
                    name=name,
                    kind="function",
                    start_line=sl,
                    end_line=node.end_point[0] + 1,
                    stable_key=sk,
                    snippet=snippet,
                )
            )
            stack.append((sk, name))
            for ch in node.children:
                visit(ch)
            stack.pop()
        elif t == "class_definition":
            name_n = node.child_by_field_name("name")
            if not name_n:
                return
            name = _text(name_n, source)
            sl = _line(node)
            sk = _make_stable_key(rel, name, sl, "class")
            snippet = _text(node, source)[:chunk_max]
            fe.symbols.append(
                ExtractedSymbol(
                    name=name,
                    kind="class",
                    start_line=sl,
                    end_line=node.end_point[0] + 1,
                    stable_key=sk,
                    snippet=snippet,
                )
            )
            stack.append((sk, name))
            for ch in node.children:
                visit(ch)
            stack.pop()
        elif t == "call_expression" and stack:
            fn = node.child_by_field_name("function")
            callee: str | None = None
            if fn:
                if fn.type == "identifier":
                    callee = _text(fn, source)
                elif fn.type == "attribute":
                    al = fn.child_by_field_name("attribute")
                    if al:
                        callee = _text(al, source)
            if callee:
                fe.calls.append((stack[-1][0], callee))
            for ch in node.children:
                visit(ch)
        else:
            for ch in node.children:
                visit(ch)

    visit(root)
    if not fe.symbols:
        sym = ExtractedSymbol(
            name=Path(rel).name,
            kind="module",
            start_line=1,
            end_line=source.count(b"\n") + 1,
            stable_key=_make_stable_key(rel, Path(rel).stem, 1, "module"),
            snippet=source.decode("utf-8", errors="replace")[:chunk_max],
        )
        fe.symbols.append(sym)


def _extract_js_like(root: Node, source: bytes, rel: str, language: str, fe: FileExtraction, chunk_max: int) -> None:
    stack: list[tuple[str, str]] = []

    def callee_from_fn_node(fn: Node | None) -> str | None:
        if fn is None:
            return None
        if fn.type == "identifier":
            return _text(fn, source)
        if fn.type == "member_expression":
            prop = fn.child_by_field_name("property")
            if prop:
                return _text(prop, source)
        return None

    def visit(node: Node) -> None:
        t = node.type
        if t == "import_statement" or t == "import_declaration":
            fe.imports.append(_text(node, source)[:200])
        elif t == "function_declaration" or t == "function":
            name_n = node.child_by_field_name("name")
            if name_n:
                name = _text(name_n, source)
            elif node.children:
                ident = next((c for c in node.children if c.type == "identifier"), None)
                name = _text(ident, source) if ident else "anonymous"
            else:
                name = "anonymous"
            sl = _line(node)
            kind = "function"
            sk = _make_stable_key(rel, name, sl, kind)
            fe.symbols.append(
                ExtractedSymbol(
                    name=name,
                    kind=kind,
                    start_line=sl,
                    end_line=node.end_point[0] + 1,
                    stable_key=sk,
                    snippet=_text(node, source)[:chunk_max],
                )
            )
            stack.append((sk, name))
            for ch in node.children:
                visit(ch)
            stack.pop()
        elif t == "method_definition":
            name_n = node.child_by_field_name("name")
            name = _text(name_n, source) if name_n else "method"
            sl = _line(node)
            sk = _make_stable_key(rel, name, sl, "method")
            fe.symbols.append(
                ExtractedSymbol(
                    name=name,
                    kind="function",
                    start_line=sl,
                    end_line=node.end_point[0] + 1,
                    stable_key=sk,
                    snippet=_text(node, source)[:chunk_max],
                )
            )
            stack.append((sk, name))
            for ch in node.children:
                visit(ch)
            stack.pop()
        elif t == "class_declaration":
            name_n = node.child_by_field_name("name")
            name = _text(name_n, source) if name_n else "anonymous_class"
            sl = _line(node)
            sk = _make_stable_key(rel, name, sl, "class")
            fe.symbols.append(
                ExtractedSymbol(
                    name=name,
                    kind="class",
                    start_line=sl,
                    end_line=node.end_point[0] + 1,
                    stable_key=sk,
                    snippet=_text(node, source)[:chunk_max],
                )
            )
            stack.append((sk, name))
            for ch in node.children:
                visit(ch)
            stack.pop()
        elif t == "lexical_declaration" or t == "variable_declaration":
            for ch in node.children:
                if ch.type == "variable_declarator":
                    name_n = ch.child_by_field_name("name")
                    val = ch.child_by_field_name("value")
                    if val and val.type in ("arrow_function", "function_expression"):
                        name = _text(name_n, source) if name_n else "const_fn"
                        sl = _line(ch)
                        sk = _make_stable_key(rel, name, sl, "function")
                        fe.symbols.append(
                            ExtractedSymbol(
                                name=name,
                                kind="function",
                                start_line=sl,
                                end_line=val.end_point[0] + 1,
                                stable_key=sk,
                                snippet=_text(val, source)[:chunk_max],
                            )
                        )
            for ch in node.children:
                visit(ch)
        elif t == "call_expression" and stack:
            fn = node.child_by_field_name("function")
            callee = callee_from_fn_node(fn)
            if callee:
                fe.calls.append((stack[-1][0], callee))
            for ch in node.children:
                visit(ch)
        else:
            for ch in node.children:
                visit(ch)

    visit(root)
    if not fe.symbols:
        sym = ExtractedSymbol(
            name=Path(rel).name,
            kind="module",
            start_line=1,
            end_line=source.count(b"\n") + 1,
            stable_key=_make_stable_key(rel, Path(rel).stem, 1, "module"),
            snippet=source.decode("utf-8", errors="replace")[:chunk_max],
        )
        fe.symbols.append(sym)
