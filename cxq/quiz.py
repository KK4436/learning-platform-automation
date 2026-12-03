# -*- coding: utf-8 -*-
"""章节测验/考试：识别题目 → 取答案 → 填 → 交 → 验分（要求全对）。

答案三层，逐层降级：
  L1 页面内嵌：不少测验 DOM 里就带答案（input 的 data 属性、已批改页 .rightAnswer）。
  L2 题库接口：/api/answerwqbid 按 questionId 查，覆盖率决定正确率。
  L3 LLM/启发式：接 OpenAI 兼容接口；拿不到答案时按启发式给一个，
     但分数不到 quiz_min_score 就不认，记录后可重做（学习通取最高分）。
"""
import json, re, time
from .config import MOOC1
from . import fontmap
from . import glyph
from . import ocr
from . import qbank

_DECODE_FONT = False
_WEBBRAIN_FAIL = 0      # 网页问答连续失败次数，>=2 就本次运行不再调用   # 映射按页随机，默认不启用
from .log import log

JS_SCAN = r"""
() => {
  const out = [];
  document.querySelectorAll('.TiMu').forEach((q, i) => {
    const qid = q.getAttribute('data') || '';
    const stemEl = q.querySelector('.Zy_TItle');
    const stem = (stemEl ? stemEl.innerText : '').replace(/\s+/g, ' ').trim();
    const type = (stem.match(/【(.*?)】/) || [])[1] || '';
    const opts = [];
    q.querySelectorAll('li').forEach(li => {
      const inp = li.querySelector('input');
      if (!inp) return;
      const aa = li.querySelector('a');
      opts.push({v: inp.value, name: inp.name,
                 text: ((aa ? aa.innerText : li.innerText) || '').replace(/\s+/g, ' ').trim().slice(0, 80)});
    });
    const txt = [...q.querySelectorAll('input[type=text],textarea')].map(x => x.name);
    out.push({qi: i, qid: qid, stem: stem, typetxt: type, opts: opts, inputs: txt, right: ''});
  });
  return out;
}
"""
JS_FONT = r"""
() => {
  let inline = '';
  const sheets = [];
  for (const ss of document.styleSheets) {
    if (ss.href) { sheets.push(ss.href); continue; }
    try { inline += [...ss.cssRules].map(r => r.cssText).join(''); } catch (e) {}
  }
  return {inline: inline, sheets: sheets};
}
"""


JS_FILL = r"""
(payload) => {
  let n = 0;
  for (const p of payload) {
    if (p.indices) {
      const list = [...document.getElementsByName(p.name)];
      for (const i of p.indices) {
        let el = list[i];
        if (!el) continue;
        el.click(); el.checked = true;
        el.dispatchEvent(new Event('change', {bubbles: true}));
        n++;
      }
    }
    if (p.vals && p.vals.length) {
      for (const v of p.vals) {
        const el = [...document.getElementsByName(p.name)].find(x => x.value === v);
        if (el) { el.click(); el.checked = true;
                  el.dispatchEvent(new Event('change', {bubbles: true})); n++; }
      }
    }
    if (p.texts) {
      document.getElementsByName(p.name).forEach((el, i) => {
        if (p.texts[i] !== undefined) {
          el.value = p.texts[i];
          el.dispatchEvent(new Event('input',{bubbles:true}));
          el.dispatchEvent(new Event('change',{bubbles:true})); n++;
        }
      });
    }
  }
  return n;
}
"""

JS_CLICK_SUBMIT = r"""
() => {
  const hit = [...document.querySelectorAll('a,button,input[type=button],input[type=submit],.btnSubmit')]
    .find(b => /提交|交卷/.test((b.innerText||b.value||'')));
  if (hit) { hit.click(); return (hit.innerText||hit.value||'').trim(); }
  return '';
}
"""

JS_SCORE = r"""
() => {
  const t = document.body.innerText;
  const m = t.match(/(\d+(?:\.\d+)?)\s*分/);
  return {score: m ? parseFloat(m[1]) : null, pass: /全部答对|满分/.test(t)};
}
"""

def answers_from_bank(auth, course, qids, timeout=12):
    out = {}
    for qid in qids or []:
        u = (f"{MOOC1}/api/answerwqbid?courseId={course.courseid}&classId={course.clazzid}"
             f"&api=1&field=1&questionId={qid}&t={int(time.time()*1000)}")
        try:
            r = auth.get(u, headers={"Referer": f"{MOOC1}/work/doHomeWorkNew"}, timeout=timeout)
            txt = (r.text or "").strip()
            if not txt or txt[:60].lower().startswith("<!doctype") or "<html" in txt[:80].lower():
                continue
            try:
                d = json.loads(txt)
            except Exception:
                continue
            v = d
            if isinstance(v, dict):
                v = v.get("data", v.get("answer", ""))
            if isinstance(v, list) and v:
                v = v[0].get("answer") if isinstance(v[0], dict) else v[0]
            if isinstance(v, dict):
                v = v.get("answer", "")
            v = str(v or "").strip()
            if v:
                out[qid] = v
        except Exception:
            continue
    log(f"[L2] 题库命中 {len(out)}/{len(qids or [])}")
    return out

def llm_answer(q, cfg) -> list:
    import os, requests
    key = os.getenv("CXQ_LLM_KEY") or cfg.get("llm_key")
    if not key:
        return []
    base = (os.getenv("CXQ_LLM_BASE") or cfg.get("llm_base") or "https://api.deepseek.com/v1").rstrip("/")
    model = cfg.get("llm_model") or "deepseek-chat"
    prompt = (f"类型：{q['typetxt']}\n题干：{q['stem']}\n选项：\n"
              + "\n".join(f"{chr(65+i)}. {o['text']}" for i, o in enumerate(q["opts"]))
              + "\n只输出答案字母，多选连写如 ABD，判断输出 对/错，不要解释。")
    try:
        r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                          json={"model": model, "temperature": 0,
                                "messages": [{"role": "user", "content": prompt}]}, timeout=40)
        ans = r.json()["choices"][0]["message"]["content"].strip()
        if "判断" in q["typetxt"]:
            return [0] if ("对" in ans or "正确" in ans) else [1]
        up = ans.upper()
        return [ord(c) - 65 for c in up if "A" <= c <= "Z" and ord(c) - 65 < len(q["opts"])]
    except Exception as e:
        log(f"[L3] LLM 失败 {e}", "WARN")
        return []

def _parse_batch(head, items):
    """从模型回复里解析 {题号: [选项值]}。items 是 [(序号, q), ...]。"""
    import re as _re
    got = {}
    for m in _re.finditer(r"(?:第\s*)?(\d+)\s*题?\s*[.、:：)）]\s*([A-Da-d对错]{1,6})", head):
        n = int(m.group(1))
        v = m.group(2)
        got[n] = ["true"] if v == "对" else (["false"] if v == "错" else [c.upper() for c in v])
    for n, _q in items:
        if n in got:
            continue
        m = _re.search(r"(?:第\s*)?%d\s*题?[^A-Da-d对错]{0,8}([A-Da-d]{1,6}|对|错)" % n, head)
        if not m:
            continue
        v = m.group(1)
        got[n] = ["true"] if v == "对" else (["false"] if v == "错" else [c.upper() for c in v])
    return got


def llm_batch_api(items, cfg):
    """一次性把所有题发给 OpenAI 兼容接口。返回 {序号: [选项值]}；没 key 返回 None。"""
    import os
    import requests
    key = os.getenv("CXQ_LLM_KEY") or (cfg.get("llm_key") or "").strip()
    if not key:
        return None
    base = (os.getenv("CXQ_LLM_BASE") or cfg.get("llm_base") or "").rstrip("/")
    model = cfg.get("llm_model") or "glm-4-flash"
    if not base:
        base = "https://open.bigmodel.cn/api/paas/v4"
    lines = ["下面是一份测验，请逐题作答。"]
    for n, q in items:
        lines.append("")
        lines.append("第%d题（%s）：%s" % (n, q.get("typetxt") or "", q.get("stem") or ""))
        for o in q.get("opts") or []:
            lines.append("  %s. %s" % (o.get("v"), o.get("text")))
    lines.append("")
    lines.append("只输出答案，每题一行，例如：1.A  2.B  3.ACD；判断题写 对 或 错。不要解释。")
    prompt = "  ".join(lines)
    try:
        r = requests.post(base + "/chat/completions",
                          headers={"Authorization": "Bearer " + key,
                                   "Content-Type": "application/json"},
                          json={"model": model, "temperature": 0,
                                "messages": [{"role": "user", "content": prompt}]},
                          timeout=60)
        if r.status_code != 200:
            log("API 返回 %s：%s" % (r.status_code, (r.text or "")[:160]), "WARN")
            if r.status_code in (401, 403):
                if "." not in key:
                    log("密钥里没有点号，你多半只复制了 API Key ID（32 位那串）。"
                        "完整密钥形如 一串.一串，要点页面上的复制按钮整串拷走", "WARN")
                else:
                    log("密钥格式看着对，但被拒绝：可能已失效，去控制台删掉重建一个", "WARN")
            return {}
        ans = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        log("API 回答：%s" % (ans or "")[:80])
        return _parse_batch(ans or "", items)
    except Exception as e:
        log("API 调用失败：%s" % str(e)[:120], "WARN")
        return {}

def local_pick(q) -> list:
    opts = q["opts"]
    if not opts:
        return []
    if "判断" in q["typetxt"]:
        for i, o in enumerate(opts):
            if re.search(r"(对|正确|是|√|^T)", o["text"]):
                return [i]
        return [0]
    return [max(range(len(opts)), key=lambda i: len(opts[i]["text"]))]

def _page_font_map(target, auth):
    """从当前作业页抠出混淆字体并识别成 {码点: 汉字}（按页不同，必须现取现用）。"""
    import base64 as _b64
    import re as _re
    try:
        info = target.evaluate(JS_FONT) or {}
    except Exception:
        return {}
    css = info.get("inline") or ""
    face = ""
    m = _re.search(r"@font-face\s*{[^}]*font-cxsecret[^}]*}", css, _re.S)
    if m:
        face = m.group(0)
    if not face:
        for href in (info.get("sheets") or [])[:20]:
            try:
                url = ("https:" + href) if href.startswith("//") else href
                r = auth.get(url)
                t = r.text or ""
                if "font-cxsecret" in t:
                    mm = _re.search(r"@font-face\s*{[^}]*font-cxsecret[^}]*}", t, _re.S)
                    if mm:
                        face = mm.group(0)
                        break
            except Exception:
                continue
    mm = _re.search(r"base64,([A-Za-z0-9+/=]+)", face or "")
    if not mm:
        return {}
    try:
        fb = _b64.b64decode(mm.group(1))
        mp, low = glyph.to_map(fb)
        if low:
            log("字体识别：%d 个字形，%d 个把握不大" % (len(mp), len(low)))
        return mp or {}
    except Exception as e:
        log("字体识别失败：%s" % str(e)[:80], "WARN")
        return {}


def do_work_frame(target, auth, course, cfg) -> dict:
    """在已经打开好的作业页（Page 或 Frame）里答题，不负责导航。

    章节测验在页面里是个 iframe，由前端 JS 加载；直接拼 URL 会被 3004 拒，
    所以走"点任务点 → 等 iframe 出来 → 在这个 frame 里作答"这条路。
    """
    global _DECODE_FONT
    _DECODE_FONT = bool(cfg.get("decode_font"))
    globals()['_WEBBRAIN_FAIL'] = 0   # 每节重新给网页大模型一次机会
    qs = target.evaluate(JS_SCAN)
    # 优先：截图 + 系统 OCR。屏幕上渲染的是真字，比字形匹配准得多
    if cfg.get("ocr"):
        try:
            els = target.query_selector_all(".TiMu")
        except Exception:
            els = []
        _ok = 0
        _fail_streak = 0
        for i, q in enumerate(qs):
            if i >= len(els):
                break
            if _fail_streak >= 2:
                break
            txt = ocr.ocr_element(els[i], "q%d" % i)
            if txt:
                import re as _r2
                txt = _r2.sub(r"O(?=[A-D](?![A-Za-z]))", "", txt)
                txt = _r2.sub(r"^(\d+[.、])\s*", "", txt)
                q["raw_stem"] = q.get("stem") or ""
                q["stem"] = txt
                q["ocr_done"] = True
                _ok += 1
                _fail_streak = 0
            else:
                _fail_streak += 1
        log("截图 OCR：成功 %d / %d 题" % (_ok, min(len(qs), len(els))))
    fmap = _page_font_map(target, auth) if _DECODE_FONT else {}
    for q in qs:
        if fmap and not q.get("ocr_done"):
            q["raw_stem"] = q.get("stem") or ""
            q["stem"] = "".join(fmap.get(ord(c), c) for c in (q.get("stem") or ""))
            for o in q.get("opts") or []:
                o["raw_text"] = o.get("text") or ""
                o["text"] = "".join(fmap.get(ord(c), c) for c in (o.get("text") or ""))
    for q in ():
        q["raw_stem"] = q.get("stem") or ""
        q["stem"] = fontmap.decode(q.get("stem") or "")
        for o in q.get("opts") or []:
            o["raw_text"] = o.get("text") or ""
            o["text"] = fontmap.decode(o.get("text") or "")
    bad = []
    for q in qs:
        bad.extend(fontmap.unknown_chars(q.get("stem") or ""))
    if bad:
        fontmap.note_unmapped(bad)
    if not qs:
        log("页面里没扫到题目（可能还没加载完）", "WARN")
        return {"ok": False, "reason": "no-question"}
    return _answer_and_submit(target, auth, course, qs, cfg)


def do_work(page, auth, course, work_url: str, cfg) -> dict:
    page.goto(work_url, wait_until="domcontentloaded")
    time.sleep(2.0)
    qs = page.evaluate(JS_SCAN)
    if not qs:
        log("未识别到题目（可能是阅读/讨论型任务点）", "WARN")
        return {"ok": False, "reason": "no-question"}
    return _answer_and_submit(page, auth, course, qs, cfg)


def _clean_reply(reply):
    head = (reply or "").strip()
    for cut in ("个人简介", "内容由 AI", "以上由 AI", "AI 生成", "重新生成", "复制", "分享"):
        k = head.find(cut)
        if k > 0:
            head = head[:k]
    return head[:400]


def _ask_web(q, cfg):
    """单题兜底：让网页 AI 答一题，返回选项值列表。"""
    from . import webbrain
    opts = q.get("opts") or []
    lines = ["题目类型：%s" % (q.get("typetxt") or ""), "题干：%s" % (q.get("stem") or "")]
    for o in opts:
        lines.append("%s. %s" % (o.get("v"), o.get("text")))
    if "判断" in (q.get("typetxt") or ""):
        lines.append("只回答一个词：对 或 错。不要解释。")
    else:
        lines.append("只回答选项字母（多选连写，如 ABD）。不要解释。")
    reply = webbrain.ask_pipe(chr(10).join(lines), cfg)
    if reply is None:
        return None
    if not reply:
        return []
    head = _clean_reply(reply)
    up = head.upper()
    if "判断" in (q.get("typetxt") or ""):
        if ("对" in head) or ("正确" in head) or ("TRUE" in up):
            return ["true"]
        if ("错" in head) or ("错误" in head) or ("FALSE" in up):
            return ["false"]
        return []
    import re as _re
    m = _re.search(r"答案[^A-Z]{0,6}([A-D]{1,4})", up)
    letters = m.group(1) if m else "".join(c for c in up if c in "ABCD")[:4]
    valid = {o.get("v") for o in opts}
    return [c for c in letters if c in valid]


def _ask_web_batch(items, cfg):
    """一次问完所有没答案的题，只启一次浏览器。返回 {序号: [选项值]}；没登录返回 None。"""
    from . import webbrain
    import re as _re
    lines = ["下面是一份测验，请逐题给出答案。"]
    for n, q in items:
        lines.append("")
        lines.append("第%d题（%s）：%s" % (n, q.get("typetxt") or "", q.get("stem") or ""))
        for o in q.get("opts") or []:
            lines.append("  %s. %s" % (o.get("v"), o.get("text")))
    lines.append("")
    lines.append("只输出答案，每题一行，格式“题号.答案”，例如：")
    lines.append("1.A")
    lines.append("2.B")
    lines.append("3.ACD")
    lines.append("判断题写 对 或 错。多选题连写字母。不要任何解释。")
    reply = webbrain.ask_pipe(chr(10).join(lines), cfg)
    if reply is None:
        return None
    if not reply:
        return {}
    head = _clean_reply(reply)
    got = {}
    for m in _re.finditer(r"(?:第\s*)?(\d+)\s*题?\s*[.、:：)）]\s*([A-Da-d对错]{1,6})", head):
        n = int(m.group(1))
        v = m.group(2)
        if v in ("对", "错"):
            got[n] = ["true"] if v == "对" else ["false"]
        else:
            got[n] = [c.upper() for c in v]
    # 兜底：有的回答写成“第1题 A”“1 A”“答案A”，没有标点
    for n, _q in items:
        if n in got:
            continue
        m = _re.search(r"(?:第\s*)?%d\s*题?[^A-Da-d对错]{0,8}([A-Da-d]{1,6}|对|错)" % n, head)
        if not m:
            continue
        v = m.group(1)
        if v == "对":
            got[n] = ["true"]
        elif v == "错":
            got[n] = ["false"]
        else:
            got[n] = [c.upper() for c in v]
    return got


def _pick_fast(q, bank, cfg):
    """题库/页面答案/本地模型这些便宜来源。"""
    opts = q.get("opts") or []
    picked, raw = [], bank.get(q["qid"], "")
    if raw and opts:
        up = raw.upper()
        if "判断" in q["typetxt"]:
            picked = [0 if ("对" in raw or "正确" in raw or up.startswith("T") or up.startswith("A")) else 1]
        else:
            picked = [ord(c) - 65 for c in up if "A" <= c <= "Z" and ord(c) - 65 < len(opts)]
    if not picked:
        hit = qbank.get(q)
        if hit:
            vals = [str(x) for x in hit]
            idx = [i for i, o in enumerate(opts) if o["v"] in vals] if opts else []
            if idx:
                picked = idx
                log("   本地题库命中：%s -> %s" % (q.get("qid") or "", ",".join(vals)))
    if not picked and q["right"]:
        t = q["right"]
        picked = [i for i, o in enumerate(opts) if o["text"][:8] and o["text"][:8] in t]
    # 单题 API 调用已去掉：统一走下面的批量接口，省请求也省时间
    return picked, raw


def _answer_and_submit(target, auth, course, qs, cfg) -> dict:
    log("识别 %d 题" % len(qs))
    for _q in qs[:2]:
        log("   题:%s" % ((_q.get("stem") or "")[:60]))
    bank = answers_from_bank(auth, course, [q["qid"] for q in qs if q["qid"]])

    pre, rawmap, need = {}, {}, []
    for i, q in enumerate(qs):
        p, raw = _pick_fast(q, bank, cfg)
        rawmap[i] = raw
        if p:
            pre[i] = p
        elif q.get("opts"):
            need.append(i)   # 有选项但没答案：交给下面的 AI 批处理

    if need:
        items = [(n, qs[i]) for n, i in enumerate(need, 1)]
        got = None
        if (cfg.get("brain") or "api") == "api":
            log("有 %d 题要问 AI（直连接口，一次问完）" % len(need))
            got = llm_batch_api(items, cfg)
            if got is None:
                log("没配 AI 密钥，改用网页版（慢且容易失败）", "WARN")
        if got is None:
            log("有 %d 题要问网页 AI（一次问完）" % len(need))
            got = _ask_web_batch(items, cfg)
        if got is None:
            log("大模型网页还没登录：先点【登录大模型】登录一次，再跑", "WARN")
            got = {}
        for n, i in enumerate(need, 1):
            vals = got.get(n) or []
            idx = [k for k, o in enumerate(qs[i]["opts"]) if o["v"] in vals]
            if idx:
                pre[i] = idx
                qbank.put(qs[i], vals)
                log("   第%d题 -> %s" % (n, ",".join(vals)))
            else:
                log("   第%d题 没拿到答案" % n, "WARN")

    payload, plan, unsure = [], [], []
    for i, q in enumerate(qs):
        opts, picked, raw = q["opts"], pre.get(i, []), rawmap.get(i, "")
        if not picked and opts:
            picked = local_pick(q)
            unsure.append(q.get("qid") or ("#%d" % q.get("qi", 0)))
        if not picked and q["inputs"]:
            payload.append({"name": q["inputs"][0], "texts": [raw or "略"]})
            plan.append((q["qid"], "fill"))
            continue
        if opts and picked:
            idx = [k for k in picked if isinstance(k, int) and 0 <= k < len(opts)]
            if idx:
                payload.append({"name": opts[0]["name"], "indices": idx,
                                "vals": [opts[k]["v"] for k in idx]})
                plan.append((q["qid"], "".join(chr(65 + k) for k in idx)))

    if unsure and not cfg.get("quiz_submit_partial"):
        log("有 %d 题没有可靠答案（%s），本次不提交，留着手动做"
            % (len(unsure), ", ".join(unsure[:5])), "WARN")
        return {"ok": False, "reason": "unsure", "unsure": unsure}

    filled = target.evaluate(JS_FILL, payload)
    log("已填 %d 处 / %d 题" % (filled, len(plan)))
    time.sleep(0.8)
    try:
        state = target.evaluate("""() => [...document.querySelectorAll('.TiMu')].map(q => {
            const ins = [...q.querySelectorAll('input')];
            return ins.filter(i => i.checked).map(i => i.value);
        })""")
        empty = [k + 1 for k, v in enumerate(state) if not v]
        msg = "填选核对：%d/%d 题已选中" % (len(state) - len(empty), len(state))
        if empty:
            msg += "，第 " + ",".join(map(str, empty)) + " 题没选上"
        log(msg, "INFO" if not empty else "WARN")
    except Exception:
        pass

    clicked = target.evaluate(JS_CLICK_SUBMIT)
    if not clicked:
        log("未找到提交按钮", "WARN")
        return {"ok": False, "reason": "no-submit", "questions": len(qs)}
    log("提交：%s" % clicked)
    time.sleep(3.0)
    try:
        target.evaluate("""() => {const b=[...document.querySelectorAll('a,button')].find(x=>/确定|确认|^是$/.test((x.innerText||''))); if(b) b.click();}""")
    except Exception:
        pass
    time.sleep(3.5)
    sc = target.evaluate(JS_SCORE)
    log("结果：score=%s pass=%s" % (sc.get("score"), sc.get("pass")))
    ok = bool(sc.get("pass")) or (sc.get("score") is not None and sc["score"] >= cfg["quiz_min_score"])
    return {"ok": ok, "score": sc.get("score"), "detail": plan}
