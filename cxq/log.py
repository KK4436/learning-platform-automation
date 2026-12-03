# -*- coding: utf-8 -*-
"""双写日志：控制台 + %APPDATA%/run.log。

注意：这里**故意不改 stdout 的编码**。中文 Windows 控制台是 cp936(GBK)，
一旦强行 reconfigure 成 utf-8，所有中文都会变成乱码。只把错误策略设成
replace，保证任何字符都不会让程序崩在打印上。
"""
import sys, time, threading
from .config import LOG_FILE

_lock = threading.Lock()

def _soften():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except Exception:
            pass

_soften()

def log(msg: str, tag: str = "INFO"):
    line = f"[{time.strftime('%H:%M:%S')}] [{tag}] {msg}"
    with _lock:
        try:
            print(line, flush=True)
        except Exception:
            try:
                sys.stdout.write(line.encode("ascii", "replace").decode("ascii") + "\n")
            except Exception:
                pass
        try:
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {msg}\n")
        except Exception:
            pass
