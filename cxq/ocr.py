# -*- coding: utf-8 -*-
"""网页截图 + Windows 自带 OCR（Windows.Media.Ocr）。

为什么要截图 OCR：学习通把题目文字塞进了奇怪的字体里，DOM 里取到的是乱码。
但屏幕上渲染出来的是**真字**，截图像素里就是正常中文，OCR 一下直接拿到干净文本。
比之前的字形匹配（94%）准得多，而且不用维护映射表。
"""
import pathlib
import subprocess
import tempfile
import time
from .log import log

def _ps_path() -> pathlib.Path:
    """找 ocr_win.ps1：打包后模块在 PYZ 里，__file__ 可能指向不存在的路径。"""
    import sys
    cands = []
    try:
        cands.append(pathlib.Path(__file__).with_name("ocr_win.ps1"))
    except Exception:
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(pathlib.Path(meipass) / "cxq" / "ocr_win.ps1")
    try:
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        cands.append(exe_dir / "_internal" / "cxq" / "ocr_win.ps1")
        cands.append(exe_dir / "cxq" / "ocr_win.ps1")
    except Exception:
        pass
    for c in cands:
        try:
            if c.exists():
                return c
        except Exception:
            continue
    return cands[0] if cands else pathlib.Path("ocr_win.ps1")

PS = _ps_path()
MIN_CHARS = 6


def _ascii_tmpdir() -> pathlib.Path:
    """OCR 的 WinRT 文件 API 对中文路径支持很差；而且目录必须真的可写"""
    r"""（C:\Users\Public 看着能建目录，但实际写文件会被拒，踩过）"""
    import os as _os
    import tempfile as _tf
    cands = []
    la = _os.environ.get('LOCALAPPDATA')
    if la:
        cands.append(pathlib.Path(la) / 'cxq_ocr')
    cands.append(pathlib.Path('C:/cxq_ocr'))
    cands.append(pathlib.Path(_os.environ.get('SystemDrive', 'C:') + '/cxq_ocr'))
    cands.append(pathlib.Path(_os.environ.get('PUBLIC', 'C:/Users/Public')) / 'cxq_ocr')
    cands.append(pathlib.Path(_tf.gettempdir()) / 'cxq_ocr')
    for d in cands:
        try:
            if not str(d).isascii():
                continue
            d.mkdir(parents=True, exist_ok=True)
            t = d / '_w.tmp'
            t.write_text('1', 'utf-8')
            t.unlink()
            return d
        except Exception:
            continue
    return pathlib.Path(_os.environ.get('LOCALAPPDATA', 'C:/') ) / 'cxq_ocr'


def ocr_bytes(data: bytes) -> str:
    """把图片字节直接交给 PowerShell（base64 走 stdin），全程不落盘。

    这样就不受"能不能在某个目录写文件"的限制了。
    """
    import base64 as _b64
    if not data:
        return ""
    tmpdir = _ascii_tmpdir()
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(PS), str(tmpdir)],
            input=_b64.b64encode(data), capture_output=True, timeout=120)
    except Exception as e:
        log("OCR 调用失败：%s" % str(e)[:100], "WARN")
        return ""
    raw = r.stdout or b""
    for enc in ("utf-8", "gbk"):
        try:
            t = raw.decode(enc).strip()
            if t:
                return "" if t == "NO_ENGINE" else t
        except Exception:
            continue
    err = (r.stderr or b"")[:300].decode("gbk", "replace")
    if err.strip():
        log("OCR 报错：%s" % err.replace(chr(10), " ")[:200], "WARN")
    return ""


def ocr_image(png_path) -> str:
    try:
        return ocr_bytes(pathlib.Path(png_path).read_bytes())
    except Exception as e:
        log("读图失败：%s" % str(e)[:80], "WARN")
        return ""


def ocr_element(el, name="q") -> str:
    """对 Playwright 元素截图（拿字节）并 OCR。"""
    try:
        data = el.screenshot()
    except Exception as e:
        log("题目截图失败：%s" % str(e)[:120], "WARN")
        return ""
    txt = ocr_bytes(data)
    log("OCR[%s] 图 %d 字节，识别 %d 字" % (name, len(data), len(txt)))
    if len(txt) < MIN_CHARS:
        return ""
    out = []
    for ch in txt:
        if ch in (" ", chr(10), chr(13), chr(9)):
            continue
        out.append(ch)
    return "".join(out)
