"""共享的活动短语匹配；保留短语，不用单个噪声词切换工作区。"""
from __future__ import annotations
import re
import unicodedata


def normalize_query(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _phrase(text: str) -> str:
    return re.sub(r"[\s_\-‐‑‒–—]+", " ", normalize_query(text).casefold()).strip()


def event_aliases(event: dict) -> list[str]:
    aliases = [event.get("name", ""), event.get("short", ""), event.get("city", "")]
    aliases += list(event.get("keywords") or []) + list(event.get("keywords_cn") or []) + list(event.get("aliases") or [])
    # 活动代码的年份不是简称的一部分；规则适用于整个活动目录。
    aliases.append(re.sub(r"(?:19|20)\d{2}$", "", event.get("short", "")))
    return list(dict.fromkeys(_phrase(a) for a in aliases if a and len(_phrase(a)) >= 3))


def matches_alias(text: str, alias: str) -> bool:
    value, needle = _phrase(text), _phrase(alias)
    # 只允许短语内空格/连字符/连写等价；英文单词前后仍需边界。
    pieces = [re.escape(p) for p in needle.split()]
    pattern = r"(?<![a-z0-9])" + r"\s*".join(pieces) + r"(?![a-z0-9])"
    return bool(needle and re.search(pattern, value))


def match_event(text: str, events: list[dict]) -> dict | None:
    matches = [(len(alias.replace(" ", "")), event) for event in events for alias in event_aliases(event) if matches_alias(text, alias)]
    return max(matches, key=lambda x: x[0])[1] if matches else None


def canonical_event_query(text: str, events: list[dict]) -> str:
    """仅对整条输入是活动别名的短查询使用目录中的标准短语。"""
    query = normalize_query(text)
    event = match_event(query, events)
    if event and any(_phrase(query).replace(" ", "") == a.replace(" ", "") for a in event_aliases(event)):
        phrases = event.get("keywords") or [event.get("name", query)]
        return normalize_query(re.sub(r"\b(?:19|20)\d{2}\b", "", phrases[0]))
    return query
