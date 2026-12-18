"""User-editable terminology & chat slang glossary for natural AI and neural translation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Sequence

from app.config import APP_DIR

DEFAULT_GLOSSARY_PATH = Path(__file__).resolve().parent / "data" / "default_glossary.json"
USER_GLOSSARY_PATH = APP_DIR / "glossary.json"


def _load_default_entries() -> list[tuple[str, str]]:
    try:
        raw = json.loads(DEFAULT_GLOSSARY_PATH.read_text(encoding="utf-8"))
        out: list[tuple[str, str]] = []
        for item in raw:
            src = str(item.get("source", "")).strip()
            tgt = str(item.get("target", "")).strip()
            if src and tgt:
                out.append((src, tgt))
        return out
    except Exception:
        return []


def load_glossary(path: Path = USER_GLOSSARY_PATH) -> list[tuple[str, str]]:
    """Load glossary entries from user file (bootstrapping from defaults on first run)."""
    if not path.exists():
        entries = _load_default_entries()
        save_glossary(entries, path)
        return entries
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        out: list[tuple[str, str]] = []
        for item in raw:
            if isinstance(item, dict):
                src = str(item.get("source", "")).strip()
                tgt = str(item.get("target", "")).strip()
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                src = str(item[0]).strip()
                tgt = str(item[1]).strip()
            else:
                continue
            if src and tgt:
                out.append((src, tgt))
        return out
    except Exception:
        return _load_default_entries()


def save_glossary(
    entries: Sequence[tuple[str, str]], path: Path = USER_GLOSSARY_PATH
) -> None:
    payload = [{"source": s.strip(), "target": t.strip()} for s, t in entries if s.strip() and t.strip()]
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def reset_glossary(path: Path = USER_GLOSSARY_PATH) -> list[tuple[str, str]]:
    entries = _load_default_entries()
    save_glossary(entries, path)
    return entries


def entries_to_text(entries: Sequence[tuple[str, str]]) -> str:
    return "\n".join(f"{src} = {tgt}" for src, tgt in entries if src.strip() and tgt.strip())


def parse_glossary_text(text: str) -> list[tuple[str, str]]:
    """Parse user-friendly lines like 'source = target' or 'source -> target'."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        sep_match = re.search(r"\s*(?:=|→|->)\s*", line)
        if not sep_match:
            continue
        src = line[: sep_match.start()].strip()
        tgt = line[sep_match.end() :].strip()
        key = src.lower()
        if src and tgt and key not in seen:
            seen.add(key)
            out.append((src, tgt))
    return out


def glossary_fingerprint(entries: Sequence[tuple[str, str]]) -> str:
    if not entries:
        return "empty"
    raw = "\n".join(f"{s}={t}" for s, t in entries).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:10]


def relevant_glossary_for_text(
    text: str, entries: Sequence[tuple[str, str]], max_items: int = 16
) -> list[tuple[str, str]]:
    """Return glossary terms that appear in `text` (case-insensitive), longest match first."""
    if not text or not entries:
        return []
    lower_text = text.lower()
    matched = [
        (src, tgt)
        for src, tgt in sorted(entries, key=lambda pair: len(pair[0]), reverse=True)
        if src.lower() in lower_text
    ]
    return matched[:max_items]


def format_glossary_for_ai(text: str, entries: Sequence[tuple[str, str]]) -> str:
    """Format only relevant glossary entries concisely for an LLM translation prompt."""
    matched = relevant_glossary_for_text(text, entries)
    if not matched:
        return ""
    lines = [f"- {src} => {tgt}" for src, tgt in matched]
    return "Preferred terminology / glossary (use naturally in grammar):\n" + "\n".join(lines)


def apply_glossary_shield(
    text: str, entries: Sequence[tuple[str, str]], target_lang: str
) -> tuple[str, list[tuple[str, str]]]:
    """Shield matched glossary terms before calling free neural MT so they aren't mangled.

    For Latin/ASCII proper nouns or short terms (e.g. 'Antigravity', 'acc bug', 'slot'),
    replaces source terms with neutral tokens `[[G0]]` and returns restoration pairs.
    For target-Vietnamese phrases when translating to Vietnamese, shields them identically
    so MT keeps the natural Vietnamese phrase intact instead of re-translating literally!
    """
    matched = relevant_glossary_for_text(text, entries, max_items=12)
    if not matched:
        return text, []

    shielded = text
    restores: list[tuple[str, str]] = []
    target_base = target_lang.split("-")[0].lower()

    for idx, (src, tgt) in enumerate(matched):
        # Only shield non-ASCII Vietnamese target phrases when target is actually Vietnamese
        has_vi_diacritics = bool(
            re.search(r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]", tgt)
        )
        if has_vi_diacritics and target_base != "vi":
            continue

        token = f"SNAPGLOSS{idx}X"
        # Use word boundaries only when source is pure ASCII alphanumeric
        if re.fullmatch(r"[A-Za-z0-9_ ]+", src):
            pattern = re.compile(r"\b" + re.escape(src) + r"\b", re.IGNORECASE)
        else:
            pattern = re.compile(re.escape(src), re.IGNORECASE)

        if pattern.search(shielded):
            shielded = pattern.sub(f" {token} ", shielded)
            restores.append((token, tgt))

    shielded = re.sub(r"\s{2,}", " ", shielded).strip()
    return shielded, restores


def restore_glossary_shield(text: str, restores: Sequence[tuple[str, str]]) -> str:
    if not restores or not text:
        return text
    out = text
    for token, tgt in restores:
        out = re.sub(re.escape(token), tgt, out, flags=re.IGNORECASE)
    # Tidy spacing around punctuation
    out = re.sub(r"\s+([,.!?;:])", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out
