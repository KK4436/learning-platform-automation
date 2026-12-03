# -*- coding: utf-8 -*-
"""打包环境排查用：CXQ_TRACE=1 时把关键节点写到临时目录。"""
import os, time

_FILE = os.path.join(os.environ.get("TEMP") or ".", "cxq_gui_trace.txt")

def trace(msg: str):
    if os.environ.get("CXQ_TRACE") != "1":
        return
    try:
        with open(_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass
