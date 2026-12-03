# -*- coding: utf-8 -*-
"""命令行入口：login / selftest / probe / run / gui / guitest。

所有可能卡住的动作（起浏览器、连网）都套了超时：
宁可降级成"只能刷视频"，也不能让界面永远转圈。
"""
import sys, argparse, json, platform, threading, shutil
from .config import VERSION, UA, load_cfg, BASE
from .log import log
from .session import Auth
from . import tree as tree_mod
from . import runner as runner_mod
from . import browser as browser_mod


def _run_with_timeout(fn, timeout, default=None):
    """在线程里跑 fn，超时返回 default。装结果/异常的盒子避免竞态放大。"""
    box = {"done": False, "value": default, "err": None}

    def _wrap():
        try:
            box["value"] = fn()
        except BaseException as e:
            box["err"] = e
        finally:
            box["done"] = True

    t = threading.Thread(target=_wrap, daemon=True)
    t.start()
    t.join(timeout)
    return box["done"], box["value"], box["err"]


def cmd_login(args):
    a = Auth(load_cfg())
    done, _, err = _run_with_timeout(a.ensure_login, 360)
    if not done:
        log("登录超时（6 分钟没完成），重来一次", "ERROR")
        return 4
    return 0 if not err else 5


def cmd_selftest(args):
    print("=" * 52)
    print(f"  学习通助手 v{VERSION} 环境自检")
    print("=" * 52)
    ok_all = True

    print(f"  [1] Python  {platform.python_version()}  ({platform.architecture()[0]})  \u221a")

    for mod, name in (("requests", "requests"), ("tkinter", "tkinter 图形界面")):
        try:
            __import__(mod)
            print(f"  [2] 依赖    {name}  \u221a")
        except Exception as e:
            ok_all = False
            print(f"  [2] 依赖    {name}  \u00d7  ({e})")

    try:
        import playwright  # noqa
        print("  [3] 依赖    playwright  \u221a")
    except Exception as e:
        ok_all = False
        print(f"  [3] 依赖    playwright  \u00d7  ({e})")

    print("  [4] 浏览器  正在测试（最多等 30 秒）…", flush=True)
    done, br, err = _run_with_timeout(browser_mod.check, 30, default={"ok": False, "browser": "", "detail": "超时"})
    if err is not None:
        ok_all = False
        print(f"  [4] 浏览器  \u00d7  {str(err)[:200]}")
    elif br and br.get("ok"):
        print(f"  [4] 浏览器  可启动（v{br['browser']}）  \u221a")
    else:
        ok_all = False
        print(f"  [4] 浏览器  \u00d7  {(br or {}).get('detail', '未知原因')}")
        print("      提示：多半是 TEMP 目录不可写，或 Edge 需要更新。")

    a = Auth(load_cfg())
    if a.alive():
        print("  [5] 登录态  已登录  \u221a")
    else:
        print("  [5] 登录态  未登录（正常，去点\u300c\u2461 登录\u300d）  -")

    print(f"  [6] 数据目录 {BASE}")
    try:
        from .config import TEMP_DIR
        print(f"  [7] 临时目录 {TEMP_DIR}")
    except Exception:
        pass
    print("=" * 52)
    print("  结论：" + ("环境 OK，可以开始用" if ok_all else "有项目没通过，按上面的 \u00d7 处理"))
    print("=" * 52)
    return 0 if ok_all else 1


def cmd_probe(args):
    a = Auth(load_cfg())
    _st = a.alive()
    if _st is None:
        log("网络探测失败（不是没登录），先继续试", "WARN")
    elif not _st:
        log("程序还没有有效登录态（你自己浏览器能打开课，不代表程序也有 cookie）", "ERROR")
        log("→ 请先点【② 登录（扫码）】，用手机学习通扫码并在手机上点确认登录", "ERROR")
        log("→ 扫码成功后，弹出的浏览器窗口会自己关掉，然后再点【③ 体检】", "ERROR")
        return 2
    info = runner_mod.parse_course_url(args.url)
    if not info["courseid"]:
        log("URL 里找不到 courseid，请从课程页地址栏复制完整链接", "ERROR")
        return 2
    c = tree_mod.Course(a, info["courseid"], info["clazzid"], info["cpi"], info["enc"])
    c.fetch_title()
    chs = c.fetch_tree()
    if not chs:
        err = getattr(c, "last_error", "")
        if err == "login":
            log("→ 处理方法：点【② 登录（扫码）】，扫码后在手机上点确认", "ERROR")
        return 3

    tot = sum(ch.get("total", len(ch.get("points") or [])) for ch in chs)
    todo = sum(ch.get("todo", 0) for ch in chs)
    print()
    print(f"课程：{c.title or '(目录页没写课程名)'}")
    print(f"共 {len(chs)} 节 / {tot} 个任务点 / 待完成 {todo} 个")
    print("-" * 54)
    for ch in chs:
        n = ch.get("total", len(ch.get("points") or []))
        t = ch.get("todo", "")
        pts = ch.get("points") or []
        kinds = ",".join(sorted({p["type"] for p in pts})) if pts else ""
        flag = "" if (t in ("", 0)) else f"  待完成 {t}"
        print(f"  {ch['name'][:34]:<36} 任务点 {n}{flag}  {kinds}")
    print("-" * 54)
    print("确认没问题就点【④ 开始跑】")
    return 0


def cmd_run(args):
    cfg = load_cfg()
    try:
        from .config import setup_tls
        setup_tls()
    except Exception:
        pass
    a = Auth(cfg)
    st = a.alive()
    if st is None:
        log("网络探测失败（不是没登录）：先按已登录继续，出错再说", "WARN")
    elif not st:
        done, _, _ = _run_with_timeout(a.ensure_login, 360)
        if not done:
            log("登录超时", "ERROR")
            return 4
        if a.alive() is not True:
            log("登录没有成功", "ERROR")
            return 2

    info = runner_mod.parse_course_url(args.url)
    if not info["courseid"] or not info["clazzid"]:
        log("URL 里找不到 courseid/clazzid，请从课程主页地址栏复制完整链接", "ERROR")
        return 2
    c = tree_mod.Course(a, info["courseid"], info["clazzid"], info["cpi"], info["enc"])
    c.fetch_title(); c.fetch_tree()
    if not c.chapters:
        err = getattr(c, "last_error", "")
        if err == "login":
            log("→ 处理方法：点【② 登录（扫码）】，用手机学习通扫码并在手机上点确认", "ERROR")
            log("→ 扫码后等弹出的浏览器窗口自己关掉，再点【③ 体检】", "ERROR")
        elif err == "verify":
            log("→ 处理方法：停 10 分钟再试，别连续点", "ERROR")
        else:
            log("→ 处理方法：回课程页重新复制一次完整网址（enc 有时效），或点【② 登录】重登", "ERROR")
        return 3

    browser, pw = None, None
    if not args.no_browser:
        # 注意：Playwright 的同步 API 是"线程绑定"的——在 A 线程 start() 出来的对象
        # 拿到 B 线程用会直接抛 TargetClosedError。所以这里必须在当前线程里一口气建完，
        # 不能再套 _run_with_timeout（那个会丢到子线程里跑）。
        from playwright.sync_api import sync_playwright
        log("启动浏览器…")
        try:
            pw = sync_playwright().start()
            try:
                from . import webbrain as _wb
                _wb.set_pw(pw)
            except Exception:
                pass
            log("  · playwright 已启动")
            b = browser_mod.launch(pw, headless=cfg["headless"], extra_args=["--mute-audio"])
            log("  · 创建浏览器上下文…")
            ctx = b.new_context(user_agent=UA, viewport={"width": 1366, "height": 860},
                                  device_scale_factor=3)
            jar = [{"name": ck.name, "value": ck.value, "domain": ".chaoxing.com",
                    "path": ck.path or "/"} for ck in a.s.cookies]
            log(f"  · 注入 cookie（{len(jar)} 条）…")
            try:
                ctx.add_cookies(jar)
            except Exception as e:
                log(f"注入 cookie 警告：{str(e)[:120]}", "WARN")
            log("  · 打开新页面…")
            pg = ctx.new_page()
            log("  · 页面已就绪")
            browser = (ctx, pg)
        except Exception as e:
            log(f"浏览器起不来：{str(e)[:200]}", "ERROR")
            log("降级为纯请求模式（本节拿不到视频只能跳过）", "WARN")
            try:
                if pw:
                    pw.stop()
            except Exception:
                pass
            pw, browser = None, None

    start_index = int(getattr(args, "start", 0) or cfg.get("start_index") or 0)
    if start_index:
        if start_index >= len(c.chapters):
            log("起始节 %d 超过总节数 %d，按最后一节处理" % (start_index + 1, len(c.chapters)), "WARN")
            start_index = max(0, len(c.chapters) - 1)
        log("从第 %d 节开始（前面 %d 节跳过检查）" % (start_index + 1, start_index), "RUN")
    cfg["start_index"] = start_index
    r = runner_mod.Runner(a, c, cfg)
    try:
        if browser and int(cfg.get("parallel", 1)) > 1:
            res = r.run_parallel(browser[0], only=args.only)
        else:
            res = r.run(browser, only=args.only, skip_quiz=args.video_only,
                        start_index=start_index)
    except Exception as _e:
        import traceback as _tb
        log("跑课过程中出错：", "ERROR")
        for line in _tb.format_exc().splitlines()[-14:]:
            log("  " + line, "ERROR")
        return 6
    finally:
        if browser:
            try:
                browser[0].browser.close()
            except Exception:
                pass
        if pw:
            try:
                pw.stop()
            except Exception:
                pass
    log("收工：未成功 %d 项" % len(res["left"]))
    return 0


def cmd_brainlogin(args):
    from . import webbrain
    cfg = load_cfg()
    if getattr(args, 'fresh', False):
        from . import webbrain as _wb
        shutil.rmtree(_wb.PROFILE, ignore_errors=True)
        log('已清空旧的大模型登录态', 'LOGIN')
    _u = cfg.get('brain_url') or 'https://www.doubao.com/chat/'
    log('大模型网址：%s' % _u, 'LOGIN')
    if 'deepseek' in _u or 'bing.com' in _u or 'microsoft.com' in _u:
        log('提示：这个站在国内常常连不上，建议用 https://www.doubao.com/chat/', 'WARN')
    ok = webbrain.ensure_login(url=_u, timeout=600, headless=False)
    return 0 if ok else 1

def cmd_braincli(args):
    '''子进程入口：从 stdin 读题目，用大模型网页答，答案包在 MARK 后面输出。'''
    import os
    import sys
    from . import webbrain
    q = sys.stdin.read()
    url = os.environ.get('CXQ_BRAIN_URL') or 'https://www.doubao.com/chat/'
    ans = webbrain.ask(q, url=url, timeout=120, headless=False, wait_login=45)
    if ans in (webbrain.NO_LOGIN, webbrain.NO_INPUT, webbrain.SEND_FAIL):
        print(ans)          # 把具体原因原样交给父进程
        ans = ''
    print(webbrain.MARK)
    print(ans or '')
    return 0

def cmd_courses(args):
    """列出账号下所有课程，方便选课。"""
    from .courses import list_courses
    a = Auth(load_cfg())
    if a.alive() is False:
        log("还没登录：先点【② 登录（扫码）】", "ERROR")
        return 2
    cs = list_courses(a)
    if not cs:
        log("没读到课程列表（可能登录过期，重新扫码试试）", "WARN")
        return 1
    for i, c in enumerate(cs, 1):
        print("%2d) %s   courseid=%s clazzid=%s" % (i, c["name"], c["courseid"], c["clazzid"]))
    return 0

def cmd_setkey(args):
    """写入 AI 接口密钥（OpenAI 兼容）。用法：setkey <KEY> [BASE] [MODEL]"""
    import json as _json
    from .config import BASE as _BASE, load_cfg, safe_write
    a = list(getattr(args, "rest", None) or [])
    if not a:
        cfg = load_cfg()
        print("当前接口：%s" % (cfg.get("llm_base") or ""))
        print("当前模型：%s" % (cfg.get("llm_model") or ""))
        k = (cfg.get("llm_key") or "")
        print("当前密钥：%s" % (("已设置(" + k[:4] + "…" + str(len(k)) + "位)") if k else "未设置"))
        return 0
    cfg = load_cfg()
    _k = a[0].strip()
    if "." not in _k or len(_k) < 40:
        print("注意：这个密钥只有 %d 位、%s点号。" % (len(_k), "没有" if "." not in _k else "有"))
        print("智谱完整密钥形如 一串.一串（约 50 位），页面上 f217..Fg1S 是打码的，"
              "要点复制按钮整串拷")
    cfg["llm_key"] = _k
    if len(a) > 1:
        cfg["llm_base"] = a[1].strip()
    if len(a) > 2:
        cfg["llm_model"] = a[2].strip()
    cfg["brain"] = "api"
    p = _BASE / "config.json"
    safe_write(p, _json.dumps(cfg, ensure_ascii=False, indent=2))
    print("已保存：base=%s model=%s key=%s…" % (cfg["llm_base"], cfg["llm_model"], cfg["llm_key"][:4]))
    return 0


def cmd_askapi(args):
    """测一下接口通不通：askapi 1+1等于几"""
    from .config import load_cfg
    from .quiz import llm_batch_api
    q = " ".join(getattr(args, "rest", None) or []) or "1+1等于几"
    fake = [{"typetxt": "问答", "stem": q, "opts": [{"v": "A", "text": "1"}, {"v": "B", "text": "2"}]}]
    got = llm_batch_api([(1, fake[0])], load_cfg())
    print("接口返回：", got)
    return 0 if got else 1

def cmd_ocrtest(args):
    import pathlib as _p
    from . import ocr
    img = _p.Path('_ocrtest.png')
    try:
        from PIL import Image, ImageDraw, ImageFont
        f = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 34)
        im = Image.new('RGB', (900, 90), 'white')
        ImageDraw.Draw(im).text((10, 20), '测试文字：中华人民共和国的首都是北京', fill='black', font=f)
        im.save(img)
        print('测试图:', img.resolve())
    except Exception as e:
        print('生成测试图失败:', e)
    print('OCR 临时目录:', ocr._ascii_tmpdir())
    print('PS 脚本:', ocr.PS, '存在:', ocr.PS.exists())
    t = ocr.ocr_image(str(img.resolve()))
    print('OCR 长度:', len(t))
    print('OCR 文本:', t[:120])
    return 0 if t else 1


def cmd_guitest(args):
    import tkinter as tk
    print("tkinter TkVersion:", tk.TkVersion)
    root = tk.Tk()
    root.withdraw()
    root.update_idletasks()
    root.destroy()
    print("GUI_SELFTEST_OK")
    return 0


def cmd_gui(args):
    from .gui import run_gui
    run_gui()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="cxq", description="ChaoxingCourseBot v%s" % VERSION)
    p.add_argument("-v", "--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("login", help="登录并保存 cookie").set_defaults(fn=cmd_login)
    sub.add_parser("selftest", help="环境自检").set_defaults(fn=cmd_selftest)
    sub.add_parser("gui", help="图形界面").set_defaults(fn=cmd_gui)
    sub.add_parser("guitest", help="图形自检").set_defaults(fn=cmd_guitest)
    b = sub.add_parser("brainlogin", help="登录大模型网页")
    b.add_argument("--fresh", action="store_true", help="先清空旧登录态")
    b.set_defaults(fn=cmd_brainlogin)
    sub.add_parser("braincli", help="(内部) 单题问答子进程").set_defaults(fn=cmd_braincli)
    sub.add_parser("ocrtest", help="系统 OCR 自检").set_defaults(fn=cmd_ocrtest)
    sub.add_parser("courses", help="列出账号下的课程").set_defaults(fn=cmd_courses)
    k = sub.add_parser("setkey", help="设置 AI 接口密钥")
    k.add_argument("rest", nargs="*")
    k.set_defaults(fn=cmd_setkey)
    q = sub.add_parser("askapi", help="测接口通不通")
    q.add_argument("rest", nargs="*")
    q.set_defaults(fn=cmd_askapi)
    s = sub.add_parser("probe", help="体检：列出章节与任务点"); s.add_argument("url"); s.set_defaults(fn=cmd_probe)
    s = sub.add_parser("run", help="开跑整门课")
    s.add_argument("url")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--video-only", action="store_true")
    s.add_argument("--only", default="")
    s.add_argument("--start", type=int, default=0, help="从第几节开始（0 表示从头）")
    s.set_defaults(fn=cmd_run)
    args = p.parse_args(argv)
    if not getattr(args, "fn", None):
        p.print_help(); return 1
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
