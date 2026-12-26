"""Loopback-only browser workbench, with independent Bilibili app sign-in."""
import argparse
import base64
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import bili_dl as dl
import bili_login as login
from local_session import COOKIE, ROOT, save
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
PAGE = (HERE / 'webdesk.html').read_bytes()
gate = threading.RLock()
picker_lock = threading.Lock()
pending = None
task = dict(active=False, text='', percent=0)


def headers():
    h = dl.base_headers(dl.REFERER)
    if COOKIE.exists():
        h['Cookie'] = COOKIE.read_text(encoding='utf8').strip()
    return h


def login_action(action):
    global pending
    with gate:
        if action in ('cancel', 'logout'):
            pending = None
            if action == 'logout': COOKIE.unlink(missing_ok=True)
            return {}
        if action == 'qr':
            try: import qrcode
            except ImportError: raise ValueError('请先运行 python -m pip install -r requirements-login.txt')
            pending = None
            obj, _ = login.get_json(login.GEN)
            if obj.get('code') != 0: raise ValueError('B站未能生成二维码，请重试')
            d = obj['data']; buf = io.BytesIO()
            qrcode.make(d['url']).save(buf, format='PNG')
            pending = (d['qrcode_key'], time.monotonic() + 180)
            return {'png': base64.b64encode(buf.getvalue()).decode()}
        if not pending or time.monotonic() >= pending[1]:
            pending = None; raise ValueError('二维码已失效，请重新扫码')
        obj, hdr = login.get_json(login.POLL + '?' + urlencode({'qrcode_key':pending[0]}))
        if obj.get('code') != 0: raise ValueError('查询扫码状态失败')
        d = obj.get('data') or {}; code = d.get('code')
        if code in (86101, 86090): return {'message':login.MSG[code]}
        pending = None
        if code != 0: raise ValueError('二维码已失效，请重新扫码')
        cookie = login.parse_cookies(hdr, d)
        if not cookie or not login.verify(cookie)[0]: raise ValueError('登录验证失败，未保存会话')
        save(cookie)
        return {'done':True}


def run_download(args):
    try:
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf8', errors='replace', env={**os.environ, 'PYTHONIOENCODING':'utf-8'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
            last = ''; failure = ''
            for line in proc.stdout:
                line = line.strip(); m = re.search(r'\]\s+([\d.]+)%', line)
                if m: task.update(text=line.split(' [')[0], percent=float(m[1]))
                if '完成: ' in line or '已存在，跳过 ->' in line: last = line
                if line.startswith(('[错误]', '[失败]')): failure = line
            if proc.wait(): raise ValueError(failure or '下载未完成')
        task.update(text=last or '下载完成', percent=100)
    except Exception as exc:
        task.update(text=str(exc) if isinstance(exc, ValueError) else '下载器启动失败', percent=0)
    finally: task['active'] = False


def saved_folder():
    try: return (ROOT / 'download-folder.txt').read_text(encoding='utf8')
    except FileNotFoundError: return ''


def remember_folder(value):
    value = value.strip()
    if value and not Path(value).is_absolute(): raise ValueError('请填写绝对目录路径')
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=ROOT, mode='w', encoding='utf8', delete=False) as f:
        f.write(value)
    tmp = Path(f.name)
    try: tmp.replace(ROOT / 'download-folder.txt')
    finally: tmp.unlink(missing_ok=True)
    return value


def dispatch(action, d):
    if action == 'set-folder': return {'folder':remember_folder(d['folder'])}
    if action == 'folder':
        if not picker_lock.acquire(blocking=False): raise ValueError('目录选择窗口已打开')
        try:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--pick-folder'],
                                    input=json.dumps(d.get('folder', '')), capture_output=True, encoding='utf8',
                                    env={**os.environ, 'PYTHONIOENCODING':'utf-8'},
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode: raise ValueError('无法打开系统目录选择器，请手动填写路径')
            path = json.loads(result.stdout)
            return {'folder':remember_folder(path) if path else ''}
        finally: picker_lock.release()
    if action in ('qr', 'poll', 'cancel', 'logout'): return login_action(action)
    if action == 'state': return dict(saved=COOKIE.exists(), folder=saved_folder(), task=task.copy())
    if action == 'info':
        b, a = dl.normalize_input(d['link']); info = dl.get_video_info(b, a, headers())
        return dict(bvid=info['bvid'], title=info['title'], pages=[dict(cid=p['cid'], name=p['part']) for p in info['pages']])
    if action not in ('formats', 'download'): raise ValueError('未知操作，请重新启动工作台')
    b = d.get('bvid','')
    if not dl.BV_RE.fullmatch(b): raise ValueError('请先解析视频')
    if action == 'formats':
        dash = dl.get_playurl(b, int(d['cid']), 127, headers()).get('dash') or {}
        return {'formats':[(n, dl.QN_TABLE.get(n,str(n))) for n in sorted({int(v['id']) for v in dash.get('video',[])}, reverse=True)]}
    if action == 'download':
        folder = Path(d['folder']).expanduser()
        if not folder.is_absolute(): raise ValueError('请填写绝对目录路径')
        audio = bool(d.get('audio'))
        audio_format = str(d.get('audio_format') or 'mp3')
        if audio and audio_format not in ('mp3', 'm4a'): raise ValueError('音频格式只支持 mp3 或 m4a')
        quality = str(d.get('quality') or '').strip()
        if not audio and not quality: raise ValueError('请先选择可用画质')
        with gate:
            if task['active']: raise ValueError('已有下载进行中')
            args = [sys.executable,'-u',str(HERE/'bili_dl.py'),'-o',str(folder),'--part',str(int(d['page'])),'-q',(str(int(quality)) if quality else 'best'),b]
            if audio: args += ['--audio', '--audio-format', audio_format]
            task.update(active=True, percent=0, text='准备下载…')
            threading.Thread(target=run_download,args=(args,),daemon=True).start()
        return {}
    raise ValueError('未知操作')


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass

    def send(self, code, body, mime='application/json; charset=utf-8'):
        self.send_response(code); self.send_header('Content-Type',mime); self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)

    def valid_host(self): return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def do_GET(self):
        if not self.valid_host() or self.path!='/': return self.send(404,b'{}')
        self.send(200,PAGE,'text/html; charset=utf-8')

    def do_POST(self):
        if not self.valid_host() or self.headers.get('Origin') != 'http://' + self.headers['Host'] or self.headers.get_content_type()!='application/json': return self.send(403,b'{}')
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<=8192 or not self.path.startswith('/api/'): raise ValueError('请求无效')
            data=dispatch(self.path[5:],json.loads(self.rfile.read(size)))
        except Exception as exc:
            msg=str(exc) if isinstance(exc,(ValueError,dl.BiliError)) else '操作失败，请检查网络或本机权限后重试'
            return self.send(400,json.dumps({'error':msg}).encode())
        self.send(200,json.dumps(data).encode())


if __name__=='__main__':
    if sys.argv[1:] == ['--pick-folder']:
        initial = Path(json.load(sys.stdin) or Path.home()).expanduser()
        if os.name == 'nt':
            from win_folder import choose
            print(json.dumps(choose(initial)))
            sys.exit(0)
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk(); root.attributes('-alpha', 0); root.attributes('-topmost', True); root.update()
        try:
            path = filedialog.askdirectory(parent=root, title='选择保存目录', initialdir=str(initial if initial.is_dir() else Path.home()))
            print(json.dumps(path or ''))
        finally: root.destroy()
        sys.exit(0)
    parser=argparse.ArgumentParser(); parser.add_argument('--no-open',action='store_true'); parser.add_argument('--port',type=int,default=18768); args=parser.parse_args()
    try: server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    except OSError: server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    url=f'http://127.0.0.1:{server.server_port}/'; print(url,flush=True)
    if not args.no_open: webbrowser.open(url)
    server.serve_forever()
