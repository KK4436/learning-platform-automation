# -*- coding: utf-8 -*-
"""课程结构：课程 → 章节 → 任务点(video/work/read/discuss)。"""
import json, re, time, urllib.parse
from .config import MOOC1, MOOC2
from .log import log

def _json_or_jsonp(text: str):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


CATALOG_HIDDEN = ("cpi", "courseId", "clazzId", "enc")


def parse_catalog(html: str):
    """从「章节目录页」HTML 里解析小节列表。

    真实结构（2026 版 mooc2-ans）：
        <li>
          <div class="chapter_item" id="cur{chapterId}"
               onclick="toOld('courseId','chapterId','clazzId',0)" title="小节名">
            <span class="catalog_sbar">1.1</span> 小节名
            <input type="hidden" value="1" class="knowledgeJobCount"/>
            <span class="catalog_points_yi">1</span>
            <span class="bntHoverTips">1个待完成任务点</span>
          </div>
        </li>
    """
    out = []
    for li in (html or "").split("<li")[1:]:
        m = re.search(r"toOld\('(\d+)',\s*'(\d+)',\s*'(\d+)'", li)
        if not m:
            continue
        cid = m.group(2)
        name = re.search(r'title="([^"]+)"', li)
        num = re.search(r'class="catalog_sbar">([^<]*)<', li)
        tot = (re.search(r'value="(\d+)"\s+class="knowledgeJobCount"', li)
               or re.search(r'class="knowledgeJobCount"[^>]*value="(\d+)"', li))
        todo = re.search(r'(\d+)\s*个待完成任务点', li)
        out.append({
            "name": ((num.group(1).strip() + " " if num else "") + (name.group(1).strip() if name else cid)).strip(),
            "chapterId": cid,
            "type": "section",
            "total": int(tot.group(1)) if tot else 0,
            "todo": int(todo.group(1)) if todo else 0,
            # 目录页上打完勾的小节：catalog_state icon_yiwanc（"已完成"）
            "all_done": ("icon_yiwanc" in li),
            "url": "",
            "objectid": "",
            "jobid": "",
            "otherinfo": "",
            "raw": {},
        })
    return out


class Course:
    def __init__(self, auth, courseid, clazzid, cpi, enc=""):
        self.a = auth
        self.courseid = str(courseid)
        self.clazzid = str(clazzid)
        self.cpi = str(cpi)
        self.enc = enc or ""
        self.title = ""
        self.chapters = []

    def __repr__(self):
        return f"<Course {self.title} {self.courseid}/{self.clazzid}>"

    def fetch_title(self):
        try:
            r = self.a.get(f"{MOOC2}/mooc2-ans/mycourse/stu",
                           params={"courseid": self.courseid, "clazzid": self.clazzid,
                                   "cpi": self.cpi, "enc": self.enc, "pageHeader": 1, "v": 2})
            m = re.search(r"<title>(.*?)</title>", r.text, re.S)
            if m:
                self.title = re.sub(r"\s*-\s*超星.*$", "", m.group(1)).strip()
            elif "passport2" in (r.url or ""):
                log("课程页也跳到了登录页 —— 登录态无效", "WARN")
        except Exception as e:
            log(f"取课程名失败：{e}", "WARN")
        return self.title

    def _absorb_hidden(self, html: str):
        """目录页里带着权威的 cpi/courseId/clazzId/enc，用它覆盖 URL 里的旧值。"""
        for key in ("cpi", "courseId", "clazzId", "enc"):
            m = (re.search(r'id="%s"[^>]*value="([^"]*)"' % key, html)
                 or re.search(r'value="([^"]*)"[^>]*id="%s"' % key, html))
            if not (m and m.group(1)):
                continue
            val = m.group(1)
            if key == "cpi":
                self.cpi = val
            elif key == "courseId":
                self.courseid = val
            elif key == "clazzId":
                self.clazzid = val
            elif val != self.enc:
                log(f"目录页给了新的 enc（{val[:8]}…），已更新")
                self.enc = val

    def points_from_section(self, res: dict):
        """把单节学习页里的任务点抽出来（视频 / 测验 / 其它）。"""
        html = res.get("html") or ""
        pts, seen = [], set()
        for m in re.finditer(r'<iframe[^>]+src="([^"]+)"', html, re.S):
            url = m.group(1).replace("&amp;", "&")
            low = url.lower()
            if "ananas" in low or "video" in low or "objectid=" in low:
                kind = "video"
            elif "work" in low or "doscuss" in low or "selectworkquestion" in low:
                kind = "work"
            elif "discuss" in low or "topic" in low:
                kind = "discuss"
            else:
                kind = "other"
            if url[:120] in seen:
                continue
            seen.add(url[:120])
            mo = re.search(r"objectid=(\d+)", url, re.I)
            mj = re.search(r"jobid=([\w-]+)", url, re.I)
            pts.append({
                "name": "视频" if kind == "video" else ("作业/测验" if kind == "work" else kind),
                "type": kind, "url": url,
                "objectid": mo.group(1) if mo else "",
                "jobid": mj.group(1) if mj else "",
                "chapterId": "",
                "otherinfo": url.split("?", 1)[1] if "?" in url else "",
                "raw": {},
            })
        marg = res.get("marg") or {}
        if isinstance(marg, dict):
            oid = str(marg.get("objectid") or marg.get("objectId") or "")
            if oid and not any(p["objectid"] == oid for p in pts):
                pts.append({"name": marg.get("name") or "视频", "type": "video", "url": "",
                            "objectid": oid, "jobid": str(marg.get("jobid") or ""),
                            "chapterId": "",
                            "otherinfo": json.dumps(marg, ensure_ascii=False)[:400], "raw": marg})
        return pts

    def _extract_marg(self, html: str):
        """从 knowledge/cards 页面里抠出 mArg JSON。

        坑：页面里先有 `mArg = ""`，再在 try 块里赋值真正的对象，
        所以必须从 "=" 之后第一个字符判断是不是 "{"，不能直接 find("{")。
        """
        start = 0
        while True:
            i = html.find("mArg", start)
            if i < 0:
                return None
            eq = html.find("=", i)
            if eq < 0:
                return None
            j = eq + 1
            while j < len(html) and html[j] in " \t\r\n":
                j += 1
            if j < len(html) and html[j] == "{":
                depth = 0
                for k in range(j, len(html)):
                    c = html[k]
                    if c == "{":
                        depth += 1
                    elif c == "}":
                        depth -= 1
                        if depth == 0:
                            try:
                                return json.loads(html[j:k + 1])
                            except Exception:
                                break
            start = i + 4
    def fetch_cards(self, chapterId: str, max_pages: int = 4) -> dict:
        """取一节的全部任务点（附件是分页的：num=0 视频、num=1 作业…）。

        只取 num=0 会漏掉章节测验，所以这里往后翻几页合并 attachments。
        """
        base = {"clazzid": self.clazzid, "courseid": self.courseid, "knowledgeid": chapterId,
                "ut": "s", "cpi": self.cpi, "mooc2": 0, "isMicroCourse": "false",
                "editorPreview": 0}
        merged = None
        for num in range(max_pages):
            params = dict(base, num=num)
            try:
                r = self.a.get(f"{MOOC1}/mooc-ans/knowledge/cards", params=params,
                               headers={"Referer": f"{MOOC1}/mycourse/studentstudy"})
            except Exception as e:
                log(f"取任务点失败：{e}", "WARN")
                break
            body = r.text or ""
            if r.status_code == 202 or "提示页面" in body[:600] or "验证" in body[:600]:
                from .config import BASE, safe_write
                safe_write(BASE / "debug_risk.html", body[:50000])
                log("触发风控（202 提示页）：先歇 120 秒再继续，别连着点", "WARN")
                time.sleep(120)
                try:
                    r = self.a.get(f"{MOOC1}/mooc-ans/knowledge/cards", params=params,
                                   headers={"Referer": f"{MOOC1}/mycourse/studentstudy"})
                    body = r.text or ""
                except Exception:
                    body = ""
                if "提示页面" in body[:600]:
                    log("还在风控里，本节先跳过", "WARN")
                    break
            marg = self._extract_marg(body)
            atts = (marg or {}).get("attachments") or []
            if not atts:
                break
            if merged is None:
                merged = marg
                merged["attachments"] = []
            merged["attachments"].extend(atts)
        if merged is None:
            from .config import BASE, safe_write
            safe_write(BASE / "debug_cards.html", "")
        return merged or {}
    def points_from_cards(self, marg: dict, chapterId: str = ""):
        pts = []
        for att in (marg or {}).get("attachments") or []:
            prop = att.get("property") or {}
            module = (prop.get("module") or "").lower()
            if module == "work" or att.get("type") == "workid":
                wid = str(prop.get("workid") or "")
                if wid:
                    pts.append({
                        "name": prop.get("title") or "章节测验",
                        "type": "work", "url": "", "workid": wid,
                        "jobid": str(prop.get("jobid") or att.get("jobid") or ""),
                        "enc": att.get("enc") or "",
                        "chapterId": chapterId, "objectid": "", "otherinfo": "",
                        "duration": 0, "raw": att,
                    })
                continue
            oid = str(att.get("objectId") or prop.get("objectid") or "")
            if not oid or oid == "0":
                continue
            job = str(att.get("jobid") or prop.get("jobid") or att.get("_jobid") or "")
            _dur = att.get("attDuration") or 0
            _played = att.get("playTime") or 0
            pts.append({
                "done": bool(_dur) and _played >= _dur * 1000,
                "name": prop.get("name") or "视频",
                "type": "video",
                "url": "",
                "objectid": oid,
                "jobid": job,
                "chapterId": chapterId,
                "otherinfo": att.get("otherInfo") or "",
                "duration": att.get("attDuration") or 0,
                "enc": att.get("attDurationEnc") or "",
                "playTime": att.get("playTime") or 0,
                "raw": att,
            })
        return pts

    def _catalog_sources(self):
        base = f"{MOOC2}/mooc2-ans/mycourse/stu?courseid={self.courseid}"
        return [
            (f"{MOOC2}/mooc2-ans/mycourse/studentcourse",
             {"courseid": self.courseid, "clazzid": self.clazzid, "cpi": self.cpi,
              "enc": self.enc, "openc": 1, "t": int(time.time() * 1000)}, base),
            (f"{MOOC2}/mooc2-ans/mycourse/stu",
             {"courseid": self.courseid, "clazzid": self.clazzid, "cpi": self.cpi,
              "enc": self.enc, "pageHeader": 1, "v": 2}, base),
        ]

    def fetch_tree(self):
        """目录页（服务端渲染）→ 解析小节；失败再退回老 JSON 接口。

        注意：enc 必须用页面里给的那份，用 URL 里带过来的旧值会得到
        「enc校验失败」的 404 页——这是踩过的坑。
        """
        for url, params, refer in self._catalog_sources():
            try:
                r = self.a.get(url, params=params, headers={"Referer": refer})
            except Exception as e:
                log(f"目录页请求失败：{e}", "WARN")
                continue
            html = r.text or ""
            if "fanyaChapter" in html or "chapter_item" in html:
                self._absorb_hidden(html)
                m = re.search(r"<title>(.*?)</title>", html, re.S)
                if m and m.group(1).strip():
                    self.title = re.sub(r"\s*-\s*超星.*$", "", m.group(1)).strip()
                chs = parse_catalog(html)
                if chs:
                    self.chapters = chs
                    tot = sum(c["total"] for c in chs)
                    log(f"目录页解析到 {len(chs)} 个小节 / {tot} 个任务点")
                    return chs
            if "enc" in html and "校验失败" in html:
                log("目录页返回 enc校验失败，换下一个入口重试", "WARN")

        params = {"courseid": self.courseid, "clazzid": self.clazzid, "cpi": self.cpi,
                  "enc": self.enc, "openc": 1, "t": int(time.time() * 1000)}
        r = self.a.get(f"{MOOC2}/mooc2-ans/mycourse/studentcourse", params=params)
        body = r.text or ""
        data = _json_or_jsonp(body)
        if data:
            chs = data.get("data") or data.get("chapters") or []
            out = []
            for ch in chs:
                chid = str(ch.get("id") or ch.get("chapterId") or "")
                points = []
                for u in (ch.get("units") or ch.get("points") or []):
                    for p in ([u] if ("objectid" in u or "url" in u) else (u.get("points") or [])):
                        points.append(self._norm(p, chid))
                out.append({"name": ch.get("name") or ch.get("title") or "",
                            "chapterId": chid, "points": points, "type": "chapter"})
            self.chapters = [c for c in out if c["points"]]
            log(f"JSON 接口解析到 {len(self.chapters)} 章")
            return self.chapters
        chs = parse_catalog(body)
        if chs:
            self._absorb_hidden(body)
            self.chapters = chs
            log(f"JSON 接口返回 HTML，改从 HTML 解析到 {len(chs)} 个小节")
            return chs
        self.last_error = self._diagnose(r)
        return []

    def _diagnose(self, r) -> str:
        """解析失败时判断到底是谁的问题，并把证据落盘。"""
        from .config import BASE, safe_write
        body = r.text or ""
        safe_write(BASE / "debug_tree.html", body[:200000])
        url = (r.url or "").lower()
        head = body[:4000]
        if "passport2.chaoxing.com" in url or "用户登录" in head or 'id="loginBox"' in head:
            log("接口被重定向到登录页 —— 说明程序没有有效登录态", "ERROR")
            log("请点【② 登录（扫码）】重新登录，扫码后等浏览器窗口自己关闭", "ERROR")
            return "login"
        if "验证" in head or "verify" in url:
            log("被要求人机验证 —— 短时间内请求过多，歇 10 分钟再试", "ERROR")
            return "verify"
        log(f"HTTP {r.status_code} 最终URL {url[:120]}", "ERROR")
        log(f"返回前 200 字：{head[:200]}", "ERROR")
        log(f"完整内容已存到 {BASE / 'debug_tree.html'}，可以发给我", "ERROR")
        return "unknown"

    def _norm(self, p, chid):
        url = p.get("url") or ""
        kind = (p.get("type") or p.get("jobtype") or "").lower()
        if not kind:
            u = url.lower()
            if "work" in u or "selectworkquestion" in u:
                kind = "work"
            elif p.get("objectid") or "video" in u or "ananas" in u:
                kind = "video"
            elif "doscuss" in u or "discuss" in u:
                kind = "discuss"
            elif "read" in u or "knowledge" in u:
                kind = "read"
            else:
                kind = "other"
        return {"name": (p.get("name") or p.get("title") or "").strip(), "type": kind,
                "url": url, "objectid": str(p.get("objectid") or ""),
                "jobid": str(p.get("jobid") or p.get("jobId") or ""),
                "chapterId": chid,
                "otherinfo": p.get("otherInfo") or p.get("otherinfo") or "",
                "raw": p}

    def fetch_section(self, chapterId: str) -> dict:
        r = self.a.get(f"{MOOC1}/mycourse/studentstudy",
                       params={"courseId": self.courseid, "clazzid": self.clazzid,
                               "chapterId": chapterId, "cpi": self.cpi, "enc": self.enc})
        html = r.text or ""
        res = {"html": html, "iframes": [], "marg": None}
        for m in re.finditer(r'<iframe[^>]+src="([^"]+)"', html, re.S):
            res["iframes"].append(m.group(1).replace("&amp;", "&"))
        mm = re.search(r"mArg\s*=\s*(\{.*?\})\s*;", html, re.S)
        if mm:
            res["marg"] = _json_or_jsonp(mm.group(1))
        return res
