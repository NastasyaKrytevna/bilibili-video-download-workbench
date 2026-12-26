# AGENT.md — 给接管 Agent 的操作手册

当前桌面版请以 README 的「本地工作台」为准。下文的旧版 `.cookie.txt` 与 `.tmp` 路径为历史记录：不读取源码目录的凭据；Windows 会话文件现在是 `%LOCALAPPDATA%\bili-dl-agent\session.txt`，命令行二维码在该用户目录的 `.tmp` 中。游客可用画质请实际查询，不要按固定上限推断。

本目录是自包含的 B 站视频下载工具包 **bili-dl**。主程序 `bili_dl.py` 只依赖 Python 标准库、ffmpeg（以及校验用的 ffprobe），另有 `bili_login.py` 负责扫码登录。你（接管的 agent）按下面的流程做即可，不需要回忆别的上下文。

所有命令默认**先切到本目录**（`bili_dl.py` 所在目录）：

```powershell
# PowerShell 示例；目标机路径不同就改成实际路径
Set-Location "<本包所在目录>"
```

## 0. 预检（每次接管先做一次）

```powershell
python --version                          # 需 3.8+（实测 3.10.2）
python bili_dl.py --help | Select-Object -First 5   # 确认脚本能跑
Get-Command ffmpeg, ffprobe -ErrorAction SilentlyContinue | Select-Object Name, Source
```

- 没有 `ffmpeg`：下载前会报 `[错误] 找不到 ffmpeg...`（退出码 2）。让用户安装 ffmpeg 并加入 PATH，或传 `--ffmpeg "<完整路径>"`；`ffprobe` 用于第 5 步校验，通常和 ffmpeg 同目录。
- `--dry-run`、`--list-formats` 不需要 ffmpeg，可以先跑。
- `bili_login.py` 额外需要 `qrcode` + Pillow；没装时仍能运行（只是会打印链接而不是生成 PNG）。安装：`python -m pip install -r requirements-login.txt`。
- 检查登录态最简单的办法：任何一次 `python bili_dl.py --dry-run <BV>` 的**第一行**会打印 `已登录: <用户名>` 或 `未登录（最高 480P）`。本包默认为未登录，**不包含任何 `.cookie.txt`**。

## 1. 标准工作流

### 第 1 步：解析用户需求 → 视频号

支持 BV 号、av 号、数字 aid、完整链接、`b23.tv` 短链。链接里的 `?p=N` 只当作提示，**最终用哪一 P 由你根据用户原话（P 号 / 课时 / 章节号 / 分P标题）决定**。

### 第 2 步：列出全部信息、定位分P

```powershell
python bili_dl.py --dry-run "<用户给的链接或 BV 号>"
```

输出示例（节选）：

```
B站视频下载器  |  已登录: <用户名>
=== 【Kira老师】《概率论与数理统计》大学生零基础精讲课25h（已完结）| 26考研基础阶段适用
    BV: BV1T6VFzAE1c  |  UP: 一高数  |  分P: 73  |  时长: 25:58:00
    P68: 第9章 假设检验 综述  (01:29)
    P69: 9-1 概念、原理与基本方法  (58:54)
    ...
    P73: 9-5 两个正态总体方差比的检验  (08:24)
```

映射规则：
- 用户说“第 N P / P N”→ 就是 `--parts N`（1 起始，等于页面 P 序号）。
- 用户说“课时 11 / 9.5 / 第9章 假设检验 的 9-5 / 标题含某关键词”→ **在列表里找标题匹配的 P 序号**，用那个序号。实测案例：“课时11”=P11；“9.5”=P73（第9章 9-5）。
- 用户说的标题匹配不到或匹配多个 → 把候选 P 列给用户确认，别猜。
- 视频只有 1 P 时不需要任何 P 参数。

### 第 3 步：确认画质可用性（务必）

```powershell
python bili_dl.py --list-formats --parts 73 "BV1T6VFzAE1c"     # 或 --part 73
```

输出类似：

```
[P73] 9-5 两个正态总体方差比的检验  可用清晰度：
  80  1080P      1920x1080  av1,avc,hevc   46.8KB/s
  64  720P       1280x720   av1,avc,hevc   21.9KB/s
  32  480P       852x480    av1,avc,hevc   12.2KB/s
  16  360P       640x360    av1,avc,hevc   10.4KB/s
```

规则：
- **登录 ≠ 一定有 1080P。** 能否 1080P 取决于源视频实际上传的档位；源只有 720P 时，任何账号都拿不到 1080P。
- 实测：游客只看到 360P/480P，登录普通账号后多数视频出现 1080P(qn=80)；但 `BV1194y1f7vr`、`BV1JA4m1F74b` 这类源最高只到 720P。
- 用户指定 1080P 而列表里没有 → 如实告诉用户“该视频源最高只有 X”，默认下载最高可用档（脚本会自动降级并打印 `注意: 请求 1080P，实际最高只有 720P`），不要把 720P 说成 1080P。
- 用户没指定画质 → `-q best` 取账号能拿到的最高档即可。

### 第 4 步：登录（需要 720P 以上且尚未登录时）

本工具**不读取浏览器 Cookie 数据库**（实测 Edge 数据库被占用会失败，也不该去动用户隐私）。只用以下方式之一，优先扫码：

```powershell
python bili_login.py --timeout 600
```

- 它把二维码写到 `.tmp/login_qr.png` 并轮询等待。把二维码图片展示/路径给用户，请用户用**手机 B 站 App** 扫码确认。
- 成功后写入`.cookie.txt`（同目录），并打印 `[成功] 登录用户: <用户名> ...`。之后 `bili_dl.py` 自动使用它，无需再传参数。
- 二维码有效期很短（约 3 分钟）；过期或超时就重新运行生成新码。
- 备选：用户可提供 `--sessdata "<SESSDATA>"`（或 `--cookie` / `--cookie-file <Netscape cookies.txt>`）临时传入。`SESSDATA` 等同登录态。
- 登录凭据是敏感信息：**不要打印/复述 `.cookie.txt` 内容，不要写进日志、汇报或聊天文本，不要把它打进任何交付包**。`.gitignore` 已排除它。

### 第 5 步：下载

```powershell
# 例子：下载 BV1JXppejE8q 的 P51–P55，1080P，输出到 downloads
python -u bili_dl.py -o downloads -q 1080p --parts 51-55 "https://www.bilibili.com/video/BV1JXppejE8q/"

# 单 P
python -u bili_dl.py -o downloads -q 1080p --part 73 BV1T6VFzAE1c

# 只要音频（mp3 重编码 / m4a 拷贝 AAC）
python -u bili_dl.py -o downloads --audio BV1uz5MzfExY
python -u bili_dl.py -o downloads --audio --audio-format m4a BVxxxx
```

- 大视频可能几十分钟：用后台任务启动，保留日志（如 `... *> dl.log` 或 `Tee-Object`），用日志行/输出文件大小/`.bili_tmp/*.part` 大小判断进度，**不要重复启动第二个下载进程**。
- 进度行输出到非 TTY 时大约每 2 秒一行。中途被杀/网络断：文件保留，**重新执行同一命令**会跳过已完成的 P 并续传 `.part`。
- 已存在的成片会打印 `已存在，跳过`；用户明确要重下才加 `--overwrite`。
- 不要重编码：默认 `-c copy` 无损封装 mp4；默认视频编码偏好 avc（H.264），需要更小体积/更高规格可 `--codec hevc` 或 `av1`（需源提供）。
- 多 P 视频即使只下一 P，输出也会在 `downloads/<标题>/` 子目录下（文件名 `NN 分P标题.mp4`）。

### 第 6 步：校验产物（必做）

```powershell
$f = "<下载得到的 mp4 的完整路径>"
ffprobe -v error -show_entries format=duration,size -show_entries stream=codec_type,codec_name,width,height -of default=nw=1 "$f"
```

通过标准：
- 退出码 0；下载日志结尾 `全部完成。`；无 `[失败]`。
- `codec_type=video` 为 h264（或所选 hevc/av1），有宽高；通常还有 `codec_type=audio`（aac）。
- 时长与 B 站页面显示相差 ≤1 秒属正常（B 站分P时长向上取整；实测常少 1 秒）。可用 `--dry-run` 里对应 P 的时长对照。
- 分辨率对应实际档位（1920x1080 为 1080P；1280x720 为 720P；注意 720P 源也可能是 1280x536 之类非标准比例）。
- 文件大小合理（几十 MB 到数 GB），输出目录下没有残留 `.part` / `.m4s` / `.tmp.mp4`（除非用了 `--keep-temp`）；中途失败会保留 `.bili_tmp` 以便续传，重跑前不要手动删它。

### 第 7 步：向用户汇报

给绝对路径 + 关键事实即可，例如：

- 标题、BV 号、P 号与分P标题（用户是按章节/课时说的，要回显它对应哪一 P）
- 实际清晰度（qn 与分辨率）、容器/编码（MP4, H.264 + AAC）
- 时长（与 B 站显示差异说明一句即可）、大小
- 如果请求的画质高于源上限，要明确说明原因并给出替代（已下载最高档 / 可用其他实现方式）
- 如有多个文件，列出清单或输出目录

## 2. 命令速查

| 目的 | 命令 |
| --- | --- |
| 看视频信息/全部分P | `python bili_dl.py --dry-run BVxxxx` |
| 看某P可用清晰度 | `python bili_dl.py --list-formats --part N BVxxxx`（多P可 `--parts 51-55`） |
| 下载默认最高档 | `python -u bili_dl.py -o downloads BVxxxx` |
| 指定画质/范围 | `python -u bili_dl.py -o downloads -q 1080p --parts 51-55 "URL"` |
| 只要 mp3 | `python -u bili_dl.py -o downloads --audio BVxxxx` |
| 只要 m4a（无损直拷） | `python -u bili_dl.py -o downloads --audio --audio-format m4a BVxxxx` |
| 弹幕 XML | 加 `--danmaku` |
| 元数据 | 加 `--write-json` |
| 覆盖重下 | 加 `--overwrite` |
| 扫码登录 | `python bili_login.py --timeout 600` |
| 查看全部参数 | `python bili_dl.py --help` |

## 3. 错误与处理

| 现象 / 退出码 | 含义 | 处理 |
| --- | --- | --- |
| `[错误] 找不到 ffmpeg...`（2） | ffmpeg 不在 PATH | 安装或用 `--ffmpeg` 指定 |
| `未登录（最高 480P）` | 没有有效 Cookie | 按第 4 步登录 |
| `注意: 请求 1080P，实际最高只有 480P（未提供 Cookie...）` | 游客被限制 | 登录后重试；或接受 480P |
| `注意: 请求 1080P，实际最高只有 720P` | 源最高就 720P | 如实汇报，不能伪造 1080P |
| `获取播放地址 返回错误: ...` / HTTP 412 | 风控或接口变更 | 脚本自带退避重试；持续失败则稍后再试/告知用户 |
| `HTTP 403 / 404` / `视频不存在或已删除` | 无权限或已删除 | 检查 Cookie 是否过期、链接是否有效 |
| `没有 DASH 流` | 付费/番剧/受限内容 | 需对应权限的 Cookie 或大会员；告知用户 |
| `下载失败（重试 4 次）` | 网络/CDN 问题 | 重新执行同一命令续传 |
| 退出码 1 | 部分 URL 失败，其余已完成 | 对失败项重跑；已完成的会自动跳过 |
| 退出码 130 | Ctrl+C 中断 | `.bili_tmp/*.part` 残留可续传；重跑同命令 |
| `[失败] ... --part 和 --parts 不能同时使用` | 参数冲突 | 只用其一 |
| `P 号超出范围` | 选错 P | 用 `--dry-run` 重新确认总 P 数与序号 |
| `--parts` 无解析结果 | 格式错 | 支持 `51-55`、`51,53,55`、`51-53,60`（中文逗号也可） |

## 4. 注意事项（Do / Don't）

- ✅ 先 `--dry-run` 确认分P，再 `--list-formats` 确认清晰度，最后下载 + `ffprobe` 校验。
- ✅ 只在需要高画质登录时运行 `bili_login.py`，并让用户自己扫码。
- ✅ 下载大量内容前留意磁盘空间（1080P 2 小时可到 1GB+）。
- ❌ 不要并行启动同一视频/同一输出目录的多个下载进程。
- ❌ 不要把 `.cookie.txt`、SESSDATA 或 Cookie 串写进任何日志、汇报、代码或交付包。
- ❌ 不要去复制用户浏览器的 cookie 数据库，也不要让脚本读取 `.cookie.txt` 以外的登录文件（`--cookie-file` 由用户显式给出时除外）。
- ❌ 不要默认加 `--overwrite`（会重下已存在文件）。
- ❌ 不要对下载结果重编码、加水印或修改内容，除非用户明确要求。
- ⚠️ 中间文件 `.bili_tmp/` 与 `*.part` 是续传依据，下载完成前不要删除；失败后先原命令重跑。

## 5. 工具边界

- 仅下载 B 站视频/音频/弹幕。不做去水印、剪辑、字幕识别等（这些是另外的工具流程）。
- 不支持直播录制、番剧/付费内容的特殊流程（后者若账号有权限，部分也能通过普通接口拿到 DASH）。
- 只在 Windows 11 + Python 3.10.2 + ffmpeg 8.1 上实测过（2026-10 ~ 2026-12）。脚本本身是跨平台纯标准库，Linux/macOS 把 `python` 换成 `python3`、路径用 POSIX 形式即可；`bili-dl.cmd` 仅 Windows。
- 接口是 B 站非官方旧接口，未来可能变更；若持续 412 或字段缺失，需要更新脚本，不要硬猜。
- 仅用于个人合法用途，尊重 UP 主与版权方。
