# -*- coding: utf-8 -*-
"""本地题库：做过的题记下来，下次同题直接用，不花时间也不花钱。

key = 题干 + 选项文本 的 md5；value = 选项值列表（如 ["A"] / ["true"]）。
第一次跑某门课会慢（要问大模型），第二次开始是瞬答。
"""
import hashlib
import json
from .config import BASE, safe_write, read_text
from .log import log

FILE = BASE / "qbank.json"
_cache = None


def _load() -> dict:
    global _cache
    if _cache is None:
        raw = read_text(FILE)
        try:
            _cache = json.loads(raw) if raw else {}
        except Exception:
            _cache = {}
    return _cache


def key_of(q: dict) -> str:
    parts = [q.get("stem") or ""]
    for o in q.get("opts") or []:
        parts.append(o.get("text") or "")
    return hashlib.md5("|".join(parts).encode("utf-8")).hexdigest()


def get(q: dict):
    bank = _load()
    hit = bank.get(key_of(q))
    return hit if isinstance(hit, list) and hit else None


def put(q: dict, vals):
    if not vals:
        return
    bank = _load()
    bank[key_of(q)] = list(vals)
    if safe_write(FILE, json.dumps(bank, ensure_ascii=False, indent=1)):
        log("答案已存入本地题库（下次同题直接命中）")


def size() -> int:
    return len(_load())
