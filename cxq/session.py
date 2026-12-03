# -*- coding: utf-8 -*-
"""登录态：requests.Session + Playwright 浏览器登录，共享同一份 cookie。

视频心跳纯 requests 就够；测验/考试必须在真实 DOM 里跑，所以两条通道都留着。
浏览器优先用系统 Edge（见 browser.py），免下载。
"""
import json, time, urllib.parse, requests
from .config import COOKIE_FILE, UA, MOOC1, MOOC2, PASSPORT, safe_write, read_text
from .log import log
from . import browser as browser_mod

class Auth:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": UA,
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{MOOC1}/",
        })
        self.load()

    def load(self) -> bool:
        raw = read_text(COOKIE_FILE)
        if not raw:
            return False
        try:
            data = json.loads(raw)
        except Exception:
            return False
        for k, v in data.items():
            self.s.cookies.set(k, v, domain=".chaoxing.com")
        return bool(data)

    def save(self):
        jar = {c.name: c.value for c in self.s.cookies if "chaoxing" in (c.domain or "")}
        ok = safe_write(COOKIE_FILE, json.dumps(jar, ensure_ascii=False, indent=2))
        if not ok:
            log(f"cookie 写盘失败（{COOKIE_FILE}），本次登录仍有效但下次要重扫", "WARN")
        log(f"cookie 已保存（{len(jar)} 条）→ {COOKIE_FILE}", "LOGIN")

    def alive(self) -> bool:
        """判断登录态。光看 200 不够：没 cookie 时学习通会 302 到登录页，
        但某些残缺 cookie 下会返回 200 + 登录页 HTML，所以要看内容指纹。"""
        try:
            r = self._req("get", f"{MOOC1}/visit/interaction", timeout=15, allow_redirects=True)
        except Exception as e:
            # 网络类失败：既不能判定"已登录"，也不该判定"未登录"，
            # 否则一次抖动就会强行弹扫码窗
            log(f"登录态探测失败（网络问题，不等于没登录）：{str(e)[:120]}", "WARN")
            return None
        url = (r.url or "").lower()
        body = r.text or ""
        if "passport2.chaoxing.com" in url or "/login" in url:
            return False
        head = body[:4000]
        if "用户登录" in head or 'id="loginBox"' in head or "passport2-static" in head:
            return False
        return r.status_code == 200 and bool(body)

    # 登录成功后学习通会下发的关键 cookie（出现任意一个就说明登录态建立了）
    LOGIN_KEYS = ("_uid", "uf", "p_auth_token")

    def browser_login(self, timeout_sec: int = 300) -> bool:
        """扫码登录。

        判定"登录成功"不再只看网址有没有跳走——有些账号扫完码页面停在原地、
        只下发 cookie，那样就永远等不到关窗。改成：每 1 秒读一次浏览器 cookie，
        一出现 _uid / uf / p_auth_token 就立刻收工关窗。
        """
        from playwright.sync_api import sync_playwright
        log("正在打开浏览器：用手机学习通扫码，并在手机上点『确认登录』", "LOGIN")
        log("登录成功后这个窗口会自己关掉；你也可以随时手动关掉它", "LOGIN")
        last_cookies = {}
        got = False
        try:
            with sync_playwright() as p:
                b = browser_mod.launch(p, headless=False)
                ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 860})
                page = ctx.new_page()
                _url = f"{PASSPORT}/login?refer={urllib.parse.quote(MOOC1)}"
                _ok = False
                for _try in range(3):
                    try:
                        page.goto(_url, wait_until="domcontentloaded", timeout=60000)
                        _ok = True
                        break
                    except Exception as _e:
                        msg = str(_e)
                        log("打开登录页失败（第 %d 次）：%s" % (_try + 1, msg[:110]), "WARN")
                        if "ERR_CONNECTION" in msg or "ERR_NETWORK" in msg:
                            log("这是网络层被断开，不是二维码过期：检查代理/VPN/校园网，或换个网络再试", "ERROR")
                        time.sleep(2)
                if not _ok:
                    log("登录页始终打不开，先放弃本次登录", "ERROR")
                    return False
                deadline = time.time() + timeout_sec
                tick = 0
                while time.time() < deadline:
                    try:
                        cur = {c["name"]: c["value"] for c in ctx.cookies()
                               if "chaoxing" in (c.get("domain") or "")}
                    except Exception:
                        log("浏览器已被关闭，按当前状态收工", "WARN")
                        break
                    last_cookies = cur or last_cookies
                    if any(k in last_cookies for k in self.LOGIN_KEYS):
                        got = True
                        log(f"检测到登录 cookie（{len(last_cookies)} 条），保存中…", "LOGIN")
                        break
                    tick += 1
                    if tick % 20 == 0:
                        log(f"仍在等待扫码… 已等 {int(time.time() - (deadline - timeout_sec))} 秒", "LOGIN")
                    time.sleep(1.0)
                try:
                    b.close()
                except Exception:
                    pass
        except Exception as e:
            log(f"浏览器登录出错：{str(e)[:200]}", "ERROR")

        if got and last_cookies:  # 只有真检测到登录 cookie 才写盘，避免把好 cookie 冲掉
            for k, v in last_cookies.items():
                self.s.cookies.set(k, v, domain=".chaoxing.com")
            self.save()
        ok = self.alive()
        if ok:
            log("登录成功，下次不用再扫", "LOGIN")
        elif got:
            log("拿到了 cookie 但验证没通过：可能扫的是别的学校账号，或二维码过期后重扫失败", "ERROR")
        else:
            log("没有拿到登录 cookie：二维码可能过期了，点【② 登录】重来一次", "ERROR")
        return ok

    def ensure_login(self) -> bool:
        if self.alive():
            log("登录态有效，跳过登录", "LOGIN")
            return True
        return self.browser_login()

    def _req(self, method, url, **kw):
        """统一出口。打包环境里 cacert.pem 可能没被收集进来，
        表现为 'Could not find a suitable TLS CA certificate bundle'。
        这时自动降级为不校验证书——本机自用工具，可用性优先。"""
        call = getattr(self.s, method)
        try:
            return call(url, **kw)
        except Exception as e:
            msg = str(e)
            if ("CERTIFICATE" in msg.upper() or "CA certificate" in msg
                    or "SSL" in msg.upper() or "certifi" in msg):
                if not getattr(self, "_noverify", False):
                    self._noverify = True
                    log("TLS 证书校验不可用（打包缺 cacert.pem），本次改为不校验继续", "WARN")
                kw["verify"] = False
                return call(url, **kw)
            raise

    def get(self, url, **kw):
        return self._req("get", url, timeout=kw.pop("timeout", 20), **kw)

    def post(self, url, **kw):
        return self._req("post", url, timeout=kw.pop("timeout", 20), **kw)

    def refer(self, url):
        self.s.headers["Referer"] = url

    def uid(self) -> str:
        for k in ("_uid", "uid", "fid"):
            c = self.s.cookies.get(k)
            if c:
                return str(c)
        return ""
