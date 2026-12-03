# -*- coding: utf-8 -*-
"""学习通题目字体（font-cxsecret）还原表。

做法：把页面 CSS 里内嵌的 base64 TTF 抠出来，用 Pillow 把 35 个字形渲染成图，
肉眼认字建表；实测两次独立加载字体与密文完全一致（映射是静态的，不是每次随机）。

字体的 cmap 是"密文码点 -> 字形"，字形名字里没有真字信息，所以只能靠渲染认读。
以后遇到新的密文字符，程序会把它记到 data/unmapped.txt 里，补表即可。
"""
import pathlib

MAP = {
    0x5416: "梁", 0x542A: "岛", 0x5430: "年", 0x5432: "以", 0x5437: "宝",
    0x543A: "乌", 0x543D: "海", 0x5441: "努", 0x5443: "子", 0x5444: "黑",
    0x5445: "湾", 0x5447: "弃", 0x5449: "侵", 0x544B: "家", 0x544C: "社",
    0x544E: "中", 0x544F: "废", 0x545A: "林", 0x545D: "泽", 0x545E: "宁",
    0x545F: "地", 0x5460: "清", 0x5461: "了", 0x5463: "平", 0x5464: "土",
    0x54BC: "日", 0x5504: "成", 0x55DA: "东", 0x5638: "全", 0x56C8: "宣",
    0x5994: "力", 0x59A0: "屿", 0x6C65: "联", 0x6FF8: "大", 0x8FE1: "我",
}

# 常见但不该出现在正文里的"可疑"生僻字，用来发现漏映射
_RARE_HINT = set("߹咶咺咲咷咺哔哔")


def decode(text: str) -> str:
    if not text:
        return text
    out = []
    miss = []
    for ch in text:
        rep = MAP.get(ord(ch))
        if rep:
            out.append(rep)
        else:
            out.append(ch)
    return "".join(out)


def unknown_chars(text: str):
    """返回文本里仍然"不像正常中文"的字符（用来补表）。"""
    bad = []
    for ch in set(text or ""):
        cp = ord(ch)
        if cp in MAP:
            continue
        # 常用汉字区间之外、又不是标点/字母/数字的，视为可疑
        if 0x4E00 <= cp <= 0x9FFF:
            if ch not in "的一是在不了有和人这中大为上个国我以要他时来用们":
                bad.append(ch)
    return bad


def note_unmapped(chars, path=None):
    if not chars:
        return
    try:
        from .config import BASE
        p = pathlib.Path(path or (BASE / "unmapped.txt"))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write("".join(sorted(chars)) + "\n")
    except Exception:
        pass
