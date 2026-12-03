# 学习通助手（ChaoxingBot）

一个 Windows 小工具：自动完成超星/学习通课程的**视频任务点**与**章节测验**，
支持多门课程、指定起始节、倍速自动寻优，并自带图文使用教程。

> ⚠️ 仅供个人学习与技术研究。请自行评估使用风险。

---

## 它能做什么

| 能力 | 说明 |
|---|---|
| 跳过已完成 | 以目录页对勾 + 服务端 playTime 双重判定，不重复刷 |
| 倍速刷视频 | 劫持 `playbackRate`，播放器以为 2 倍，实际 8~16 倍 |
| 自动降速 | 检测到进度回退（哪怕 1 秒）自动降 1/4，停在安全档位 |
| 自动答题 | 截图 OCR 取题干 → 直连大模型 API → 自动勾选、提交、验分 |
| 多课程 | 一次列出账号下所有课程，可多选依次跑 |
| 指定起始节 | 从第 N 节开始，前面的不检查 |
| 不瞎猜 | 没有把握的题不提交，避免把分数做低 |

不处理：阅读、讨论、作业、考试（主观题与监考类）。

---

## 快速开始

### 1. 环境

- Windows 10/11，装有 **Microsoft Edge**（程序直接驱动系统 Edge，不额外下载浏览器）
- 系统需有**中文 OCR 语言包**（中文系统默认就有）

### 2. 拿一个免费的 AI 密钥

题目由大模型回答，用智谱 GLM-4-Flash（**免费**）：

1. 打开 <https://open.bigmodel.cn> 注册
2. 控制台 → API 密钥 → 新建
3. **创建那一刻会完整显示一次**，形如 `xxxxxxxx.xxxxxxxx`（中间有个点）
4. 页面之后显示的 `abcd..wxyz` 是打码的，不是密钥

### 3. 运行

```bash
# 源码方式
pip install playwright requests pillow
python -m cxq gui

# 或者直接用打包好的 exe（双击）
ChaoxingBot.exe
```

界面顺序：

```
① 环境检查 → ② 登录（扫码）→ 【设置AI密钥】→ ③ 体检 → ④ 开始跑
```

详细步骤见 [使用教程.txt](使用教程.txt)。

---

## 原理

### 视频：让播放器以为自己只有 2 倍速

```js
const d = Object.getOwnPropertyDescriptor(proto, 'playbackRate');
Object.defineProperty(proto, 'playbackRate', {
  get() { return 2; },               // 播放器读到 2，认为合规
  set(v) { d.set.call(this, real); } // 实际写入 8~16
});
```

心跳里的 `playingTime` 就按真实倍速增长，且 `isdrag=0`（不是拖动）。
倍率过高会被判定成"拖动进度条"并回退，所以程序会盯着回退自动降档。

### 题目：字体混淆靠 OCR 绕过

学习通用自定义字体混淆题干，DOM 里是密文。但**屏幕上渲染的是真字**，
所以截元素图 → Windows.Media.Ocr 识别。为保证纯净与可移植：

- 截图取字节 → base64 → 走 PowerShell **stdin**
- PowerShell 里用 `InMemoryRandomAccessStream` 解码，**全程不落盘**
- 目录强制纯英文（WinRT 对中文路径敏感）
- `device_scale_factor=3` 提升识别率

### 答题：一次问完所有题

```
第1题（单选题）：…… A xxx  B xxx  C xxx  D xxx
第2题（单选题）：……
只输出答案，每题一行：1.A 2.B 3.ACD
```

OpenAI 兼容接口，默认 `https://open.bigmodel.cn/api/paas/v4` + `glm-4-flash`，
换别家只改 `llm_base` / `llm_model` 两个字段。

---

## 目录结构

```
cxq/
  config.py      配置、可写目录探测、TLS 证书、临时目录
  session.py     登录态三态探测、扫码登录
  courses.py     列出账号下所有课程
  tree.py        目录解析、任务点、完成标记（icon_yiwanc）
  runner.py      主流程、单路播放、回退降速、起始节
  video.py       心跳上报、倍速注入
  quiz.py        题目扫描、OCR 取文、批量问答、填选校验
  ocr.py         截图 OCR（纯内存，不落盘）
  gui.py         Tkinter 界面
docs/
  学习通助手-开发对话记录.md   开发全过程与踩坑记录
使用教程.txt                   面向小白的使用说明
```

---

## 配置项（data/config.json）

| 键 | 默认 | 说明 |
|---|---|---|
| `real_rate` | 16 | 实际倍速，GUI 可拖 2~32 |
| `heartbeat` | 3.5 | 心跳间隔（秒） |
| `auto_quiz` | true | 是否自动做章节测验 |
| `auto_exam` | false | 是否动考试（建议保持 false） |
| `headless` | false | 无头模式（部分机器会影响播放） |
| `llm_base` | 智谱 v4 | OpenAI 兼容地址 |
| `llm_model` | glm-4-flash | 模型名 |
| `llm_key` | 空 | 你的密钥，**只存在本地** |

---

## 已知限制

- 学习通**禁止同账号多页面同时播放**，第二个页面会把先开的踢下线 → 程序强制单路
- 首页"已完成任务点 N/262"是缓存聚合值，会滞后，判断以单节数据为准
- 刚看完的视频，目录页对勾可能几分钟后才更新
- 网络异常时会跳过扫码流程、沿用已有登录态继续，但真正断网时无解

---

## 开发记录

完整的需求演变、11 个坑与修法见 [docs/学习通助手-开发对话记录.md](docs/学习通助手-开发对话记录.md)。
