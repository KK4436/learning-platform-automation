# -*- coding: utf-8 -*-
"""调度核心：判断已完成 → 补未完成 → 一节完自动下一节。"""
import json, time, urllib.parse
from .config import STATE_FILE, MOOC1, load_cfg, safe_write, read_text
from .log import log
from . import tree as tree_mod
from . import video as video_mod
from . import quiz as quiz_mod

def parse_course_url(url: str) -> dict:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    g = lambda *ks: next((q[k][0] for k in ks if q.get(k)), "")
    return {"courseid": g("courseid", "courseId"),
            "clazzid": g("clazzid", "clazzId", "classId"),
            "cpi": g("cpi", "cpiId"), "enc": g("enc")}

def load_state() -> dict:
    raw = read_text(STATE_FILE)
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return {}

def save_state(st: dict):
    """断点续跑的进度。写不进去只警告，绝不中断流程。"""
    if not safe_write(STATE_FILE, json.dumps(st, ensure_ascii=False, indent=2)):
        log(f"进度文件写不进去（{STATE_FILE}），本次进度不会保留", "WARN")

class Runner:
    def __init__(self, auth, course, cfg=None):
        self.a = auth
        self.c = course
        self.cfg = cfg or load_cfg()
        self.st = load_state()
        self.skey = f"{course.courseid}:{course.clazzid}"
        self.done = self.st.setdefault(self.skey, {"chapters": {}, "failed": {}})

    def done_already(self, chname, p) -> bool:
        return bool(self.done["chapters"].get(chname, {}).get(p["name"] or p.get("objectid", ""), False))

    def mark(self, chname, p, ok=True, reason=""):
        key = p["name"] or p.get("objectid", "")
        self.done["chapters"].setdefault(chname, {})[key] = ok
        if not ok:
            self.done["failed"][key] = reason
        save_state(self.st)

    def run(self, browser=None, only=None, skip_quiz=False, start_index=0):
        c = self.c
        if not c.chapters:
            c.fetch_title(); c.fetch_tree()
        page = browser[1] if browser else None
        total = sum(len(ch.get("points") or []) for ch in c.chapters) or \
            sum(ch.get("total", 0) for ch in c.chapters)
        log(f"课程《{c.title}》 {len(c.chapters)} 章 / {total} 个任务点", "RUN")
        order = {"video": 0, "work": 1, "exam": 2, "read": 3, "discuss": 4, "other": 5}

        for _ci, ch in enumerate(c.chapters):
            if _ci < int(start_index or 0):
                continue
            chname = ch["name"] or ch["chapterId"]
            # 目录页已经打勾的小节，直接跳过：不请求 cards，也不再看视频
            if ch.get("all_done") and not ch.get("points"):
                log(f"  ✓ 已完成（目录页打勾），跳过：{chname}")
                continue
            pts_raw = ch.get("points") or []
            if ch.get("type") == "section" and not pts_raw:
                log(f"  · 取任务点：{chname}")
                marg = c.fetch_cards(ch["chapterId"])
                pts_raw = c.points_from_cards(marg, ch["chapterId"])
                if not pts_raw:
                    sec = c.fetch_section(ch["chapterId"])
                    pts_raw = c.points_from_section(sec)
                for p in pts_raw:
                    p["chapterId"] = ch["chapterId"]
                    # 视频和测验必须用不同名字，否则完成标记会互相覆盖
                    if p.get("type") == "work":
                        p["name"] = chname + "〔测验〕"
                    elif not p.get("name") or p["name"] == "视频":
                        p["name"] = chname
                ch["points"] = pts_raw
                if not pts_raw:
                    log("    本节没有视频/测验任务点（阅读、讨论或已下线），跳过", "WARN")
                    self.mark(chname, {"name": chname, "objectid": ""}, True)
                    continue
            pts = sorted(pts_raw, key=lambda p: order.get(p["type"], 9))
            log(f"—— {chname}（{len(pts)} 点）")
            for p in pts:
                if only and only not in (p["name"] or ""):
                    continue
                if self.done_already(chname, p):
                    log(f"  ✓ 已完成跳过：{p['name'] or p['objectid']}")
                    continue
                log(f"  ▶ [{p['type']}] {p['name'] or p['objectid'] or '(未命名)'}")
                try:
                    if p["type"] == "video":
                        ok = self.do_video(page, chname, p)
                    elif p["type"] in ("work", "exam"):
                        if p["type"] == "exam" and not self.cfg.get("auto_exam"):
                            log("    考试默认不动（config.auto_exam=false）", "SKIP")
                            continue
                        ok = self.do_quiz(page, chname, p)
                    else:
                        ok = self.do_passive(chname, p)
                    self.mark(chname, p, ok, "" if ok else "未完成")
                except Exception as e:
                    log(f"    异常：{e}", "ERROR")
                    self.mark(chname, p, False, str(e)[:140])
            log(f"  章节收尾：{chname}")
        left = [(a, b) for a, v in self.done["chapters"].items() for b, ok in v.items() if not ok]
        log(f"全部跑完，未成功 {len(left)} 项" + ("：" + ", ".join(f"{a}/{b}" for a, b in left[:10]) if left else ""))
        return {"left": left, "state": self.done}

    def do_video(self, page, chname, p) -> bool:
        self._last_t = 0
        self.a.refer(f"{MOOC1}/mycourse/studentstudy?courseId={self.c.courseid}&chapterId={p['chapterId']}")
        # 直刷（A 路）默认关：2026 版心跳带 md5 签名，改数字会被 403。
        # 需要尝试时把 config.json 里 use_api_video 设成 true。
        if self.cfg.get("use_api_video") and video_mod.finish_by_heartbeat(self.a, self.c, p, self.cfg, chname):
            return True
        if page is None:
            log("    无浏览器通道，直刷未成，标记待重试", "WARN")
            return False
        url = (f"{MOOC1}/mycourse/studentstudy?chapterId={p['chapterId']}"
               f"&courseId={self.c.courseid}&clazzid={self.c.clazzid}"
               f"&cpi={self.c.cpi}&enc={self.c.enc}")
        if url.startswith("//"):
            url = "https:" + url
        page.goto(url, wait_until="domcontentloaded")
        time.sleep(3)
        played = False
        for fr in page.frames[1:]:
            if ("video" in fr.url) or ("ananas" in fr.url):
                played = video_mod.finish_by_browser(fr, p, self.cfg)
                break
        if not played:
            played = video_mod.finish_by_browser(page, p, self.cfg)
        return played

    def do_quiz(self, page, chname, p) -> bool:
        if page is None:
            log("    测验需要浏览器通道", "WARN")
            return False
        # 章节测验：cards 里带 workid，必须走"点任务点"的路径（直接拼 URL 会被 3004 拒）
        if p.get("workid"):
            ctx = None
            try:
                ctx = page.context
            except Exception:
                ctx = None
            if ctx is not None:
                return self.do_work_click(ctx, {"name": chname,
                                                "chapterId": p.get("chapterId") or ""})
        url = p["url"] or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith("http"):
            url = (f"{MOOC1}/work/doHomeWorkNew?courseId={self.c.courseid}"
                   f"&classId={self.c.clazzid}&workId={p.get('jobid')}")
        r = quiz_mod.do_work(page, self.a, self.c, url, self.cfg)
        return bool(r.get("ok"))

    def do_passive(self, chname, p) -> bool:
        url = p["url"] or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith("http"):
            url = (f"{MOOC1}{url}" if url.startswith("/") else
                   f"{MOOC1}/mycourse/studentstudy?courseId={self.c.courseid}&chapterId={p['chapterId']}")
        try:
            self.a.get(url, timeout=20)
            time.sleep(1.5)
            return True
        except Exception as e:
            log(f"    被动访问失败 {e}", "WARN")
            return False

    # ---------------- 并行播放 + 章节测验 ----------------
    def _section_url(self, ch):
        c = self.c
        return (f"{MOOC1}/mycourse/studentstudy?chapterId={ch['chapterId']}"
                f"&courseId={c.courseid}&clazzid={c.clazzid}&cpi={c.cpi}&enc={c.enc}")

    def run_parallel(self, ctx, only=None, workers=None):
        """N 个标签页并行播视频；测验单独排队，跑完视频后逐个点进去做。

        播放和心跳都是浏览器自己异步做的，我们只是"发令 + 轮询"，
        所以单线程就能同时驱动 N 个页面：吞吐 = N × 2 倍速。
        """
        c = self.c
        if not c.chapters:
            c.fetch_title(); c.fetch_tree()
        workers = int(workers or self.cfg.get('parallel', 1) or 1)
        if workers > 1:
            log('提示：学习通禁止同账号多个页面同时播放，多开会互相踢下线；已按单路运行', 'WARN')
            workers = 1
        log(f"课程《{c.title}》 {len(c.chapters)} 节 —— 并行 {workers} 路 + 自动测验", "RUN")

        start_index = int(self.cfg.get("start_index") or 0)
        pending = [ch for ch in c.chapters[start_index:]
                   if (ch.get("total", 0) or 0) > 0 and not ch.get("all_done")
                   and not self.done_already(ch["name"], {"name": ch["name"]})]
        if only:
            pending = [ch for ch in pending if only in ch["name"]]
        log(f"待处理 {len(pending)} 节")

        work_queue = []
        active, finished = [], 0
        while pending or active:
            while pending and len(active) < workers:
                ch = pending.pop(0)
                marg = c.fetch_cards(ch["chapterId"])
                pts = c.points_from_cards(marg, ch["chapterId"])
                if any(p["type"] == "work" for p in pts):
                    work_queue.append(ch)
                    log(f"  ✎ 测验排到后面：{ch['name']}")
                vids = [p for p in pts if p["type"] == "video"]
                if vids and all(p.get("done") for p in vids) and not any(
                        p["type"] == "work" for p in pts):
                    log(f"  ✓ 已看完，跳过：{ch['name']}")
                    self.mark(ch["name"], {"name": ch["name"]}, True)
                    continue
                if not any(p["type"] == "video" for p in pts):
                    if not any(p["type"] == "work" for p in pts):
                        log(f"  - 跳过（无视频/测验）：{ch['name']}")
                        self.mark(ch["name"], {"name": ch["name"]}, True)
                    continue
                pg = ctx.new_page()
                try:
                    pg.goto(self._section_url(ch), wait_until="domcontentloaded", timeout=45000)
                except Exception as e:
                    log(f"  ! 打开失败 {ch['name']}：{str(e)[:70]}", "WARN")
                    pg.close(); self.mark(ch["name"], {"name": ch["name"]}, False, "open"); continue
                active.append({"ch": ch, "page": pg, "t0": time.time()})
                log(f"  ▶ 播放 {ch['name']}（并行 {len(active)} 路）")

            if active:
                time.sleep(2)
                for item in list(active):
                    pg, ch = item["page"], item["ch"]
                    try:
                        done, frames = self._poll_page(pg)
                    except Exception:
                        done, frames = True, 0
                    try:
                        cur = pg.url or ''
                    except Exception:
                        cur = ''
                    if 'i.mooc.chaoxing.com' in cur or '/space/index' in cur:
                        log('  ! 被学习通踢下线（同账号不能多页同时播），改用单路继续', 'WARN')
                        self.mark(ch['name'], {'name': ch['name']}, False, 'kicked')
                        try:
                            pg.close()
                        except Exception:
                            pass
                        active.remove(item)
                        workers = 1
                        continue
                    if done:
                        log(f"  √ 完成 {ch['name']}（{time.time()-item['t0']:.0f}s）")
                        self.mark(ch["name"], {"name": ch["name"]}, True)
                        try:
                            pg.close()
                        except Exception:
                            pass
                        active.remove(item); finished += 1
                    elif time.time() - item["t0"] > 1500:
                        log(f"  ! 超时 {ch['name']}", "WARN")
                        self.mark(ch["name"], {"name": ch["name"]}, False, "timeout")
                        try:
                            pg.close()
                        except Exception:
                            pass
                        active.remove(item)

        if work_queue:
            log(f"—— 开始做测验，共 {len(work_queue)} 节", "RUN")
            for ch in work_queue:
                ok = self.do_work_click(ctx, ch)
                self.mark(ch["name"], {"name": ch["name"]}, ok, "" if ok else "quiz")
        log(f"全部结束：视频完成 {finished} 节，测验 {len(work_queue)} 节")
        return {"left": [], "state": self.done}

    def do_work_click(self, ctx, ch):
        """打开该节的 cards 页（num=1 才是作业页），点 work 任务点，进 frame 答题。

        直接拼 doHomeWorkNew 的 URL 会被 3004 拒；必须让前端自己点开，
        它才会带上 workAnswerId 等参数（实测可用）。
        """
        c = self.c
        cards = (f"{MOOC1}/mooc-ans/knowledge/cards?clazzid={c.clazzid}"
                 f"&courseid={c.courseid}&knowledgeid={ch['chapterId']}&num=1&ut=s"
                 f"&cpi={c.cpi}&mooc2=0")
        pg = ctx.new_page()
        try:
            pg.goto(cards, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            log(f"  ! 打开作业卡片失败：{str(e)[:70]}", "WARN")
            pg.close(); return False
        time.sleep(4)
        el = None
        try:
            el = pg.query_selector('iframe[data*="workid"]') or pg.query_selector("iframe")
        except Exception:
            pass
        if el is None:
            log(f"  - {ch['name']} 这一页没有作业任务点（多半已经做完），跳过", "WARN")
            pg.close(); return True
        try:
            el.click()
        except Exception as e:
            log(f"  ! 点击作业失败：{str(e)[:70]}", "WARN")
            pg.close(); return False
        wf = None
        for _ in range(15):
            time.sleep(2)
            for fr in pg.frames:
                if "doHomeWorkNew" in (fr.url or ""):
                    wf = fr
                    break
            if wf:
                break
        if wf is None:
            log("  ! 作业页面没出来", "WARN")
            pg.close(); return False
        time.sleep(4)
        r = quiz_mod.do_work_frame(wf, self.a, self.c, self.cfg)
        pg.close()
        return bool(r.get("ok"))
    def _poll_page(self, pg):
        """返回 (是否结束, 视频帧数)。

        核心技巧（已实测有效）：把 media 的 playbackRate 改成 8 倍，
        但让 getter 永远返回 2 —— 播放器以为自己在 2 倍速（它自己的上限），
        实际 media 以 8 倍速前进，心跳里的 playingTime 就是 8 倍增长，
        而且不是"拖动"（isdrag=0）。

        实测：599 秒的视频 64 秒播完，服务端 playTime 记到 598000/598000（已记完）。
        注意：课程首页的"已完成任务点 N/262"是缓存聚合值，会滞后，
        所以"是否真的完成"以 cards 里的 playTime 为准，不要看那个数字。
        """
        real = float(self.cfg.get("real_rate", 8) or 8)
        frames = 0
        ended = 0
        for fr in list(pg.frames):
            try:
                st = fr.evaluate("""(real) => {
                    if (!window.__cxq_rate) {
                        const proto = HTMLMediaElement.prototype;
                        const d = Object.getOwnPropertyDescriptor(proto, 'playbackRate');
                        if (d && d.set) {
                            Object.defineProperty(proto, 'playbackRate', {
                                configurable: true,
                                get() { return 2; },
                                set(v) { try { d.set.call(this, real); } catch (e) {} }
                            });
                            window.__cxq_rate = true;
                        }
                    }
                    const vs = [...document.querySelectorAll('video')];
                    if (!vs.length) return null;
                    let done = 0;
                    vs.forEach(v => {
                        try { v.muted = true; v.volume = 0; } catch (e) {}
                        if (v.paused && !v.ended) v.play().catch(() => {});
                        if (v.ended) done++;
                    });
                    const v = vs[0];
                    return {done: done, n: vs.length,
                            t: Math.round(v.currentTime || 0), d: Math.round(v.duration || 0)};
                }""", real)
            except Exception:
                continue
            if st:
                frames += st.get("n") or 1
                ended += st.get("done") or 0
                # 进度回退 = 被判定成"拖动进度条"了，降速重来
                t = st.get("t") or 0
                last = getattr(self, "_last_t", 0)
                # 哪怕只退 1 秒也算：说明被判定成"拖动进度条"了
                if last and t + 0.5 < last:
                    cur = float(self.cfg.get("real_rate", 16) or 16)
                    step = max(1.0, round(cur * 0.25, 1))     # 每次降 1/4，找得更准
                    newr = max(2.0, round(cur - step, 1))
                    self.cfg["real_rate"] = newr
                    log("进度回退 %.0fs → %.0fs，倍速 %gx → %gx 继续"
                        % (last, t, cur, newr), "WARN")
                    try:
                        from .config import load_cfg, save_cfg
                        _c = load_cfg(); _c["real_rate"] = newr; save_cfg(_c)
                    except Exception:
                        pass
                self._last_t = t
        try:
            if pg.evaluate("""() => !!document.querySelector('.ans-job-finished, .icon-yiwancheng')"""):
                return True, frames
        except Exception:
            pass
        return (frames > 0 and ended >= frames), frames
