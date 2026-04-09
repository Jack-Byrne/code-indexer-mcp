from __future__ import annotations

import httpx

from code_indexer.config import IndexerConfig


def chat_complete(cfg: IndexerConfig, system: str, user: str) -> str:
    if not cfg.llm_api_key:
        return ""
    base = (cfg.llm_base_url or "https://api.openai.com/v1").rstrip("/")
    headers = {"Authorization": f"Bearer {cfg.llm_api_key}", "Content-Type": "application/json"}
    body = {
        "model": cfg.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
    }
    with httpx.Client(timeout=120.0) as client:
        r = client.post(f"{base}/chat/completions", headers=headers, json=body)
        r.raise_for_status()
        return str(r.json()["choices"][0]["message"]["content"])


def summarize_chunk(cfg: IndexerConfig, text_preview: str, path: str) -> dict[str, str]:
    """Return title + description + tags (best-effort)."""
    system = (
        "You are a code documentation assistant. Return compact JSON with keys: "
        "title (short), description (2-4 sentences), tags (comma-separated)."
    )
    user = f"File: {path}\n\nCode excerpt:\n{text_preview[:8000]}"
    raw = chat_complete(cfg, system, user)
    # minimal parse: if not JSON, wrap
    title, desc, tags = raw.strip()[:120], raw.strip(), ""
    try:
        import json

        obj = json.loads(raw[raw.find("{") : raw.rfind("}") + 1])
        title = str(obj.get("title", title))[:200]
        desc = str(obj.get("description", desc))[:2000]
        tags = str(obj.get("tags", ""))[:500]
    except Exception:
        pass
    return {"title": title, "description": desc, "tags": tags, "raw": raw[:4000]}
