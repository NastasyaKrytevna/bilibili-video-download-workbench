"""B站扫码登录助手：生成登录二维码，轮询扫码结果，成功后把 Cookie 存到本机会话文件。

用法：
    python bili_login.py            # 生成二维码图片并等待扫码（默认 300 秒）
    python bili_login.py --timeout 600
    python bili_login.py --show     # 只打印二维码 URL + 生成图片路径，不轮询

登录成功后，bili_dl.py 会自动读取该会话文件（%LOCALAPPDATA%\bili-dl-agent\session.txt，无需再传 --sessdata）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from local_session import ROOT, COOKIE as COOKIE_FILE, save

HERE = ROOT
QR_PNG = HERE / ".tmp" / "login_qr.png"
QR_URL_TXT = HERE / ".tmp" / "login_qr_url.txt"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

GEN = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

# 需要保存的 Cookie 名
KEEP = ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid",
        "buvid3", "buvid4", "b_nut")

MSG = {
    0: "登录成功",
    86038: "二维码已失效",
    86090: "已扫码，请在手机上点确认",
    86101: "等待扫码",
}


def headers() -> dict:
    return {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    }


def get_json(url: str) -> tuple[dict, object]:
    req = urllib.request.Request(url, headers=headers())
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read()
        return json.loads(raw), resp.headers


def make_qr(url: str) -> Path:
    QR_PNG.parent.mkdir(parents=True, exist_ok=True)
    try:
        import qrcode  # type: ignore
        img = qrcode.make(url, box_size=9, border=2)
        img.save(str(QR_PNG))
    except Exception as exc:  # 没装 qrcode 或 Pillow 时退化为只给 URL
        QR_PNG.with_suffix(".txt").write_text(url, encoding="utf-8")
        print(f"[提示] 生成二维码图片失败（{exc}），请手动打开下面的链接扫码：")
        print(url)
    QR_URL_TXT.write_text(url, encoding="utf-8")
    return QR_PNG


def parse_cookies(resp_headers, data: dict) -> str:
    jar: dict[str, str] = {}
    for sc in resp_headers.get_all("Set-Cookie") or []:
        if "=" not in sc:
            continue
        name, rest = sc.split("=", 1)
        val = rest.split(";", 1)[0].strip()
        name = name.strip()
        if name in KEEP and val:
            jar[name] = val
    # 有些情况下 cookie 放在 data.url 的 query 里
    url = (data or {}).get("url") or ""
    if url:
        q = urllib.parse.urlparse(url).query
        for k, v in urllib.parse.parse_qsl(q):
            if k in KEEP and v and k not in jar:
                jar[k] = v
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def verify(cookie: str) -> tuple[bool, str, int]:
    req = urllib.request.Request(
        "https://api.bilibili.com/x/web-interface/nav",
        headers=headers(),
    )
    req.add_unredirected_header('Cookie', cookie)
    with urllib.request.urlopen(req, timeout=20) as resp:
        js = json.loads(resp.read())
    d = js.get("data") or {}
    return bool(d.get("isLogin")), str(d.get("uname") or ""), int(d.get("vipStatus") or 0)


def main() -> int:
    ap = argparse.ArgumentParser(description="B站扫码登录，保存 Cookie 供 bili_dl.py 使用")
    ap.add_argument("--timeout", type=int, default=300, help="等待扫码的秒数（默认 300）")
    ap.add_argument("--interval", type=float, default=2.0, help="轮询间隔秒（默认 2）")
    ap.add_argument("--show", action="store_true", help="只生成二维码，不等待扫码")
    args = ap.parse_args()

    gen, _ = get_json(GEN)
    if gen.get("code") != 0:
        print(f"[错误] 获取二维码失败: {gen.get('message')} (code={gen.get('code')})")
        return 2
    data = gen["data"]
    qr_url = data["url"]
    key = data["qrcode_key"]

    png = make_qr(qr_url)
    print(f"[二维码] {png}")
    print(f"[链接]   {qr_url}")
    print("[说明]   用手机 B 站 App 扫上面二维码（或浏览器打开链接），然后在手机上确认登录。")
    if args.show:
        return 0

    deadline = time.time() + args.timeout
    last_msg = ""
    while time.time() < deadline:
        try:
            js, hdr = get_json(POLL + "?" + urllib.parse.urlencode(
                {"qrcode_key": key, "source": "main-fe-header"}))
        except Exception as exc:
            print(f"[重试] 轮询出错: {exc}")
            time.sleep(args.interval)
            continue
        code = js.get('code', -1)
        if code == 0:
            code = (js.get('data') or {}).get('code', -1)
        msg = MSG.get(code, f"未知状态 code={code}")
        if code == 0:
            cookie = parse_cookies(hdr, js.get("data") or {})
            if not cookie:
                print("[错误] 登录成功但没拿到 Cookie（接口结构可能变了）")
                return 2
            ok, uname, vip = verify(cookie)
            if not ok:
                print('[失败] 未能验证账号，原登录未更新')
                return 2
            save(cookie)
            print(f"[成功] 登录用户: {uname or '(未知)'}  {'大会员' if vip else '普通用户'}")
            print(f"[保存] Cookie 已写入 {COOKIE_FILE}")
            return 0
        if code == 86038:
            print("[失败] 二维码已失效，请重新运行本脚本生成新二维码")
            return 1
        if msg != last_msg and code != 86101:
            print(f"[状态] {msg}")
            last_msg = msg
        time.sleep(args.interval)

    print("[超时] 没有等到扫码确认，请重新运行本脚本")
    return 1


if __name__ == "__main__":
    sys.exit(main())
