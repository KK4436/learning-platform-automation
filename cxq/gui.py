# -*- coding: utf-8 -*-
"""图形界面（tkinter）。

三条硬规则，都是为了"点了没反应"这种最难查的故障：
  1. 任何回调抛异常，必须把 traceback 打到黑框里，不许静默；
  2. 任何可能卡住的操作（起浏览器、连网）都有超时，不许把 busy 卡死；
  3. 提供"解除卡住"按钮，busy 卡住了能一键恢复。
"""
import os, threading, queue, sys, traceback, time
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from .config import VERSION, load_cfg, save_cfg, BASE
from .trace import trace as _trace
from . import main as cli

WATCHDOG_SEC = 90      # 多久没输出就提示"还在跑"


class App(tk.Tk):
    def __init__(self):
        _trace("App.__init__ start")
        super().__init__()
        _trace("Tk root created")
        self.title(f"学习通助手 v{VERSION}")
        self.geometry("1000x760")
        try:
            self.lift()
            self.attributes("-topmost", True)
            self.after(800, lambda: self.attributes("-topmost", False))
            self.focus_force()
        except Exception:
            pass
        self.q = queue.Queue()
        self.busy = False
        self.last_out = time.time()
        cfg = load_cfg()

        top = ttk.Frame(self, padding=8); top.pack(fill="x")
        ttk.Label(top, text="课程网址").pack(side="left")
        self.url = tk.StringVar()
        ttk.Entry(top, textvariable=self.url).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="粘贴", command=lambda: self._safe_call(self.paste)).pack(side="left")

        hint = ttk.Label(self, foreground="#666", padding=(10, 0),
                         text="第一次用：① 环境检查 → ② 登录（扫码）→ 【设置AI密钥】→ ③ 体检 → ④ 开始跑"
                              "    ｜     不知道网址：点【选择课程】直接选，不用复制链接")
        hint.pack(fill="x")

        btn = ttk.Frame(self, padding=(8, 0)); btn.pack(fill="x")
        self.b_check = ttk.Button(btn, text="① 环境检查", command=lambda: self._safe_call(self.start, "selftest"))
        self.b_check.pack(side="left")
        self.b_login = ttk.Button(btn, text="② 登录（扫码）", command=lambda: self._safe_call(self.start, "login"))
        self.b_login.pack(side="left", padx=4)
        self.b_probe = ttk.Button(btn, text="③ 体检", command=lambda: self._safe_call(self.start, "probe"))
        self.b_probe.pack(side="left")
        self.b_run = ttk.Button(btn, text="④ 开始跑", command=lambda: self._safe_call(self.start, "run"))
        self.b_run.pack(side="left", padx=4)
        ttk.Button(btn, text="只刷视频", command=lambda: self._safe_call(self.start, "video")).pack(side="left")
        ttk.Button(btn, text="选择课程", command=lambda: self._safe_call(self.pick_courses)).pack(side="left", padx=4)
        ttk.Button(btn, text="设置AI密钥", command=lambda: self._safe_call(self.set_key)).pack(side="left", padx=4)
        ttk.Button(btn, text="解除卡住", command=lambda: self._safe_call(self.reset)).pack(side="left", padx=8)
        ttk.Button(btn, text="打开数据目录", command=lambda: self._safe_call(self.open_dir)).pack(side="right")

        opt = ttk.LabelFrame(self, text="参数（不懂就别动）", padding=6); opt.pack(fill="x", padx=8, pady=4)
        self.v_speed = tk.DoubleVar(value=cfg["speed"]); self.v_rate = tk.DoubleVar(value=cfg["rate"])
        self.v_hb = tk.DoubleVar(value=cfg["heartbeat"]); self.v_quiz = tk.BooleanVar(value=cfg["auto_quiz"])
        self.v_exam = tk.BooleanVar(value=cfg["auto_exam"]); self.v_head = tk.BooleanVar(value=cfg["headless"])
        for lab, var, lo, hi in [("播放倍速", self.v_speed, 1, 2), ("心跳间隔", self.v_hb, 1, 10)]:
            ttk.Label(opt, text=lab).pack(side="left")
            ttk.Scale(opt, from_=lo, to=hi, variable=var, orient="horizontal", length=90).pack(side="left", padx=3)
        # 实际倍速：真正决定刷多快；遇到进度回退程序会自动往下调
        ttk.Label(opt, text="实际倍速").pack(side="left", padx=(8, 0))
        self.v_real = tk.DoubleVar(value=float(cfg.get("real_rate") or 16))
        self.lb_real = ttk.Label(opt, text="16x", width=4)
        ttk.Scale(opt, from_=2, to=32, variable=self.v_real, orient="horizontal", length=130,
                  command=lambda _v: self.lb_real.config(text="%dx" % int(float(self.v_real.get())))).pack(side="left", padx=3)
        self.lb_real.pack(side="left")
        ttk.Checkbutton(opt, text="自动测验", variable=self.v_quiz).pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="自动考试", variable=self.v_exam).pack(side="left")
        ttk.Checkbutton(opt, text="无头", variable=self.v_head).pack(side="left", padx=6)
        ttk.Label(opt, text="从第几节开始").pack(side="left", padx=(10, 2))
        self.v_start = tk.IntVar(value=0)
        ttk.Spinbox(opt, from_=0, to=999, width=5, textvariable=self.v_start).pack(side="left")

        self.txt = scrolledtext.ScrolledText(self, height=24, bg="#101418", fg="#c8e1ff",
                                             insertbackground="#c8e1ff", font=("Consolas", 9))
        self.txt.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.status = tk.StringVar(value="就绪。顺序：① 环境检查 → ② 登录 → ③ 体检 → ④ 开始跑")
        ttk.Label(self, textvariable=self.status, padding=(10, 2), foreground="#555").pack(fill="x")
        _trace("widgets done")
        self.after(120, self.pump)

        if os.environ.get("CXQ_AUTOCLICK") == "1":
            self.after(1200, lambda: self._safe_call(self.start, "selftest"))
            self.after(20000, self._debug_dump)

    # ---------- 小工具 ----------
    def _enable(self):
        for b in (self.b_check, self.b_login, self.b_probe, self.b_run):
            try:
                b.state(["!disabled"])
            except Exception:
                pass

    def _disable(self):
        for b in (self.b_check, self.b_login, self.b_probe, self.b_run):
            try:
                b.state(["disabled"])
            except Exception:
                pass

    def _safe_call(self, fn, *a, **kw):
        """所有按钮都从这里进：异常绝不静默，一定写到黑框里。"""
        try:
            return fn(*a, **kw)
        except Exception:
            tb = traceback.format_exc()
            try:
                self.write("[界面错误] 这一步失败了，原因如下：")
                for line in tb.splitlines()[-14:]:
                    self.write(line)
                self.status.set("出错了，看黑框里的 [界面错误]")
            except Exception:
                pass
            try:
                messagebox.showerror("出错", tb[-700:])
            except Exception:
                pass
            self.busy = False
            try:
                self._enable()
            except Exception:
                pass

    def _debug_dump(self):
        try:
            p = os.path.join(os.environ.get("TEMP") or ".", "cxq_autoclick.txt")
            with open(p, "w", encoding="utf-8") as f:
                f.write(f"busy={self.busy}\n")
                f.write(f"stdout_type={type(sys.stdout).__name__}\n")
                f.write(f"qsize={self.q.qsize()}\n")
                f.write(f"txt_lines={len(self.txt.get('1.0','end').splitlines())}\n")
                f.write("----" + chr(10))
                f.write(self.txt.get("1.0", "end"))
            _trace("debug dumped")
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    # ---------- 动作 ----------
    def paste(self):
        try:
            self.url.set(self.clipboard_get().strip())
        except Exception:
            pass

    def open_dir(self):
        try:
            os.startfile(str(BASE))
        except Exception:
            messagebox.showinfo("数据目录", str(BASE))

    def save(self):
        """存参数。存不进去只提示一次，绝不阻断按钮。"""
        try:
            c = load_cfg()
            c.update({"speed": round(self.v_speed.get(), 2), "rate": round(self.v_rate.get(), 2),
                      "heartbeat": round(self.v_hb.get(), 2), "auto_quiz": self.v_quiz.get(),
                      "auto_exam": self.v_exam.get(), "headless": self.v_head.get(),
                      "real_rate": round(float(self.v_real.get()), 1)})
            if not save_cfg(c) and not getattr(self, "_cfg_warned", False):
                self._cfg_warned = True
                self.write("[提示] 参数存不进磁盘（不影响使用），程序会用内存里的设置继续。")
        except Exception as e:
            self.write(f"[提示] 保存参数时出错：{e}（已忽略，继续执行）")

    def set_key(self):
        """填 AI 接口密钥（OpenAI 兼容），写进 config.json。"""
        import json as _json
        from tkinter import simpledialog
        from .config import BASE as _BASE, load_cfg, safe_write
        cur = load_cfg()
        msg = ('把 API 密钥粘进来（智谱 GLM-4-Flash 免费，注册即送）' + chr(10) * 2
               + '当前接口：' + (cur.get('llm_base') or '') + chr(10)
               + '当前模型：' + (cur.get('llm_model') or ''))
        key = simpledialog.askstring('设置 AI 密钥', msg, parent=self)
        if not key:
            return
        k = key.strip()
        if '.' not in k or len(k) < 40:
            self.write('[设置] 注意：这个密钥只有 %d 位、%s点号。'
                       % (len(k), '没有' if '.' not in k else '有'))
            self.write('[设置] 智谱的完整密钥形如 一串.一串（约 50 位）；'
                       '页面上显示 f217..Fg1S 这种是打码的，要点复制按钮整串拷')
        cfg = load_cfg()
        cfg['llm_key'] = k
        cfg['brain'] = 'api'
        safe_write(_BASE / 'config.json', _json.dumps(cfg, ensure_ascii=False, indent=2))
        self.write('[设置] 密钥已保存（%s…，共 %d 位）' % (key.strip()[:4], len(key.strip())))
        self.write('[设置] 现在点【④ 开始跑】即可，答题走直连接口，不再依赖网页')

    def start_course(self, c):
        self.url.set(c.get("url") or "")
        self.start("run")

    def pick_courses(self):
        """弹出课程列表，可多选；选中后依次刷。"""
        from .courses import list_courses
        from .session import Auth
        from .config import load_cfg
        a = Auth(load_cfg())
        if not a.alive():
            messagebox.showinfo("提示", "还没登录：先点【② 登录（扫码）】，用手机学习通扫码。")
            return
        self.status.set("正在读取课程列表…")
        self.update_idletasks()
        try:
            cs = list_courses(a)
        except Exception as e:
            messagebox.showerror("出错", "读课程列表失败：%s" % e)
            self.status.set("就绪")
            return
        self.status.set("就绪")
        if not cs:
            messagebox.showinfo("提示", "没读到课程。可能登录过期，重新扫码试试。")
            return
        self.write("[课程] 账号下共 %d 门：" % len(cs))
        for i, c in enumerate(cs, 1):
            self.write("   %2d) %s" % (i, c["name"]))

        win = tk.Toplevel(self)
        win.title("选择要刷的课程（可按住 Ctrl 多选）")
        win.geometry("620x360")
        lb = tk.Listbox(win, selectmode="extended", font=("Microsoft YaHei", 10))
        for c in cs:
            lb.insert("end", c["name"])
        lb.pack(fill="both", expand=True, padx=8, pady=8)

        def fill_one():
            sel = lb.curselection()
            if not sel:
                return
            c = cs[sel[0]]
            self.url.set(c["url"])
            self.write("[课程] 已填入：%s" % c["name"])
            win.destroy()

        def run_many():
            sel = lb.curselection()
            if not sel:
                return
            self.task_queue = [cs[i] for i in sel]
            win.destroy()
            first = self.task_queue.pop(0)
            self.write("[课程] 依次跑 %d 门，第一门：%s" % (len(sel), first["name"]))
            self.start_course(first)

        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(bar, text="只填入网址", command=fill_one).pack(side="left")
        ttk.Button(bar, text="依次刷选中的课", command=run_many).pack(side="left", padx=8)
        ttk.Button(bar, text="取消", command=win.destroy).pack(side="right")

    def reset(self):
        self.busy = False
        self._enable()
        self.status.set("已解除卡住，按钮恢复")
        self.write("[界面] 已手动解除卡住状态。若上一次任务还在后台跑，可以无视它。")

    def write(self, s):
        self.txt.insert("end", s + "\n")
        self.txt.see("end")
        self.last_out = time.time()

    def start(self, mode):
        if self.busy:
            self.write("[界面] 上一个任务还在跑。如果它已经卡住，点【解除卡住】。")
            self.status.set("有任务在跑中…")
            return
        self.save()
        url = self.url.get().strip()
        if mode in ("probe", "run", "video") and not url:
            messagebox.showinfo("提示", "先把课程网址粘贴到上面那一行")
            return
        self.busy = True
        self.last_out = time.time()
        self._disable()
        self.status.set(f"正在执行：{mode} …")
        self.write(f"[界面] 开始 {mode}")
        threading.Thread(target=self.worker, args=(mode, url), daemon=True).start()

    def worker(self, mode, url):
        import io

        class Tee(io.TextIOBase):
            def __init__(self, q):
                self.q = q

            def write(self, s):
                if s and s.strip():
                    self.q.put(s.rstrip())
                return len(s or "")

            def flush(self):
                pass

        old = sys.stdout
        sys.stdout = Tee(self.q)
        _trace(f"worker enter {mode} old_stdout={type(old).__name__}")
        try:
            _st = str(int(self.v_start.get() or 0))
            argmap = {"selftest": ["selftest"], "login": ["login"], "probe": ["probe", url],
                      "video": ["run", url, "--video-only", "--start", _st],
                      "run": ["run", url, "--start", _st], "brainlogin": ["brainlogin"]}
            rc = cli.main(argmap[mode])
            # 登录成功后如果已经粘了网址，自动接着体检，省得用户再点一次
            if mode == "login" and rc == 0 and url:
                self.q.put("[界面] 登录成功，自动接着体检…")
                cli.main(["probe", url])
        except SystemExit:
            pass
        except BaseException:
            self.q.put("[界面错误] 任务内部异常：")
            for line in traceback.format_exc().splitlines()[-12:]:
                self.q.put(line)
        finally:
            _trace("worker exit")
            sys.stdout = old
            self.q.put("__DONE__")

    def pump(self):
        try:
            while True:
                line = self.q.get_nowait()
                if line == "__DONE__":
                    _trace("pump got __DONE__")
                    self.busy = False
                    self._enable()
                    self.status.set("就绪")
                    self.write("[完成] 任务结束")
                    _q = getattr(self, "task_queue", None)
                    if _q:
                        nxt = _q.pop(0)
                        self.write("[界面] 接着跑下一门：%s" % nxt.get("name", ""))
                        self.after(400, lambda c=nxt: self.start_course(c))
                else:
                    self.write(line)
        except queue.Empty:
            pass
        if self.busy and time.time() - self.last_out > WATCHDOG_SEC:
            self.status.set(f"已 {int(time.time()-self.last_out)} 秒没有新输出，可能卡在浏览器启动；可点【解除卡住】")
        self.after(150, self.pump)


def run_gui():
    _trace("run_gui enter")
    app = App()
    _trace("run_gui before mainloop")
    app.mainloop()
    _trace("run_gui end")
