#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bili_dl.py —— B站视频下载器（纯 Python 标准库 + ffmpeg，无需第三方依赖）

特点
  * 不依赖 yt-dlp，绕开它被 B 站风控（412）拦截的 wbi 签名接口
  * 走旧版 playurl 接口 + CDN Range 直连，支持断点续传、失败自动重试
  * 支持 BV 号 / av 号 / 完整链接 / b23.tv 短链 / 多 P 视频 / 选集
  * 未登录最高 480P；提供 Cookie（SESSDATA）后可下 1080P（大会员可 4K）
  * 视频+音频分别下载后由 ffmpeg 无损封装成 mp4（-c copy，不重编码）
  * 可选：仅下载音频（mp3/m4a）、下载弹幕 XML、写出 info.json

用法示例
  python bili_dl.py BV1xx411c7mD
  python bili_dl.py "https://www.bilibili.com/video/BV1xx411c7mD?p=3"
  python bili_dl.py -q 1080p -o D:\\videos BV1xx411c7mD BV1yy411c7mE
  python bili_dl.py --sessdata "<你的SESSDATA>" -q 1080p BV1xx411c7mD
  python bili_dl.py --audio --danmaku BV1xx411c7mD
  python bili_dl.py --list-formats BV1xx411c7mD        # 只看有哪些清晰度
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

from local_session import COOKIE as COOKIE_STORE

# ---------------------------------------------------------------- 常量

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")
API = "https://api.bilibili.com"
REFERER = "https://www.bilibili.com/"

# qn 值 -> 说明
QN_TABLE = {
    127: "8K 超高清",
    126: "杜比视界",
    125: "HDR 真彩",
    120: "4K 超清",
    116: "1080P60",
    112: "1080P+",
    80: "1080P",
    74: "720P60",
    64: "720P",
    32: "480P",
    16: "360P",
    6: "240P",
}

QN_ALIAS = {
    "8k": 127, "8K": 127,
    "dolby": 126, "hdr": 125,
    "4k": 120, "2160": 120, "2160p": 120,
    "1080p60": 116, "1080p60fps": 116, "60": 116,
    "1080+": 112, "1080p+": 112,
    "1080": 80, "1080p": 80, "fhd": 80,
    "720p60": 74, "72060": 74,
    "720": 64, "720p": 64, "hd": 64,
    "480": 32, "480p": 32, "sd": 32,
    "360": 16, "360p": 16,
    "240": 6, "240p": 6,
}

CODEC_IDS = {7: "avc", 12: "hevc", 13: "av1"}
CODEC_PREF = ["avc", "hevc", "av1"]

ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
BV_RE = re.compile(r"BV[0-9A-Za-z]{10}")
AV_RE = re.compile(r"av(\d+)", re.I)
SHORT_HOSTS = ("b23.tv", "bili2233.cn", "bili23.cn")


class BiliError(Exception):
    """可预期的业务错误，直接以友好文案展示给用户。"""


# ---------------------------------------------------------------- 终端与格式化

def _init_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream and stream.encoding and stream.encoding.lower() not in ("utf-8", "utf8"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def fmt_size(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024.0
    return f"{n:.1f}GB"


def fmt_secs(sec: float) -> str:
    sec = int(max(0, sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class Bar:
    """单文件下载进度条（支持重定向到文件时的降级输出）。"""

    WIDTH = 22

    def __init__(self, label: str, total: int, start: int = 0):
        self.label = label
        self.total = int(total or 0)
        self.done = int(start or 0)
        self.t0 = time.time()
        self.t_last = self.t0
        self.b_last = self.done
        self.speed = 0.0
        self.tty = sys.stdout.isatty()
        self._last_render = 0.0
        self._printed_any = False

    def update(self, n: int) -> None:
        self.done += n
        now = time.time()
        if now - self.t_last >= 0.6:
            dt = now - self.t_last
            if dt > 0:
                self.speed = (self.done - self.b_last) / dt
            self.t_last, self.b_last = now, self.done
            self.render()

    def render(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_render < (0.15 if self.tty else 2.0):
            return
        self._last_render = now
        pct = (self.done / self.total * 100.0) if self.total else 0.0
        filled = int(pct / 100.0 * self.WIDTH)
        bar = "#" * filled + "-" * (self.WIDTH - filled)
        eta = ((self.total - self.done) / self.speed) if (self.total and self.speed > 0) else 0
        line = (f"  {self.label} [{bar}] {pct:5.1f}%  "
                f"{fmt_size(self.done)}/{fmt_size(self.total)}  "
                f"{fmt_size(self.speed)}/s  ETA {fmt_secs(eta)}")
        if self.tty:
            sys.stdout.write("\r" + line + "   ")
            sys.stdout.flush()
            self._printed_any = True
        else:
            print(line)

    def close(self) -> None:
        if self.tty and self._printed_any:
            self.render(force=True)
            sys.stdout.write("\n")
            sys.stdout.flush()
        else:
            print(f"  {self.label} 完成: {fmt_size(self.done)}")


def safe_name(text: str, maxlen: int = 90) -> str:
    text = ILLEGAL.sub("_", (text or "").strip())
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(" .")
    return (text[:maxlen].rstrip(" .") or "untitled")


# ---------------------------------------------------------------- HTTP 基础

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(url: str, headers: dict, timeout: float = 40.0, no_redirect: bool = False):
    req = urllib.request.Request(url, headers={k: v for k, v in headers.items() if k.lower() != 'cookie'})
    if url.startswith(API + '/') and headers.get('Cookie'):
        req.add_unredirected_header('Cookie', headers['Cookie'])
    opener = urllib.request.build_opener(_NoRedirect()) if no_redirect else urllib.request.build_opener()
    return opener.open(req, timeout=timeout)


def base_headers(referer: str | None = None) -> dict:
    h = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if referer:
        h["Referer"] = referer
    return h


def api_json(url: str, headers: dict, retries: int = 3, note: str = "") -> dict:
    """请求 B 站 JSON 接口，遇到 412 风控自动退避重试。"""
    last = None
    for attempt in range(1, retries + 1):
        try:
            with _open(url, headers, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            code = payload.get("code", 0)
            if code != 0:
                msg = payload.get("message") or f"code={code}"
                raise BiliError(f"{note or '接口'} 返回错误: {msg}（code={code}）")
            return payload.get("data") or {}
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (412, 429, 503):
                time.sleep(1.5 * attempt)
                continue
            if exc.code == 404:
                raise BiliError(f"{note or '接口'} 404：视频不存在或已删除") from exc
            if exc.code == 403:
                raise BiliError(f"{note or '接口'} 403：无权限（可能需要 Cookie / 大会员）") from exc
            raise BiliError(f"{note or '接口'} HTTP {exc.code}") from exc
        except (socket.timeout, urllib.error.URLError, OSError) as exc:
            last = exc
            time.sleep(1.5 * attempt)
    raise BiliError(f"{note or '接口'} 请求失败（重试 {retries} 次）: {last}")


# ---------------------------------------------------------------- 输入解析

def expand_short(url: str) -> str:
    """展开 b23.tv 等短链。"""
    cur = url
    for _ in range(6):
        try:
            _open(cur, base_headers(), timeout=20, no_redirect=True)
            return cur
        except urllib.error.HTTPError as exc:
            loc = exc.headers.get("Location") if exc.headers else None
            if exc.code in (301, 302, 303, 307, 308) and loc:
                cur = urllib.parse.urljoin(cur, loc)
                if BV_RE.search(cur) or AV_RE.search(cur):
                    return cur
                continue
            return cur
        except Exception:
            return cur
    return cur


def normalize_input(text: str) -> tuple[str | None, int | None]:
    """把用户输入解析成 (bvid, aid)。"""
    raw = (text or "").strip()
    if not raw:
        raise BiliError("输入为空")
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlparse(raw)
        if any(h in parsed.netloc for h in SHORT_HOSTS):
            raw = expand_short(raw)
        m = BV_RE.search(raw)
        if m:
            return m.group(0), None
        m = AV_RE.search(raw)
        if m:
            return None, int(m.group(1))
        raise BiliError(f"无法从链接中识别视频号: {text}")
    m = BV_RE.search(raw)
    if m:
        return m.group(0), None
    m = AV_RE.search(raw)
    if m:
        return None, int(m.group(1))
    if raw.isdigit():
        return None, int(raw)
    raise BiliError(f"无法识别的输入: {text}（支持 BV 号 / av 号 / 视频链接 / 短链）")


def parse_quality(value: str) -> int:
    v = (value or "best").strip().lower()
    if v in ("best", "max", "auto", ""):
        return 127
    if v.isdigit():
        return int(v)
    for suffix in ("p", "fps"):
        if v.endswith(suffix) and v[:-1] in QN_ALIAS:
            return QN_ALIAS[v[:-1]]
    if v in QN_ALIAS:
        return QN_ALIAS[v]
    raise BiliError(f"无法识别的清晰度: {value}")


# ---------------------------------------------------------------- Cookie

def build_cookie(args) -> str:
    parts: list[str] = []
    if not (args.sessdata or args.cookie or args.cookie_file) and COOKIE_STORE.exists():
        saved = COOKIE_STORE.read_text(encoding="utf-8", errors="replace").strip()
        if saved:
            parts.append(saved)

    if args.sessdata:
        parts.append(f"SESSDATA={args.sessdata.strip()}")
    if args.cookie:
        parts.append(args.cookie.strip().strip(";"))
    if args.cookie_file:
        path = Path(args.cookie_file)
        if not path.exists():
            raise BiliError(f"Cookie 文件不存在: {path}")
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) >= 7 and "bilibili" in cols[0]:
                parts.append(f"{cols[5]}={cols[6]}")
    return "; ".join(p for p in parts if p)


# ---------------------------------------------------------------- 接口封装

def check_login(headers: dict) -> tuple[bool, str]:
    try:
        data = api_json(f"{API}/x/web-interface/nav", headers, retries=2, note="nav")
        return bool(data.get("isLogin")), str(data.get("uname") or "")
    except BiliError:
        return False, ""


def get_video_info(bvid: str | None, aid: int | None, headers: dict) -> dict:
    if bvid:
        url = f"{API}/x/web-interface/view?bvid={urllib.parse.quote(bvid)}"
    else:
        url = f"{API}/x/web-interface/view?aid={aid}"
    data = api_json(url, headers, note="获取视频信息")
    if not data.get("bvid"):
        raise BiliError("获取视频信息失败（可能是番剧/付费内容，需要登录 Cookie）")
    return data


def get_playurl(bvid: str, cid: int, qn: int, headers: dict) -> dict:
    """旧版 playurl 接口：无需 wbi 签名，实测不会被 412 拦截。"""
    query = urllib.parse.urlencode({
        "bvid": bvid,
        "cid": cid,
        "fnval": 4048,
        "qn": qn,
        "otype": "json",
        "fourk": 1,
    })
    return api_json(f"{API}/x/player/playurl?{query}", headers, note="获取播放地址")


def pick_streams(dash: dict, want_qn: int, codec: str) -> tuple[dict, dict | None, int]:
    """从 dash 里挑出最合适的视频流与音频流。"""
    videos = list(dash.get("video") or [])
    if not videos:
        raise BiliError("没有可用的视频流（可能需要登录 Cookie，或该视频为付费/番剧内容）")

    available = sorted({int(v.get("id") or 0) for v in videos}, reverse=True)
    target = next((q for q in available if q <= want_qn), available[-1])

    candidates = [v for v in videos if int(v.get("id") or 0) == target]
    picked = None
    if codec == "best":
        order = CODEC_PREF
    else:
        order = [codec] + [c for c in CODEC_PREF if c != codec]
    for name in order:
        same = [v for v in candidates if CODEC_IDS.get(int(v.get("codecid") or 0)) == name]
        if same:
            picked = max(same, key=lambda v: v.get("bandwidth") or 0)
            break
    if picked is None:
        picked = max(candidates, key=lambda v: v.get("bandwidth") or 0)

    audios = list(dash.get("audio") or [])
    audio = max(audios, key=lambda a: a.get("bandwidth") or 0) if audios else None
    return picked, audio, target


def stream_urls(stream: dict) -> list[str]:
    urls = [stream.get("baseUrl") or stream.get("base_url") or ""]
    for key in ("backupUrl", "backup_url"):
        urls.extend(stream.get(key) or [])
    return [u for u in urls if u]


# ---------------------------------------------------------------- 下载

def download(urls: list[str], dest: Path, headers: dict, label: str,
             retries: int = 4, overwrite: bool = False) -> Path:
    """流式下载到 .part 文件，支持断点续传与多镜像重试。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not overwrite:
        print(f"  {label}: 已存在，跳过 -> {dest.name}")
        return dest

    part = Path(str(dest) + ".part")
    last_err: Exception | None = None

    for attempt in range(1, retries + 1):
        url = urls[(attempt - 1) % len(urls)]
        have = part.stat().st_size if part.exists() else 0
        h = {k: v for k, v in headers.items() if k.lower() != 'cookie'}
        h["Accept-Encoding"] = "identity"
        if have:
            h["Range"] = f"bytes={have}-"

        try:
            resp = _open(url, h, timeout=60)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and have:
                last_err = exc
                exc.close()
                part.unlink()
                continue
            last_err = exc
            if exc.code in (403, 404) and attempt < retries:
                time.sleep(0.8 * attempt)
                continue
            if exc.code in (412, 429, 503):
                time.sleep(1.5 * attempt)
                continue
            raise BiliError(f"{label} 下载失败: HTTP {exc.code}") from exc
        except (socket.timeout, urllib.error.URLError, OSError) as exc:
            last_err = exc
            time.sleep(0.8 * attempt)
            continue

        try:
            if have and getattr(resp, "status", 200) != 206:
                have = 0
            if resp.status == 206:
                r = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', resp.headers.get('Content-Range', ''))
                if not r or int(r[1]) != have or int(r[2]) != int(r[3]) - 1 or int(r[2]) < have:
                    last_err = RuntimeError('续传区间不匹配')
                    part.unlink(missing_ok=True)
                    continue
                total = int(r[3])
            else:
                total = have + int(resp.headers.get("Content-Length") or 0)
            bar = Bar(label, total, have)
            mode = "ab" if have else "wb"
            ok = True
            try:
                with resp, open(part, mode) as fh:
                    while True:
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        fh.write(chunk)
                        bar.update(len(chunk))
            except (socket.timeout, http.client.IncompleteRead,
                    ConnectionResetError, urllib.error.URLError, OSError):
                ok = False
            bar.close()

            size = part.stat().st_size if part.exists() else 0
            if ok and size and (not total or size == total):
                part.replace(dest)
                return dest
            last_err = RuntimeError(f"数据不完整 {size}/{total}")
        finally:
            try:
                resp.close()
            except Exception:
                pass
        time.sleep(0.8 * attempt)

    raise BiliError(f"{label} 下载失败（重试 {retries} 次）: {last_err}")


# ---------------------------------------------------------------- 处理

def ffmpeg_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise BiliError(f"找不到 {name}，请安装 ffmpeg 并加入 PATH，或用 --ffmpeg 指定路径")
    return path


def run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        tail = (proc.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-6:]
        raise BiliError("ffmpeg 处理失败:\n  " + "\n  ".join(tail))


def _staging_path(out: Path) -> Path:
    """ffmpeg 先写临时文件，成功后再原子替换为目标，避免失败留下半成品被误判为已完成。"""
    return out.with_name(out.stem + ".tmp" + out.suffix)


def merge_mp4(video: Path, audio: Path | None, out: Path, ffmpeg: str, overwrite: bool) -> None:
    if out.exists() and not overwrite:
        print(f"  已存在，跳过合成 -> {out.name}")
        return
    tmp = _staging_path(out)
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    cmd += ["-i", str(video)]
    if audio is not None:
        cmd += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += ["-c", "copy", "-movflags", "+faststart", str(tmp)]
    try:
        run_ffmpeg(cmd)
        tmp.replace(out)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def convert_audio(src: Path, out: Path, ffmpeg: str, fmt: str, overwrite: bool) -> None:
    if out.exists() and not overwrite:
        print(f"  已存在，跳过转码 -> {out.name}")
        return
    tmp = _staging_path(out)
    if fmt == "m4a":
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
               "-vn", "-c:a", "copy", str(tmp)]
    else:
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
               "-vn", "-c:a", "libmp3lame", "-q:a", "2", str(tmp)]
    try:
        run_ffmpeg(cmd)
        tmp.replace(out)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _maybe_decompress(raw: bytes) -> bytes:
    """B站弹幕接口固定返回 raw deflate，需手动解压。"""
    if not raw or raw[:1] in (b"<", b"{"):
        return raw
    for wbits in (-15, 15, 31):
        try:
            return zlib.decompress(raw, wbits)
        except zlib.error:
            continue
    return raw


def fetch_danmaku(cid: int, headers: dict, dest: Path) -> bool:
    url = f"{API}/x/v1/dm/list.so?oid={cid}"
    h = dict(headers)
    h["Referer"] = REFERER
    for _ in range(3):
        try:
            with _open(url, h, timeout=25) as resp:
                raw = resp.read()
            data = _maybe_decompress(raw)
            if data and (b"<d " in data or b"<?xml" in data or b"<i>" in data):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                return True
        except Exception:
            time.sleep(1.0)
    return False


# ---------------------------------------------------------------- 主流程

def describe_qualities(dash: dict) -> str:
    vids = list(dash.get("video") or [])
    rows = []
    for qn in sorted({int(v.get("id") or 0) for v in vids}, reverse=True):
        same = [v for v in vids if int(v.get("id") or 0) == qn]
        best = max(same, key=lambda v: v.get("bandwidth") or 0)
        codecs = ",".join(sorted({CODEC_IDS.get(int(v.get("codecid") or 0), "?") for v in same}))
        name = QN_TABLE.get(qn, str(qn))
        rows.append(f"{qn:>4}  {name:<10} {best.get('width')}x{best.get('height')}  "
                    f"{codecs:<14} {fmt_size((best.get('bandwidth') or 0) / 8)}/s")
    return "\n".join(rows)


def download_one(item: dict, opts, ffmpeg: str) -> None:
    bvid = item["bvid"]
    title = item["title"]
    pages = item["pages"]
    uploader = item.get("owner", {}).get("name") or ""
    referer = f"https://www.bilibili.com/video/{bvid}"
    headers = base_headers(referer)
    if opts["cookie"]:
        headers["Cookie"] = opts["cookie"]

    multi = int(item.get("pages_total") or len(pages)) > 1
    base_dir = opts["outdir"] / (safe_name(title) if multi else "")
    if not opts["list_formats"]:
        base_dir.mkdir(parents=True, exist_ok=True)

    total_pages = int(item.get("pages_total") or len(pages))
    print(f"\n=== {title}")
    print(f"    UP主: {uploader}  |  {bvid}  |  共 {total_pages} P"
          + (f"  (本次下载 {len(pages)} P)" if total_pages > len(pages) else ""))

    for idx, page in enumerate(pages, 1):
        cid = int(page["cid"])
        page_no = int(page.get("page") or idx)
        part = page.get("part") or f"P{page_no}"
        label_p = f"P{page_no}" if multi else ""
        tag = f"{label_p} ".strip()
        stem = f"{page_no:02d} {safe_name(part)}" if multi else safe_name(title)
        out_ext = opts["audio_format"] if opts["audio_only"] else "mp4"
        out = base_dir / f"{stem}.{out_ext}"

        if (out.exists() and not opts["overwrite"]
                and not (opts["list_formats"] or opts["dry_run"])):
            print(f"   {tag + chr(32) if tag else ''}已存在，跳过 -> {out.name}")
            continue

        data = get_playurl(bvid, cid, opts["want_qn"], headers)
        dash = data.get("dash")
        if not dash:
            raise BiliError(f"{tag} 没有 DASH 流（可能是番剧/付费内容，需要登录 Cookie）")
        video, audio, got_qn = pick_streams(dash, opts["want_qn"], opts["codec"])

        if opts["list_formats"]:
            head = f"[{label_p}] " if label_p else ""
            print(f"\n{head}{part}  可用清晰度：\n{describe_qualities(dash)}")
            continue

        if opts["audio_only"]:
            if audio is None:
                raise BiliError(f"{tag} 没有音频流")
        elif opts["want_qn"] > got_qn:
            print(f"   注意: 请求 {QN_TABLE.get(opts['want_qn'], opts['want_qn'])}，"
                  f"实际最高只有 {QN_TABLE.get(got_qn, got_qn)}"
                  + ("" if opts["cookie"] else "（未提供 Cookie，B站限制游客最多 480P）"))

        tmp_dir = base_dir / ".bili_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        def track(kind, stream):
            key = safe_name('-'.join(str(stream.get(k, '')) for k in ('id', 'codecid', 'codecs', 'bandwidth')))
            return tmp_dir / f'{bvid}-{cid}.{kind}-{key}.m4s'
        vpath = track('video', video)
        apath = track('audio', audio or {})

        if opts["audio_only"]:
            print(f"   音频: {audio.get('codecs') or 'aac'}  "
                  f"{fmt_size((audio.get('bandwidth') or 0) / 8)}/s")
            download(stream_urls(audio), apath, headers, f"{tag} 音频".strip(), overwrite=opts["overwrite"])
            out = base_dir / f"{stem}.{opts['audio_format']}"
            convert_audio(apath, out, ffmpeg, opts["audio_format"], opts["overwrite"])
        else:
            print(f"   清晰度: {QN_TABLE.get(got_qn, got_qn)}  "
                  f"{video.get('width')}x{video.get('height')}  "
                  f"{CODEC_IDS.get(int(video.get('codecid') or 0), '?')}")
            download(stream_urls(video), vpath, headers, f"{tag} 视频".strip(), overwrite=opts["overwrite"])
            if audio is not None:
                download(stream_urls(audio), apath, headers, f"{tag} 音频".strip(), overwrite=opts["overwrite"])
            out = base_dir / f"{stem}.mp4"
            merge_mp4(vpath, apath if audio is not None else None, out, ffmpeg, opts["overwrite"])

        if opts["danmaku"]:
            dm = base_dir / f"{stem}.danmaku.xml"
            if fetch_danmaku(cid, headers, dm):
                print(f"   弹幕: {dm.name}")
            else:
                print("   弹幕: 获取失败（已跳过）")

        size = out.stat().st_size if out.exists() else 0
        print(f"   完成: {out}  ({fmt_size(size)})")

        if not opts["keep_temp"]:
            for path in ([apath] if opts['audio_only'] else [vpath] + ([apath] if audio else [])):
                path.unlink(missing_ok=True)
            try:
                tmp_dir.rmdir()
            except OSError:
                pass

        if opts["write_json"]:
            meta = base_dir / f"{stem}.info.json"
            meta.write_text(json.dumps({
                "bvid": bvid, "cid": cid, "title": title, "part": part,
                "page": page_no, "uploader": uploader, "quality": got_qn,
                "created": int(time.time()),
            }, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_parts(spec: str) -> list[int]:
    """解析 --parts 参数，支持 "51-55" / "51,53,55" / "51-53,60"。"""
    out: list[int] = []
    for chunk in spec.replace("，", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk[1:]:
            a, b = chunk.split("-", 1)
            try:
                lo, hi = int(a), int(b)
            except ValueError:
                raise BiliError(f"--parts 格式错误: {chunk}")
            if lo > hi:
                lo, hi = hi, lo
            out.extend(range(lo, hi + 1))
        else:
            try:
                out.append(int(chunk))
            except ValueError:
                raise BiliError(f"--parts 格式错误: {chunk}")
    seen, uniq = set(), []
    for n in out:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    if not uniq:
        raise BiliError("--parts 没有解析出任何分P")
    return uniq


def main(argv: list[str] | None = None) -> int:
    _init_stdio()
    ap = argparse.ArgumentParser(
        prog="bili_dl.py",
        description="B站视频下载器（可用画质以当前视频和账号实际返回为准）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n"
               "  python bili_dl.py BV1xx411c7mD\n"
               "  python bili_dl.py -q 1080p --sessdata <SESSDATA> \"https://www.bilibili.com/video/BV1xx411c7mD?p=2\"\n"
               "  python bili_dl.py --audio --danmaku BV1xx411c7mD\n"
               "  python bili_dl.py --list-formats BV1xx411c7mD\n",
    )
    ap.add_argument("urls", nargs="+", help="视频链接 / BV号 / av号 / b23.tv 短链，可多个")
    ap.add_argument("-o", "--outdir", default="downloads", help="输出目录（默认 ./downloads）")
    ap.add_argument("-q", "--quality", default="best",
                    help="清晰度: best / 4k / 1080p60 / 1080p / 720p / 480p / 360p 或 qn 数字")
    ap.add_argument("-p", "--part", type=int, default=None, help="只下载第 N P（多P视频）")
    ap.add_argument("--parts", default="", help="按范围/列表选择分P，如 51-55 或 51,53,55")
    ap.add_argument("--first", action="store_true", help="多P视频只下载第一P")
    ap.add_argument("--audio", dest="audio_only", action="store_true", help="只下载音频")
    ap.add_argument("--audio-format", default="mp3", choices=["mp3", "m4a"], help="音频格式（默认 mp3）")
    ap.add_argument("--danmaku", action="store_true", help="同时下载弹幕 XML")
    ap.add_argument("--codec", default="avc", choices=["avc", "hevc", "av1", "best"],
                    help="视频编码偏好（默认 avc，兼容性最好）")
    ap.add_argument("--sessdata", default="", help="B站 SESSDATA（F12 -> Application -> Cookies 里复制）")
    ap.add_argument("--cookie", default="", help='直接给 Cookie 串，如 "SESSDATA=xxx; bili_jct=yyy"')
    ap.add_argument("--cookie-file", default="", help="Netscape 格式 cookies.txt 路径")
    ap.add_argument("--list-formats", action="store_true", help="只列出可用清晰度，不下载")
    ap.add_argument("--dry-run", action="store_true", help="只解析视频信息，不下载")
    ap.add_argument("--overwrite", action="store_true", help="覆盖已存在的文件")
    ap.add_argument("--keep-temp", action="store_true", help="保留临时 .m4s 文件")
    ap.add_argument("--write-json", action="store_true", help="同时写出 info.json")
    ap.add_argument("--ffmpeg", default="ffmpeg", help="ffmpeg 可执行文件路径（默认从 PATH 找）")
    args = ap.parse_args(argv)

    try:
        cookie = build_cookie(args)
        want_qn = parse_quality(args.quality)
        outdir = Path(args.outdir).expanduser().resolve()
        ffmpeg = args.ffmpeg
        if not (args.dry_run or args.list_formats):
            ffmpeg = ffmpeg_bin(args.ffmpeg)
    except BiliError as exc:
        print(f"[错误] {exc}")
        return 2

    headers = base_headers()
    if cookie:
        headers["Cookie"] = cookie

    logged, uname = check_login(headers)
    print("B站视频下载器  |  " + ("已登录: " + (uname or "是") if logged else "游客 / 未验证登录"))
    if not logged:
        print("  可用画质以实际查询为准；需要登录时请在本机扫码。")

    opts = {
        "outdir": outdir,
        "want_qn": want_qn,
        "cookie": cookie,
        "codec": args.codec,
        "audio_only": args.audio_only,
        "audio_format": args.audio_format,
        "danmaku": args.danmaku,
        "list_formats": args.list_formats,
        "dry_run": args.dry_run,
        "write_json": args.write_json,
        "overwrite": args.overwrite,
        "keep_temp": args.keep_temp,
    }

    failed = 0
    for raw in args.urls:
        try:
            bvid, aid = normalize_input(raw)
            info = get_video_info(bvid, aid, headers)
            bvid = info["bvid"]
            pages = info.get("pages") or []
            if not pages:
                raise BiliError("该视频没有可下载的分P")
            pages_total = len(pages)

            if args.part is not None and args.parts:
                raise BiliError("--part 和 --parts 不能同时使用")
            if args.part is not None:
                if not (1 <= args.part <= pages_total):
                    raise BiliError(f"P 号超出范围：共 {pages_total} P")
                pages = [pages[args.part - 1]]
            elif args.parts:
                want = parse_parts(args.parts)
                bad = [n for n in want if not (1 <= n <= pages_total)]
                if bad:
                    raise BiliError(f"P 号超出范围：{'/'.join(map(str, bad))}，共 {pages_total} P")
                by_no = {int(pg.get("page") or i): pg for i, pg in enumerate(pages, 1)}
                pages = [by_no[n] for n in want]
            elif args.first and pages_total > 1:
                pages = pages[:1]

            if args.dry_run:
                print(f"\n=== {info['title']}")
                print(f"    BV: {bvid}  |  UP: {info.get('owner', {}).get('name')}  |  "
                      f"分P: {pages_total}  |  时长: {fmt_secs(info.get('duration') or 0)}")
                for i, pg in enumerate(info.get("pages") or [], 1):
                    print(f"    P{i}: {pg.get('part')}  ({fmt_secs(pg.get('duration') or 0)})")
                continue

            download_one({
                "bvid": bvid, "title": info["title"],
                "owner": info.get("owner") or {}, "pages": pages,
                "pages_total": pages_total,
            }, opts, ffmpeg)
        except BiliError as exc:
            failed += 1
            print(f"[失败] {raw}: {exc}")
        except KeyboardInterrupt:
            print("\n已中断（.part 文件保留，下次运行可续传）")
            return 130

    if failed:
        print(f"\n完成，{failed} 个失败。")
        return 1
    print("\n全部完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
