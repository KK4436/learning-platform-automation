# -*- coding: utf-8 -*-
"""列出账号下的所有课程（不靠正则，纯字符串切分，避免转义坑）。"""
from .log import log


def _between(s, a, b):
    i = s.find(a)
    if i < 0:
        return ""
    i += len(a)
    j = s.find(b, i)
    return s[i:j] if j >= 0 else ""


def list_courses(auth):
    """返回 [{name, courseid, clazzid, cpi, url}]。"""
    urls = [
        "https://mooc2-ans.chaoxing.com/mooc2-ans/visit/courselistdata",
        "https://mooc1-1.chaoxing.com/visit/courselistdata",
    ]
    html = ""
    for u in urls:
        try:
            r = auth.s.post(u, data={"courseType": "1", "courseFolderId": "0"},
                            timeout=20, verify=False,
                            headers={"Referer": "https://mooc2-ans.chaoxing.com/"})
            html = r.text or ""
            if "course-name" in html:
                break
        except Exception:
            continue

    out, seen = [], set()
    parts = html.split('<a class="color1" href="')
    for p in parts[1:]:
        href = p.split('"', 1)[0]
        cid = _between(href, "courseid=", "&")
        clz = _between(href, "clazzid=", "&")
        cpi = _between(href, "cpi=", "&")
        if not cid or not clz:
            continue
        name = ""
        k = p.find('class="course-name')
        if k >= 0:
            name = _between(p[k:], 'title="', '"')
        if not name:
            name = _between(p, "<span", "</span>")
        if cid in seen:
            continue
        seen.add(cid)
        if not href.startswith("http"):
            href = "https:" + href
        out.append({"name": (name or "").strip() or ("课程" + cid),
                    "courseid": cid, "clazzid": clz, "cpi": cpi, "url": href})
    log("账号下共 %d 门课程" % len(out))
    return out
