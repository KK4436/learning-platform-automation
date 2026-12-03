# -*- coding: utf-8 -*-
"""全局常量 + 路径 + 安全写盘。

血泪教训：%APPDATA% 下的文件在某些机器上会被拦成 PermissionError。
如果保存配置抛异常而没被兜住，按钮回调就会"点什么都没反应"。
所以这里所有写盘都走 safe_write：写不进去就换个目录，再不行就放弃，
绝不让"存配置"这种小事把整个界面卡死。
"""
import os, json, pathlib, sys, tempfile

APP_NAME = "ChaoxingCourseBot"
VERSION = "1.3.0"


def _writable(d: pathlib.Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        t = d / "_w.ok"
        t.write_text("1", "utf-8")
        t.unlink()
        return True
    except Exception:
        return False


def _pick_base() -> pathlib.Path:
    cands = []
    appdata = os.getenv("APPDATA")
    if appdata:
        cands.append(pathlib.Path(appdata) / APP_NAME)
    # 便携模式：exe 同目录
    try:
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        cands.append(exe_dir / "data")
    except Exception:
        pass
    try:
        cands.append(pathlib.Path.home() / APP_NAME)
    except Exception:
        pass
    cands.append(pathlib.Path(tempfile.gettempdir()) / APP_NAME)
    for d in cands:
        if _writable(d):
            return d
    return cands[0]


BASE = _pick_base()


def _temp_ok(d) -> bool:
    try:
        p = pathlib.Path(d)
        p.mkdir(parents=True, exist_ok=True)
        t = p / "_t.ok"
        t.write_text("1", "utf-8")
        t.unlink()
        return True
    except Exception:
        return False


def ensure_temp() -> str:
    """Playwright / Edge 都要在 TEMP 下建临时目录。

    有些机器（装了安全软件、或策略收紧）会拒绝对
    LOCALAPPDATA 下的 Temp 做写操作，表现为：
        EPERM: operation not permitted, mkdtemp '...playwright-artifacts-xxx'
    这时跟"Edge 有没有装"完全无关，纯粹是临时目录写不进去。
    对策：把 TEMP/TMP/TMPDIR 指到我们能写的地方（程序旁边的 data\tmp）。
    """
    cur = os.environ.get("TEMP") or tempfile.gettempdir()
    if cur and _temp_ok(cur):
        return cur
    fallback = BASE / "tmp"
    if _temp_ok(fallback):
        os.environ["TEMP"] = str(fallback)
        os.environ["TMP"] = str(fallback)
        os.environ["TMPDIR"] = str(fallback)
        tempfile.tempdir = str(fallback)
        return str(fallback)
    return cur


TEMP_DIR = ensure_temp()

COOKIE_FILE = BASE / "cookies.json"
STATE_FILE = BASE / "state.json"
LOG_FILE = BASE / "run.log"
CFG_FILE = BASE / "config.json"

PASSPORT = "https://passport2.chaoxing.com"
MOOC1 = "https://mooc1.chaoxing.com"
MOOC2 = "https://mooc2-ans.chaoxing.com"
VIDEO_MF = "https://mooc1.chaoxing.com/multimedia/log/a"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0")

DEFAULT_CFG = {
    "speed": 2.0, "rate": 1.5, "rate_max": 2.5, "heartbeat": 3.5,
    "mute": True, "auto_quiz": True, "auto_exam": False,
    "use_api_video": False,   # 直刷心跳：2026 版会被 403，默认关
    "parallel": 1,            # 同时开几个标签页跑不同小节
    "real_rate": 16,
    "decode_font": True,
    "ocr": True,               # 截图 + 系统 OCR 取题目文字（比字形匹配准）
    "brain": "api",
    "llm_base": "https://open.bigmodel.cn/api/paas/v4",
    "llm_key": "",
    "llm_model": "glm-4-flash",          # off | web（网页版大模型，无需 API key）
    "brain_url": "https://www.doubao.com/chat/",
    "brain_timeout": 150,     # 题目字体还原（映射按页随机，默认关）          # 媒体真实倍速（对播放器谎报 2）。实测 8/16 倍都被服务端记满
    "quiz_min_score": 100, "concurrency": 1, "headless": False, "jitter": 0.35,
}


def safe_write(path: pathlib.Path, text: str) -> bool:
    """写盘永远不抛异常。写不进去返回 False。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
        return True
    except Exception:
        pass
    # 退路：写到同名 .bak 再试着替换
    try:
        alt = path.with_suffix(path.suffix + ".alt")
        alt.write_text(text, "utf-8")
        return False
    except Exception:
        return False


def read_text(path: pathlib.Path, default: str = "") -> str:
    try:
        return path.read_text("utf-8")
    except Exception:
        return default


def load_cfg() -> dict:
    cfg = dict(DEFAULT_CFG)
    raw = read_text(CFG_FILE)
    if raw:
        try:
            cfg.update(json.loads(raw))
        except Exception:
            pass
    return cfg


def save_cfg(cfg: dict) -> bool:
    return safe_write(CFG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))

def setup_tls():
    """把 certifi 的 cacert.pem 指给 requests/ssl，避免打包后找不到证书。"""
    import os
    try:
        import certifi
        caf = certifi.where()
        if caf and os.path.exists(caf):
            os.environ.setdefault("REQUESTS_CA_BUNDLE", caf)
            os.environ.setdefault("SSL_CERT_FILE", caf)
            os.environ.setdefault("CURL_CA_BUNDLE", caf)
    except Exception:
        pass

