# bili-dl — B 站视频下载器

一个以 Python 标准库请求接口 + ffmpeg 封装为主的 B 站下载器：支持单 P / 多 P / 选集、指定清晰度、仅音频（mp3 / m4a）、弹幕 XML、`info.json` 元数据、断点续传与多 CDN 镜像重试。

> 关键词：B站视频下载、哔哩哔哩视频下载器、BV 号解析、分 P / 清晰度选择、独立扫码登录、本地网页工作台。

**极简设计**：

- 核心只有 `bili_dl.py` 一个文件（约 850 行），只用 Python 标准库请求 B 站接口，合并交给系统 `ffmpeg`。
- 网页工作台 = 单文件 `webdesk.html`（约 7.7 KB，内联 CSS/JS，无框架、无 npm、无构建）+ 约 190 行的 `webdesk.py`（标准库 `http.server`），只监听 `127.0.0.1`。
- 不装任何包也能当游客下载；只有「扫码登录」需要 `qrcode` + `pillow`。不读浏览器 Cookie，不需要浏览器扩展。
- 无 electron、无 docker、无数据库，整个项目约 1500 行 Python。

![工作台截图](docs/screenshots/video-workbench.png)

### 本地工作台

Windows 双击 `工作台.cmd`，或运行 `python webdesk.py`。浏览器会打开仅监听 127.0.0.1 的本机网页。需要 Python 和 PATH 中的 ffmpeg。粘贴链接后点「解析」，选分 P、画质并填写本机保存目录，再下载。想把「下载内容」选成「仅音频」时只需选分 P 和「音频格式」（MP3 / M4A），不用选画质，按钮会变成「下载音频 ↓」。独立扫码，不读取 Edge 登录态，不需要浏览器扩展。旧桌面窗口仍可用 `python workbench.py` 打开。

默认游客可用。要查询自己账号可用的画质，先运行 `python -m pip install -r requirements-login.txt`，然后在工作台点「扫码登录」，用自己的哔哩哔哩 App 确认。工作台不读取浏览器 Cookie。凭据明文保存在当前用户配置目录（Windows 为 `%LOCALAPPDATA%\bili-dl-agent\session.txt`），不是加密保险库，请保护操作系统账户。旧版源码目录里的 `.cookie.txt` 不自动迁移或读取；请重新扫码，发布时不要包含旧文件。「清除本机登录」只删除本机副本，不会撤销服务端会话。

> 面向其他 AI agent 的操作手册见 [AGENT.md](AGENT.md)；可放进 skill 目录的入口见 [SKILL.md](SKILL.md)。

## 为什么不用 yt-dlp

实测本机 yt-dlp（2026.05.25）下载 B 站会直接失败：

```
ERROR: [BiliBili] 1xrnz6gEVD: Unable to download JSON metadata: HTTP Error 412: Precondition Failed
```

原因是 B 站风控拦截了 yt-dlp 使用的 **wbi 签名接口**（`/x/player/wbi/playurl`），换 UA / Referer 无效；`--cookies-from-browser` 也常因浏览器独占 cookie 数据库而失败。

本工具改走**旧版非 wbi 接口** `https://api.bilibili.com/x/player/playurl`：拿到 DASH 流地址后直连 CDN（支持 Range），再用 ffmpeg `-c copy` 无损封装成 mp4（不重编码）。该接口在 2026-10 ~ 2026-12 实测可用；如以后失效，先更新脚本或向维护者反馈。

## 包内容

| 文件 | 说明 |
| --- | --- |
| `bili_dl.py` | 下载器主程序（零第三方依赖） |
| `bili_login.py` | 扫码登录助手，验证通过才写入用户配置目录 |
| `bili-dl.cmd` | Windows 启动包装（等价于 `python bili_dl.py %*`） |
| `README.md` | 本文件，人类可读说明 |
| `AGENT.md` | 给接管 agent 的操作手册：流程、校验、坑与汇报格式 |
| `SKILL.md` | 带 frontmatter 的 skill 入口，可整体拷进 agent 的 skills 目录 |
| `requirements-login.txt` | 仅扫码登录需要的可选依赖 |
| `.gitignore` | 排除登录态、临时文件与下载物 |

**包内不包含**：`.cookie.txt`（登录凭据）、`.tmp/`、`downloads/`（历史下载）。拿到包的人在目标机器上自行登录即可。

## 环境要求

- Python 3.8+（实测 3.10.2，Windows 11）
- ffmpeg 在 PATH 中，或用 `--ffmpeg` 指定完整路径（实测 8.1；ffprobe 一般随 ffmpeg 一起安装，用于校验产物）
- 扫码登录可选：`python -m pip install -r requirements-login.txt`（实测 qrcode 8.2 / Pillow 12.3；不装也能用，`bili_login.py` 会退化打印登录链接）

`bili_dl.py` 本身不需要 `pip install` 任何东西。Linux / macOS 直接用 `python3` 调用即可；`bili-dl.cmd` 仅 Windows 使用。

## 快速开始

以下命令都在本目录（脚本所在目录）执行：

```powershell
# 1. 先看视频信息和全部分P（含标题、时长）
python bili_dl.py --dry-run BV1T6VFzAE1c

# 2. 看某一分P实际可用的清晰度（此步不需要 ffmpeg，也不下载）
python bili_dl.py --list-formats --parts 73 BV1T6VFzAE1c

# 3. 下载（自动选不超过请求档位的最高可用清晰度，默认封装为 mp4）
python -u bili_dl.py -o downloads -q 1080p --parts 73 "https://www.bilibili.com/video/BV1T6VFzAE1c/"

# 4. 需要 1080P 时先登录（生成 .tmp/login_qr.png，手机 B 站 App 扫码确认）
python bili_login.py
```

也可以直接给 BV 号 / av 号 / 整个链接（带 `?p=` 也能识别），或使用 Windows 包装脚本 `.\bili-dl.cmd ...`。

## 常用示例

```powershell
# 下载单个视频（默认 -q best，自动取能拿到的最高清晰度）
python bili_dl.py BV1xx411c7mD

# 指定 1080P（未登录会自动降到 480P 并提示）
python bili_dl.py -q 1080p BV1xx411c7mD

# 用 SESSDATA 临时登录
python bili_dl.py -q 1080p --sessdata "<你的SESSDATA>" BV1xx411c7mD

# 只下第 2 P / 第 51~55 P / 指定若干 P
python bili_dl.py -p 2 BV1xx411c7mD
python bili_dl.py --parts 51-55 BV1xx411c7mD
python bili_dl.py --parts "51-53,60" BV1xx411c7mD

# 多 P 只下第一 P
python bili_dl.py --first BV1xx411c7mD

# 只要音频：mp3（重编码）或 m4a（直接拷贝 AAC，不重编码）
python bili_dl.py --audio BV1xx411c7mD
python bili_dl.py --audio --audio-format m4a BV1xx411c7mD

# 要音频 + 弹幕 XML
python bili_dl.py --audio --danmaku BV1xx411c7mD

# 同时写出 info.json 元数据；用 hevc / av1 编码偏好
python bili_dl.py --write-json --codec hevc BV1xx411c7mD

# 一次下多个视频
python bili_dl.py BV1xx411c7mD BV1yy411c7mE
```

## 参数

| 参数 | 说明 |
| --- | --- |
| `urls` | 视频链接 / BV 号 / av 号 / 数字 aid / b23.tv 短链，可多个 |
| `-o, --outdir` | 输出目录，默认 `./downloads`（相对当前工作目录） |
| `-q, --quality` | `best`(默认) / `8k` / `dolby` / `hdr` / `4k` / `1080p60` / `1080p+` / `1080p` / `720p60` / `720p` / `480p` / `360p` / `240p`，也可直接写 qn 数字（80=1080P，64=720P，32=480P，16=360P） |
| `-p, --part` | 只下第 N P（1 起始，对应页面 P 序号） |
| `--parts` | 按范围/列表选分P，如 `51-55` / `51,53,55` / `51-53,60`（去重保序；与 `-p` 互斥） |
| `--first` | 多 P 只下第一 P |
| `--audio` | 只下音频（只下载音频流，不下载视频流），不封装视频 |
| `--audio-format` | `mp3`（默认，libmp3lame 重编码）/ `m4a`（拷贝 AAC，最快） |
| `--danmaku` | 同时保存弹幕 XML |
| `--codec` | 视频编码偏好：`avc`(默认，兼容性最好) / `hevc` / `av1` / `best`；首选编码不可用时自动退回其他可用编码 |
| `--sessdata` | B 站 SESSDATA（解锁更高清晰度） |
| `--cookie` | 直接给完整 Cookie 串，如 `"SESSDATA=...; bili_jct=..."` |
| `--cookie-file` | Netscape 格式 cookies.txt 路径 |
| `--list-formats` | 只列可用清晰度，不下载（不需要 ffmpeg） |
| `--dry-run` | 只解析视频信息和分P列表，不下载（不需要 ffmpeg） |
| `--overwrite` | 覆盖已存在文件（默认跳过已下载的） |
| `--keep-temp` | 保留 `.bili_tmp` 里的中间 `.m4s` |
| `--write-json` | 同时写 `info.json` 元数据 |
| `--ffmpeg` | ffmpeg 可执行文件路径（默认从 PATH 找 `ffmpeg`） |

## 清晰度与登录

| 清晰度 | qn | 大致门槛 |
| --- | --- | --- |
| 360P | 16 | 游客可 |
| 480P | 32 | 游客可（实测游客最高 480P） |
| 720P | 64 | 需登录 |
| 1080P | 80 | 需登录 |
| 1080P+ / 1080P60 | 112 / 116 | 需登录，多数需大会员 |
| 4K / HDR / 杜比 / 8K | 120 / 125 / 126 / 127 | 通常需大会员 |

**关键事实：登录 ≠ 一定有 1080P。** 实际能下到哪一档由 UP 主上传的源和账号权限共同决定，部分视频源最高只有 720P（实测 `BV1194y1f7vr`、`BV1JA4m1F74b` 均只有 720P 档，源里没有的档位就是没有）。脚本会自动选取“不超过请求档位的最高可用档”，若低于请求会打印：

```
注意: 请求 1080P，实际最高只有 720P
```

未提供 Cookie 时会追加提示 `（未提供 Cookie，B站限制游客最多 480P）`。**不要向用户谎报清晰度**：汇报前以 `--list-formats` 输出和下载日志里的 `清晰度: ...` 行为准。

### 扫码登录（推荐）

```powershell
python bili_login.py                 # 生成 .tmp/login_qr.png 并等待扫码，默认 300 秒
python bili_login.py --timeout 600   # 等更久
python bili_login.py --show          # 只生成二维码链接/图片，不轮询
```

用手机 B 站 App 确认后，命令行和工作台共用同一个用户配置目录。二维码过期后请重新生成。

工作台二维码仅在内存中显示；命令行生成的二维码和链接在用户配置目录的 `.tmp` 下。不要将扫码链接发给在线二维码服务。

### 手动获取 SESSDATA

1. 浏览器登录 bilibili.com
2. F12 → Application（应用）→ Cookies → `https://www.bilibili.com`
3. 找到 `SESSDATA`，只复制它的 Value（不要带 `SESSDATA=` 前缀）
4. `python bili_dl.py --sessdata "<粘贴的值>" -q 1080p BVxxxx`

> 不要外发 SESSDATA，不要在聊天、日志或公共终端中粘贴它。优先使用扫码入口。

## 输出结构

单 P：

```
downloads/
└── 视频标题(安全化).mp4
```

多 P（只要视频总 P 数 > 1，即使本次只选了一 P，也放在同名子目录下）：

```
downloads/
└── 视频标题/
    ├── 03 分P标题.mp4
    ├── 04 分P标题.mp4
    └── .bili_tmp/          # 中间 .m4s，完成后自动删除
```

- 分P文件名前缀是 **P 序号零填充两位**（如 `03`、`11`）+ 分P标题；标题过长截断到 90 字符，非法字符替换为 `_`。
- 音频模式输出 `视频标题.mp3` / `.m4a`；`--danmaku` 额外输出 `视频标题.danmaku.xml`（多 P 时在子目录内、按分P命名）。
- `--write-json` 输出 `<同名>.info.json`，字段：`bvid, cid, title, part, page, uploader, quality, created`（`quality` 为实际拿到的 qn，`page` 为真实 P 序号）。
- 单 P 且给了标题时直接以标题命名，不带 P 前缀。

## 断点续传与重复下载

- 下载中断后 `.bili_tmp/*.m4s.part` 会保留；重新执行**同一命令**会用 HTTP Range 续传。
- 已合成目标文件再次运行会跳过（打印 `已存在，跳过`）；要重下加 `--overwrite`。
- 视频与音频都完成后才由 ffmpeg 合并；ffmpeg 先写 `*.tmp.mp4` / `*.tmp.mp3` / `*.tmp.m4a` 临时输出，成功后才原子改名成最终文件，失败会清掉临时输出，不会留下半成品 `.mp4` 被下次误判“已存在”。
- CDN 镜像失败会自动换备用地址重试（最多 4 次，单文件）；接口请求对 412/429/503 退避重试 3 次。
- 同一分P的临时文件固定命名 `{bvid}-{cid}.video.m4s` / `.audio.m4s`，不同分P互不干扰；但**不要并发跑同一视频的同一 P**。

## 常见问题

- **HTTP 412 / 请求被拦截**：脚本已带浏览器 UA + Referer 并对 412/429/503 退避重试；若接口长期 412，可能是 B 站改了风控，稍后重试或更新脚本。本工具单线程，不存在并发过高问题。
- **`注意: 请求 1080P，实际最高只有 480P（未提供 Cookie...）`**：没登录，看“清晰度与登录”一节登录。
- **`没有 DASH 流`**：番剧 / 付费内容 / 部分课程需要登录 Cookie 或大会员；脚本会报 `[失败]` 并返回码 1。
- **`[错误] 找不到 ffmpeg...`**：装 ffmpeg 并加入 PATH，或 `--ffmpeg "D:\ffmpeg\bin\ffmpeg.exe"`；`--dry-run` / `--list-formats` 不需要 ffmpeg。
- **弹幕乱码 / 空**：B 站弹幕接口返回 raw deflate，脚本已手动解压；视频本身无弹幕时 `fetch_danmaku` 失败，仅打印“获取失败（已跳过）”，不算致命错误。
- **PowerShell 中文乱码**：脚本内部把 stdout 设成 UTF-8；若仍乱码，先 `chcp 65001`，或设 `$env:PYTHONIOENCODING='utf-8'`。
- **长视频很久没动静**：进度行每约 2 秒刷新一次（重定向时）；用 `.part` 文件大小／日志尾行判断，不要重复启动第二个进程。

## 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 全部成功 |
| 1 | 有部分视频失败（其余已完成，可重跑续传） |
| 2 | 参数 / 环境错误（如找不到 ffmpeg） |
| 130 | 用户 Ctrl+C 中断（`.part` 保留可续传） |

## 给其他 Agent 使用

直接把整个目录拷给另一个 agent，或者把 `SKILL.md` 放进其 skills 目录。核心要求（完整版见 `AGENT.md`）：

1. 先 `--dry-run` 列出全部分P，把用户说的章节/课时/序号对应到真实 P 序号（例如“课时11”=P11；“9-5”=P73），不要凭 URL 里的 `p=` 猜。
2. `--list-formats` 查真实清晰度档位；用户要 1080P 而源没有时如实说明，并给能拿到的最高档。
3. 1080P 通常要登录：先看终端有没有 `已登录:`；没有才 `bili_login.py`（需要用户扫码）。**不要**去读浏览器 Cookie 数据库。
4. 下载用 `-o downloads -q <画质> --parts <范围>`，大文件放后台跑并观察日志/文件增长。
5. 完成后用 `ffprobe` 校验分辨率、编码、时长、大小，并确认没有残留 `.part` / `.m4s`。
6. 汇报绝对路径、标题、P 号与分P名、清晰度、编码、时长、大小。

## 实测记录（本机 2026-10 ~ 2026-12）

- 游客：仅 360P/480P。
- 登录普通账号（无大会员）：可拿 1080P(qn=80)；实测 5 P 教学视频 1080P h264+aac 共 0.75GB；2 小时 21 分影片 1080P 1.3GB 级别。
- 部分视频源最高 720P：脚本自动降级并提示。
- 扫码登录依赖 `qrcode`（清华镜像可装），生成图约 1400 字节 PNG。
- 环境：Windows 11，Python 3.10.2，ffmpeg 8.1；`yt-dlp` 旧版会被 412 拦截（仅在首次排查时遇到，本工具已绕开）。

## 提醒

本工具只做下载，不做去水印或转码（音频 mp3 例外）。请仅用于个人学习、研究或已获授权的内容，尊重 UP 主与版权方；不要用登录态做批量抓取或分发作商业用途。
