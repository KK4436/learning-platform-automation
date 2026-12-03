# -*- coding: utf-8 -*-
"""把题目交给"网页版 AI"回答：程序内登录一次，之后自动提问、抓答案。

适配要点（实测）：
- 豆包用的是 ProseMirror：div.ProseMirror[contenteditable="true"]，不是 textarea
- 有登录弹层时点不动，要退回 JS focus + 键盘输入
- 回复不依赖站点类名：记下发送前的正文长度，取之后新增的那一段
"""
import time
import pathlib
from .config import BASE
from .log import log

PROFILE = BASE / "brain_profile"
MARK = "###CXQ_ANSWER###"
NO_LOGIN = "###CXQ_NO_LOGIN###"
NO_INPUT = "###CXQ_NO_INPUT###"
SEND_FAIL = "###CXQ_SEND_FAIL###"

_PW = None
_CTX = None

JS_FIND_INPUT = """
() => {
  const cands = [
    '.ProseMirror[contenteditable="true"]',
    '#input-engine-container [contenteditable="true"]',
    'div[contenteditable="true"]',
    'textarea',
    '[role="textbox"]'
  ];
  for (const sel of cands) {
    for (const e of document.querySelectorAll(sel)) {
      const st = getComputedStyle(e);
      if (st.display === 'none' || st.visibility === 'hidden') continue;
      if (sel === 'textarea' || sel === '[role="textbox"]') {
        if (e.offsetWidth > 10 || e.offsetHeight > 10) return sel;
        continue;
      }
      return sel;
    }
  }
  return '';
}
"""

JS_READ_EDITOR = """
(s) => {
  const e = document.querySelector(s);
  if (!e) return '';
  return (e.value || e.innerText || e.textContent || '');
}
"""


def set_pw(pw):
    global _PW
    _PW = pw


def _ctx(pw, headless=False):
    errs = []
    for ch in ("msedge", "chrome", None):
        kw = dict(user_data_dir=str(PROFILE), headless=headless,
                  viewport={"width": 1280, "height": 880},
                  args=["--disable-blink-features=AutomationControlled",
                        "--window-position=-2400,-2400", "--window-size=1000,760"])
        if ch:
            kw["channel"] = ch
        for _try in range(2):
            try:
                ctx = pw.chromium.launch_persistent_context(**kw)
                log("已用 %s 打开大模型浏览器" % (ch or "内置"), "LOGIN")
                return ctx
            except Exception as e:
                errs.append("%s#%d: %s" % (ch, _try, str(e)[:50]))
                time.sleep(2)
    # profile 被占用（常见于你还开着豆包窗口）：复制一份接着用
    try:
        import shutil as _sh
        alt = PROFILE.with_name(PROFILE.name + "_run")
        _sh.copytree(str(PROFILE), str(alt), dirs_exist_ok=True)
        for ch in ("msedge", "chrome", None):
            kw = dict(user_data_dir=str(alt), headless=headless,
                      viewport={"width": 1280, "height": 880})
            if ch:
                kw["channel"] = ch
            try:
                ctx = pw.chromium.launch_persistent_context(**kw)
                log("原 profile 被占用，改用副本打开", "WARN")
                return ctx
            except Exception as e:
                errs.append("copy-%s: %s" % (ch, str(e)[:50]))
    except Exception as e:
        errs.append("copy: %s" % str(e)[:50])
    raise RuntimeError("浏览器起不来（关掉已经开着的豆包窗口再试）: " + " | ".join(errs[:4]))


def _get_ctx(pw, headless=False):
    global _CTX
    if _CTX is not None:
        try:
            _ = _CTX.pages
            return _CTX
        except Exception:
            _CTX = None
    _CTX = _ctx(pw, headless)
    return _CTX


def _find_input(page, timeout, note_login=True):
    waited = 0
    first = True
    while waited < timeout:
        try:
            sel = page.evaluate(JS_FIND_INPUT)
        except Exception:
            sel = ""
        if sel:
            return sel
        if first and note_login:
            log("请在弹出的窗口里登录这个 AI 网站（只需一次），登录后会自动继续", "WARN")
            first = False
        time.sleep(2)
        waited += 2
    try:
        dbg = page.evaluate("""
        () => ({
          url: location.href,
          title: document.title,
          pm: document.querySelectorAll('.ProseMirror').length,
          ce: document.querySelectorAll('[contenteditable="true"]').length,
          ta: document.querySelectorAll('textarea').length,
          bodyLen: (document.body.innerText || '').length
        })
        """)
        log("找不到输入框，页面状态：%s" % dbg, "WARN")
    except Exception as e:
        log("找不到输入框，且读不到页面状态：%s" % str(e)[:80], "WARN")
    return ""


def _send(page, sel, question):
    """往输入框里送题目。返回 True 表示确认文字进去了。

    keyboard.type 遇到换行会当成回车（等于提前发送），所以先压成一行。
    """
    question = (question or "").replace(chr(13), " ").replace(chr(10), "  ").strip()
    try:
        page.click(sel, timeout=4000)
    except Exception:
        # 登录弹层挡住时点不动，直接给焦点
        try:
            page.evaluate("(s) => { const e = document.querySelector(s); if (e) e.focus(); }", sel)
        except Exception:
            pass
    try:
        # insert_text 是一次性插入，不像 type 那样逐键输入：
        # 长文本逐键会被富文本编辑器重渲染打断，出现"只进去了半截"
        try:
            page.keyboard.insert_text(question)
        except Exception:
            page.keyboard.type(question, delay=6)
        time.sleep(0.8)
        got = page.evaluate(JS_READ_EDITOR, sel) or ""
        if len(got.strip()) < max(4, len(question) // 3):
            log("输入框只进去了 %d / %d 字，重试一次" % (len(got.strip()), len(question)), "WARN")
            try:
                page.click(sel, timeout=3000)
            except Exception:
                pass
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.keyboard.insert_text(question)
            time.sleep(0.8)
            got = page.evaluate(JS_READ_EDITOR, sel) or ""
            if len(got.strip()) < max(4, len(question) // 3):
                log("输入框仍然吃不下题目（可能没登录）", "WARN")
                return False
        page.keyboard.press("Enter")
        return True
    except Exception as e:
        log("输入失败：%s" % str(e)[:100], "WARN")
        return False


def _read_answer(page, anchor, limit=90):
    """从整页正文里取"问题之后的那一段"。

    豆包发完会跳到 /chat/<id>（整页换新），所以不能用"发送前后的长度差"。
    也不按原样匹配：气泡里空格可能被折叠，这里把空白全部压掉再找锚点。
    """
    import re as _re
    a = _re.sub(r"\s+", "", (anchor or ""))[:16]
    if not a:
        return ""
    best = ""
    stable = 0
    waited = 0
    while waited < limit:
        time.sleep(2)
        waited += 2
        try:
            body = page.evaluate("() => (document.body.innerText || '')")
        except Exception:
            body = ""
        flat = _re.sub(r"\s+", "", body)
        k = flat.rfind(a)
        if k < 0:
            stable = 0
            continue
        seg = flat[k + len(a):][:160]
        if not seg:
            stable = 0
            continue
        if seg == best:
            stable += 2
            # 至少给 20 秒让回答生成出来，否则会把"问题+工具栏"当成答案返回
            if stable >= 4 and waited >= 20:
                return seg
        else:
            stable = 0
        best = seg
    return best


def ask(question: str, url: str = "https://www.doubao.com/chat/",
        timeout: int = 180, headless: bool = False, wait_login: int = 0) -> str:
    from playwright.sync_api import sync_playwright
    text = ""
    pw = _PW
    own = False
    if pw is None:
        pw = sync_playwright().start()
        own = True
    try:
        ctx = _get_ctx(pw, headless=headless)
        # 用新开的一页：持久化 profile 会恢复上次的标签页，拿 pages[0] 可能停在别处
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            log("打开 AI 页面失败：%s" % str(e)[:80], "WARN")

        # 先等页面就绪（输入框出来），再判断登录态
        sel = _find_input(page, wait_login or min(int(timeout or 60), 60))
        if not sel:
            log("等不到输入框：可能没登录，或网站改版了", "WARN")
            return NO_INPUT
        st = _login_state(page)
        if st.get("loginBtn"):
            for _ in range(6):
                time.sleep(2)
                st = _login_state(page)
                if not st.get("loginBtn"):
                    break
        if st.get("loginBtn"):
            log("这个 AI 网站还没登录：先点【登录大模型】登录一次，再跑", "WARN")
            return NO_LOGIN
        log("页面就绪，开始提问")
        if not _send(page, sel, question):
            return SEND_FAIL
        limit = min(int(timeout or 90), 90)
        text = _read_answer(page, question, limit=limit)
    except Exception as e:
        log("网页问答出错：%s" % str(e)[:120], "WARN")
    finally:
        try:
            page.close()
        except Exception:
            pass
        if own:
            try:
                pw.stop()
            except Exception:
                pass
    return (text or "").strip()


JS_LOGIN_STATE = """
() => {
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    const st = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && st.display !== 'none' && st.visibility !== 'hidden';
  };
  let loginBtn = false;
  for (const e of document.querySelectorAll('button,a,[role=button]')) {
    if (!vis(e)) continue;
    const t = (e.innerText || '').trim();
    if (t === '登录' || t === '立即登录' || t === '登录/注册' || t === '注册') { loginBtn = true; break; }
  }
  return {loginBtn: loginBtn};
}
"""


def _login_state(page):
    try:
        return page.evaluate(JS_LOGIN_STATE) or {}
    except Exception:
        return {}


def _probe_answer(page) -> bool:
    """真问一句看有没有回答——这是唯一可信的"可用"判据。"""
    try:
        sel = page.evaluate(JS_FIND_INPUT)
    except Exception:
        sel = ""
    if not sel:
        return False
    q = "1+1=?只回答数字"
    if not _send(page, sel, q):
        return False
    seg = (_read_answer(page, q, limit=60) or "").strip()
    if not seg:
        return False
    if "登录" in seg and "扫码" in seg:
        return False
    return any(ch.isdigit() for ch in seg) or 0 < len(seg) <= 40


def ensure_login(url: str = "https://www.doubao.com/chat/", timeout: int = 600,
                 headless: bool = False) -> bool:
    """打开可见窗口让人登录。窗口一直开着，直到真的能问到答案。"""
    from playwright.sync_api import sync_playwright
    ok = False
    try:
        with sync_playwright() as pw:
            ctx = _ctx(pw, headless=headless)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pass
            time.sleep(4)
            log("窗口已打开，请在里面登录（扫码/手机号都行）。没登录我不会关窗。", "LOGIN")
            waited = 0
            last_probe = -999
            while waited < timeout:
                st = _login_state(page)
                if not st.get("loginBtn") and (waited - last_probe) >= 25:
                    last_probe = waited
                    log("看不到登录按钮了，试着问一句验证…", "LOGIN")
                    if _probe_answer(page):
                        ok = True
                        break
                time.sleep(5)
                waited += 5
                if waited % 30 == 0:
                    log("还在等你登录…（已等 %d 秒）" % waited)
            if ok:
                time.sleep(2.0)
            try:
                ctx.close()
            except Exception:
                pass
    except Exception as e:
        log("打开登录窗口失败：%s" % str(e)[:120], "WARN")
    log("登录成功，可以开始跑了" if ok else "还没确认登录，先点一次【登录大模型】再试", "LOGIN")
    return ok


def ask_pipe(question: str, cfg: dict):
    """独立子进程去问，避免和主流程的 Playwright 抢线程。
    返回：答案字符串；没登录/输入不了返回 None；没答出来返回 ""。"""
    import os
    import subprocess
    import sys
    exe = sys.executable
    args = [exe, "braincli"] if getattr(sys, "frozen", False) else [exe, "-m", "cxq", "braincli"]
    env = dict(os.environ)
    env["CXQ_BRAIN_URL"] = cfg.get("brain_url") or "https://www.doubao.com/chat/"
    timeout = int(cfg.get("brain_timeout") or 150)
    try:
        r = subprocess.run(args, input=question, capture_output=True, text=True,
                           timeout=timeout + 120, env=env, encoding="utf-8", errors="replace")
        out = (r.stdout or "") + chr(10) + (r.stderr or "")
    except Exception as e:
        log("网页问答子进程失败：%s" % str(e)[:100], "WARN")
        return ""
    if MARK in out:
        ans = out.split(MARK, 1)[1].strip()
        if ans:
            return ans
        for code, why in ((NO_LOGIN, "网页 AI 还没登录"),
                          (NO_INPUT, "找不到输入框（网页可能改版）"),
                          (SEND_FAIL, "题目没送进输入框")):
            if code in out:
                log("网页问答失败：%s" % why, "WARN")
                return None
        log("网页问答失败：模型没给回答", "WARN")
        return ""
    return None
