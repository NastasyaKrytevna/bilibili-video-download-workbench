---
name: bilibili-download
description: 用本目录的 bili_dl.py 下载 B 站视频、指定分P、音频或弹幕。当用户给出 bilibili.com / b23.tv 链接或 BV 号并要求下载、提取音频、按课时/章节选分P、或询问可用的 B 站下载方式时使用。含登录（扫码）与清晰度、校验、故障处理流程。
---

# B 站视频下载（bili-dl）

桌面版入口为 `python workbench.py`。以下旧示例中的凭据、二维码均不再保存在源码目录；当前路径和启动方式以 README 的「本地工作台」为准。可用画质需实际查询。

本目录自带完整下载工具：`bili_dl.py`（零第三方依赖，需 Python 3.8+ 与 ffmpeg）、`bili_login.py`（扫码登录，可选依赖 qrcode+Pillow）、`bili-dl.cmd`（Windows 包装）。详细说明见同目录 `README.md`，给 agent 的完整手册见 `AGENT.md`。

## 最短流程

1. **预检**：`python --version`；`ffmpeg -version`（找不到时让用户安装或后续传 `--ffmpeg <路径>`）。先 `Set-Location` 到本目录。
2. **解析**：`python bili_dl.py --dry-run "<URL 或 BV>"`。第一行看是否 `已登录:`；列出全部分P。按用户说的 P 号 / 课时 / 章节标题匹配真实 P 序号（如“课时11”=P11，“9-5”=P73），不要凭 URL 的 `?p=` 猜。
3. **查画质**：`python bili_dl.py --list-formats --part N BV`。**登录≠一定有 1080P**，源最高只有 720P 时如实告知并下最高档（脚本会自动降级并打印 `注意: 请求 1080P，实际最高只有 720P`）。游客最高 480P。
4. **登录（仅当需要 720P+ 且显示未登录）**：`python bili_login.py --timeout 600` → 把 `.tmp/login_qr.png` 给用户扫码确认；成功后 Cookie 写入同目录 `.cookie.txt`，`bili_dl.py` 自动复用。也可让用户传 `--sessdata "<SESSDATA>"`。不读取浏览器 Cookie 数据库；绝不输出/泄露 `.cookie.txt` 内容。
5. **下载**：`python -u bili_dl.py -o downloads -q 1080p --parts 51-55 "<URL>"`（单个用 `--part N`；只要音频用 `--audio [--audio-format m4a]`；加 `--danmaku` / `--write-json` 可选）。大文件后台运行并看日志/`.part` 增长；不要并行跑同一视频，不要重复启动。中断后重跑同一命令可续传；已存在文件默认跳过，重下才加 `--overwrite`。
6. **校验**：`ffprobe -v error -show_entries format=duration,size -show_entries stream=codec_type,codec_name,width,height -of default=nw=1 "<输出文件>"`。预期：日志以 `全部完成。` 结尾、退出码 0；MP4、h264 + aac（或 hevc/av1）；分辨率符合实际档位；时长比 B 站显示少 ≤1 秒属正常；输出目录无残留 `.part` / `.m4s` / `.tmp.mp4`（除非 `--keep-temp`）。
7. **汇报**：绝对路径、标题、P 号+分P名、实际清晰度与分辨率、编码、时长、大小；请求画质不可得时说明原因。

## 关键提醒

- 分P选择：`--part N`（单个）、`--parts "51-55"` / `"51,53,55"` / `"51-53,60"`（范围/列表，去重）；两者互斥。多 P 视频即使只下一 P，输出也在 `downloads/<标题>/` 下，文件名 `NN 分P标题.mp4`。
- 默认 `-q best`，输出 `downloads/`（相对当前工作目录）；默认视频编码偏好 `avc`，`--codec hevc|av1|best` 可选。
- 退出码：0 全部成功；1 部分失败（重跑失败项，已完成会跳过）；2 参数/环境错误；130 中断（可续传）。
- 常见错误：`[错误] 找不到 ffmpeg` → 装 ffmpeg 或 `--ffmpeg`；`没有 DASH 流` → 付费/受限内容；HTTP 412 → 脚本自动退避，持续失败告知用户；`P 号超出范围` → 重新 `--dry-run`。
- 中间文件 `.bili_tmp/*.part` 是续传依据，完成前别删。
- 工具只管下载；不做去水印、剪辑、字幕等。仅用于个人合法用途。
