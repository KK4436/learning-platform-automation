# -*- coding: utf-8 -*-
"""浏览器启动器：优先借用系统自带的 Edge / Chrome，最后才退回 Playwright 内置 chromium。

为什么这么排：小白机器上 100% 装了 Edge，而 `playwright install chromium` 要下载
一百多兆、还常被墙/被 360 拦。用 channel="msedge" 直接驱动系统 Edge，
零下载、零配置，装完 pip 包就能用。
"""
from .log import log

CHANNELS = ("msedge", "chrome")

def launch(pw, headless=False, extra_args=None):
    args = list(extra_args or [])
    errs = []
    for ch in CHANNELS:
        try:
            b = pw.chromium.launch(headless=headless, channel=ch, args=args)
            log(f"浏览器：系统 {ch}（v{b.version}）")
            return b
        except Exception as e:
            errs.append(f"{ch}: {str(e).splitlines()[0][:90]}")
    try:
        b = pw.chromium.launch(headless=headless, args=args)
        log(f"浏览器：Playwright 内置 chromium（v{b.version}）")
        return b
    except Exception as e:
        errs.append(f"chromium: {str(e).splitlines()[0][:90]}")
    raise RuntimeError("没有可用浏览器：" + " | ".join(errs))

def check() -> dict:
    """环境自检：返回 {ok, browser, detail}，不抛异常。"""
    from playwright.sync_api import sync_playwright
    res = {"ok": False, "browser": "", "detail": ""}
    try:
        with sync_playwright() as p:
            b = launch(p, headless=True)
            res.update(ok=True, browser=b.version, detail="可以启动")
            b.close()
    except Exception as e:
        res["detail"] = str(e)[:300]
    return res
