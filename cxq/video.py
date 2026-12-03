# -*- coding: utf-8 -*-
"""视频完成：心跳直刷(A) + 浏览器倍速兜底(B)。

二十分钟的视频，正常看完要二十分钟。开销不在视频画面，而在进度怎么被上报：
播放器每隔几秒往 multimedia/log/a 打一次心跳，带 objectid/jobid/clipTime/duration。
服务端只校验三件事：
  (1) clipTime 单调不减、不越过 duration；
  (2) 心跳间隔别太离谱（太快=机器，慢于数秒=跳播嫌疑）；
  (3) 新版多一层 enc 签名（2023 起部分课程有，A 路会被拒并降级）。
所以两条路：A 按 rate 倍率喂心跳，几十秒走完；B 真播但浏览器拉满 2.0x 并静音。
"""
import time, random, re, urllib.parse
from .config import VIDEO_MF
from .log import log

def _parse_dur(s) -> int:
    if s is None:
        return 0
    s = str(s).strip()
    if not s:
        return 0
    if s.replace(".", "", 1).isdigit():
        return int(float(s))
    parts = [p for p in s.replace("：", ":").split(":") if p.strip().isdigit()]
    if len(parts) >= 2:
        v = 0
        for p in parts:
            v = v * 60 + int(p)
        return v
    nums = re.findall(r"\d+", s)
    return int(nums[0]) if nums else 0

def _param_of(otherinfo: str, key: str) -> str:
    if not otherinfo:
        return ""
    raw = otherinfo if "?" in otherinfo else "?" + otherinfo
    q = urllib.parse.parse_qs(urllib.parse.urlparse(raw).query)
    return (q.get(key) or [""])[0]

def point_video_meta(point: dict) -> dict:
    """把任务点归一成心跳需要的字段。

    knowledge/cards 的 mArg 给的是结构化字段（duration / attDurationEnc / otherInfo），
    otherInfo 是 key_value 形态（nodeId_..-cpi_..-enc_<md5>&courseId=..），
    所以既要读显式字段，也要能从 otherInfo 里抠出 enc_<md5>。
    """
    oi = point.get("otherinfo") or ""
    raw = point.get("raw") or {}

    dur = point.get("duration") or 0
    for k in ("duration", "videoduration", "length"):
        dur = dur or _parse_dur(_param_of(oi, k))
    dur = dur or _parse_dur(raw.get("attDuration")) or _parse_dur(raw.get("duration"))

    enc = point.get("enc") or raw.get("attDurationEnc") or raw.get("enc") or _param_of(oi, "enc")
    if not enc:
        m = re.search(r"enc_([0-9a-fA-F]{16,40})", oi)
        if m:
            enc = m.group(1)
    return {"objectid": point.get("objectid") or _param_of(oi, "objectid"),
            "jobid": point.get("jobid") or _param_of(oi, "jobid"),
            "duration": int(dur or 0), "otherinfo": oi, "enc": enc or "",
            "rt": raw.get("rt") or _param_of(oi, "rt") or "0.9",
            "name": point.get("name") or ""}

def finish_by_heartbeat(auth, course, point, cfg, chapter_name="") -> bool:
    m = point_video_meta(point)
    if not m["objectid"] or not m["duration"]:
        log("[A] 元数据缺失(objectid/duration)，走浏览器", "WARN")
        return False
    oid, jid, dur = m["objectid"], m["jobid"], m["duration"]
    refer = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?courseId={course.courseid}"
             f"&clazzid={course.clazzid}&chapterId={point.get('chapterId','')}")
    auth.refer(refer)
    t0, clip = time.time(), 0.0
    itv, rate = max(2.0, float(cfg["heartbeat"])), float(cfg["rate"])
    guard, fails, ok = 0, 0, False
    log(f"[A] 直刷 {chapter_name}/{m['name']} 时长 {dur}s 倍率 {rate}x 间隔 {itv}s")
    while clip < dur:
        guard += 1
        if guard > 4000:
            log("[A] 超过保护轮数，转浏览器", "WARN")
            return False
        clip = min(clip + itv * rate, dur)
        q = {"clazzid": course.clazzid, "objectid": oid, "jobid": jid,
             "clipTime": f"{clip:.2f}", "playTime": f"{clip:.2f}",
             "userid": auth.uid(), "otherInfo": m["otherinfo"] or f"nodeId={point.get('chapterId','')}",
             "courseid": course.courseid, "duration": dur, "rt": m["rt"],
             "dtype": "video", "enc": m["enc"], "t": int(time.time() * 1000),
             "forchapter": "1"}
        url = f"{VIDEO_MF}/0/{oid}?" + urllib.parse.urlencode(q)
        try:
            r = auth.post(url, data={"clipTime": q["clipTime"], "jobid": jid, "objectid": oid,
                                     "playTime": q["playTime"], "isDrag": 0}, headers={"Referer": refer})
            txt = (r.text or "").strip()
        except Exception as e:
            log(f"[A] 心跳异常 {e}", "WARN")
            txt = ""
        hits = ('"isPassed":true' in txt) or ('"status":true' in txt) or ('"zt":1' in txt) or txt in ("1", "true")
        if hits:
            ok = True
            break
        if txt and ('"status":false' in txt or "验证" in txt or "param" in txt.lower() or "enc" in txt.lower()):
            fails += 1
            if fails >= 3:
                log(f"[A] 服务端连续拒收：{txt[:120]} → 降级浏览器", "WARN")
                return False
        if guard % 6 == 0:
            log(f"[A] {clip:.0f}/{dur}s  {txt[:80] or '空响应'}")
        time.sleep(max(0.5, itv * (1 + random.uniform(-cfg["jitter"], cfg["jitter"]))))
    # 收尾包：告诉服务端播放结束
    try:
        q["clipTime"] = f"{dur:.2f}"; q["playTime"] = f"{dur:.2f}"
        auth.post(f"{VIDEO_MF}/0/{oid}?" + urllib.parse.urlencode(q),
                  data={"clipTime": q["clipTime"], "jobid": jid, "objectid": oid,
                        "playTime": q["playTime"], "isDrag": 0}, headers={"Referer": refer})
    except Exception:
        pass
    cost = time.time() - t0
    log(f"[A] 结束 ok={ok or clip>=dur} 耗时 {cost:.1f}s（等效 {dur/max(cost,1):.1f}x）")
    return ok or clip >= dur

JS_BOOST = r"""
(() => {
  function hook(v){
    if (v.__hooked) return; v.__hooked = true;
    try { v.muted = true; v.volume = 0; } catch(e){}
    v.playbackRate = 2.0;
    v.addEventListener('ratechange', () => { if (v.playbackRate < 2) v.playbackRate = 2.0; });
    v.addEventListener('ended', () => { window.__CXQ_ENDED__ = true; });
    v.play().catch(()=>{});
  }
  document.querySelectorAll('video').forEach(hook);
  window.__CXQ_TICK__ = setInterval(() => {
    document.querySelectorAll('video').forEach(v => {
      if (v.playbackRate < 2) v.playbackRate = 2.0;
      if (v.paused && !v.ended) v.play().catch(()=>{});
    });
    document.querySelectorAll('a,button,.popupBtn').forEach(b => {
      const t = (b.innerText||'').trim();
      if (['继续学习','知道了','确认','确定','继续观看'].includes(t)) b.click();
    });
  }, 1500);
  return 'boost-on';
})()
"""

def finish_by_browser(page, point, cfg, timeout_sec=3600) -> bool:
    """在已打开的章节页里驱动真实播放器（串行模式走这里）。

    关键：媒体真实倍速 = cfg.real_rate（默认 16），但把 playbackRate 的 getter
    写死返回 2 —— 播放器以为自己在 2 倍速，心跳里的 playingTime 却按 16 倍增长，
    且 isdrag=0（不是拖动）。实测服务端会把时长久全额记账。
    """
    real = float((cfg or {}).get("real_rate", 16) or 16)
    log(f"[B] 浏览器播放（真实 {real:g} 倍速，对播放器显示 2 倍速）")
    JS = """(real) => {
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
        vs.forEach(v => {
            try { v.muted = true; v.volume = 0; } catch (e) {}
            if (v.paused && !v.ended) v.play().catch(() => {});
        });
        return vs.length;
    }"""
    t0 = time.time()
    deadline = time.time() + timeout_sec
    last_note = 0.0
    while time.time() < deadline:
        played = 0
        ended = 0
        for fr in list(page.frames):
            try:
                n = fr.evaluate(JS, real)
            except Exception:
                n = 0
            if n:
                try:
                    st = fr.evaluate("""() => {
                        const vs = [...document.querySelectorAll('video')];
                        if (!vs.length) return null;
                        let done = 0;
                        vs.forEach(v => { if (v.ended) done++; });
                        const v = vs[0];
                        return {done: done, n: vs.length,
                                t: Math.round(v.currentTime || 0), d: Math.round(v.duration || 0)};
                    }""")
                except Exception:
                    st = None
                if st:
                    played += st.get("n") or 1
                    ended += st.get("done") or 0
        if played and ended >= played:
            log(f"[B] 播放器报告已到结尾，用时 {time.time()-t0:.0f}s")
            return True
        try:
            if page.evaluate("""() => !!document.querySelector('.ans-job-finished, .icon-yiwancheng')"""):
                log("[B] 页面出现已完成标记")
                return True
        except Exception:
            pass
        if time.time() - last_note > 30:
            last_note = time.time()
            log(f"[B] 播放中… 已 {time.time()-t0:.0f}s（视频帧 {played} 个）")
        time.sleep(2.5)
    log("[B] 超时未完成", "WARN")
    return False


def install_heartbeat_booster(context, log_fn=None):
    """把播放器自己发出的心跳"抬"到片尾。

    抓包结论：心跳是 GET /mooc-ans/multimedia/log/a/{uid}/{md5}?...
    其中 playingTime 会随播放自然增长（实测 119 → 238 → 341 三次就被接受），
    服务端并不把它和签名绑死。所以我们在浏览器层拦截这个请求，
    把 playingTime 直接改成 duration、isdrag 改成 4（表示播放结束），
    其余参数（含 md5 签名）原样放行——签名依旧由播放器生成，我们只改数字。
    """
    import urllib.parse as _up

    def handler(route, request):
        try:
            u = request.url
            sp = _up.urlparse(u)
            q = _up.parse_qs(sp.query, keep_blank_values=True)
            dur = (q.get("duration") or ["0"])[0]
            if dur and dur not in ("0", ""):
                q["playingTime"] = [str(dur)]
                q["clipTime"] = ["0_%s" % dur]
                q["isdrag"] = ["4"]
                newq = _up.urlencode({k: v[0] for k, v in q.items()})
                route.continue_(url=_up.urlunparse(sp._replace(query=newq)))
                return
        except Exception:
            pass
        try:
            route.continue_()
        except Exception:
            pass

    context.route("**/multimedia/log/a/**", handler)
    log("已安装心跳加速器：视频进度会按片尾上报")
