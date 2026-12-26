"""Local-only desktop workbench. Run: python workbench.py"""
import base64
import io
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlencode, urlsplit

import bili_dl as dl
import bili_login as login
from local_session import COOKIE, save


class Desk:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.info = None
        self.proc = None
        self.busy = False
        self.qids = []
        root.title('B站视频下载工作台')
        root.geometry('720x565')
        root.minsize(510, 520)
        root.configure(bg='white')
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', background='white', foreground='#252525', font=('Microsoft YaHei UI', 10))
        style.configure('TButton', padding=(12, 6))
        style.configure('Main.TButton', background='#252525', foreground='white')
        style.map('Main.TButton', background=[('disabled', '#eeeeee'), ('active', '#444444')], foreground=[('disabled', '#777777')])
        box = ttk.Frame(root, padding=24)
        box.pack(fill='both', expand=True)
        box.columnconfigure(0, weight=1)
        self.account = ttk.Button(box, command=self.account_click)
        self.account.grid(row=0, column=1, sticky='e')
        ttk.Label(box, text='视频下载工作台', font=('Microsoft YaHei UI', 21, 'bold')).grid(row=0, column=0, sticky='w')
        ttk.Separator(box).grid(row=1, columnspan=2, sticky='ew', pady=14)
        def label(row, text):
            ttk.Label(box, text=text).grid(row=row, column=0, sticky='w', pady=(8, 3))
        label(2, '视频链接 / BV 号')
        self.link = ttk.Entry(box)
        self.link.grid(row=3, column=0, sticky='ew', ipady=4)
        self.query = ttk.Button(box, text='解析', command=self.inspect)
        self.query.grid(row=3, column=1, padx=(8, 0), sticky='ew')
        self.link.bind('<Return>', lambda _: self.inspect())
        self.link.bind('<KeyRelease>', lambda _: self.invalidate())
        label(4, '分 P')
        self.page = ttk.Combobox(box, state='readonly')
        self.page.grid(row=5, columnspan=2, sticky='ew')
        self.page.bind('<<ComboboxSelected>>', lambda _: self.formats())
        label(6, '可用画质')
        self.quality = ttk.Combobox(box, state='readonly')
        self.quality.grid(row=7, columnspan=2, sticky='ew')
        label(8, '保存目录')
        self.folder = tk.StringVar(value=str(Path.home() / 'Downloads'))
        ttk.Entry(box, textvariable=self.folder).grid(row=9, column=0, sticky='ew', ipady=4)
        ttk.Button(box, text='浏览…', command=self.browse).grid(row=9, column=1, padx=(8, 0), sticky='ew')
        self.start = ttk.Button(box, text='下载视频', style='Main.TButton', command=self.download)
        self.start.grid(row=10, column=0, sticky='w', pady=(20, 10))
        self.progress = ttk.Progressbar(box, maximum=100)
        self.progress.grid(row=11, columnspan=2, sticky='ew')
        self.note = tk.StringVar()
        ttk.Label(box, textvariable=self.note, wraplength=450).grid(row=12, columnspan=2, sticky='w', pady=6)
        self.source = ''
        self.lock(False)
        root.after(80, self.pump)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def pump(self):
        while not self.events.empty():
            self.events.get_nowait()()
        self.root.after(80, self.pump)

    def lock(self, busy):
        self.busy = busy
        for control in (self.link, self.query, self.account):
            control.state(['disabled' if busy else '!disabled'])
        for control in (self.page, self.quality):
            control.configure(state='disabled' if busy else 'readonly')
        self.account.configure(text='清除本机登录' if COOKIE.exists() else '扫码登录')
        self.start.state(['!disabled' if not busy and self.qids else 'disabled'])

    def worker(self, text, fn, done):
        self.note.set(text)
        self.lock(True)
        def run():
            try:
                result = fn()
            except Exception as exc:
                msg = str(exc) if isinstance(exc, dl.BiliError) else '操作失败，请检查网络、目录权限或依赖后重试。'
                self.events.put(lambda: (self.lock(False), self.note.set(msg)))
            else:
                self.events.put(lambda: (self.lock(False), done(result)))
        threading.Thread(target=run, daemon=True).start()

    def browse(self):
        path = filedialog.askdirectory(parent=self.root, initialdir=self.folder.get() or str(Path.home()))
        if path:
            self.folder.set(path)

    def invalidate(self):
        if self.link.get().strip() != self.source and not self.busy:
            self.info = None
            self.qids = []
            for field in (self.page, self.quality):
                field.set('')
                field.configure(values=())
            self.lock(False)

    def headers(self):
        h = dl.base_headers(dl.REFERER)
        if COOKIE.exists():
            h['Cookie'] = COOKIE.read_text(encoding='utf8').strip()
        return h

    def inspect(self):
        if self.busy:
            return
        self.source = self.link.get().strip()
        self.qids = []
        self.info = None
        self.page.set(''); self.quality.set('')
        self.page.configure(values=()); self.quality.configure(values=())
        self.progress['value'] = 0
        def done(info):
            pages = info.get('pages') or []
            if not pages:
                self.note.set('没有可选分 P'); return
            self.info = info
            self.page.configure(values=[f"P{i}  {p.get('part', '')}" for i, p in enumerate(pages, 1)])
            number = parse_qs(urlsplit(self.source).query).get('p', ['1'])[0]
            self.page.current(int(number)-1 if number.isascii() and number.isdigit() and len(number)<8 and 1<=int(number)<=len(pages) else 0)
            self.formats()
        self.worker('正在解析…', lambda: dl.get_video_info(*dl.normalize_input(self.source), self.headers()), done)

    def formats(self):
        if not self.info or self.busy:
            return
        self.qids = []
        self.quality.set(''); self.quality.configure(values=())
        page = self.info['pages'][self.page.current()]
        def done(data):
            self.qids = sorted({int(v['id']) for v in (data.get('dash') or {}).get('video', [])}, reverse=True)
            self.quality.configure(values=[dl.QN_TABLE.get(q, str(q)) for q in self.qids])
            if self.qids:
                self.quality.current(0)
            self.note.set(self.info['title'] if self.qids else '当前账号没有可用视频流')
            self.lock(False)
        self.worker('查询此分 P 的画质…', lambda: dl.get_playurl(self.info['bvid'], page['cid'], 127, self.headers()), done)

    def download(self):
        if self.link.get().strip() != self.source:
            self.invalidate(); return
        if not self.folder.get().strip():
            self.note.set('请选择保存目录'); return
        q = self.qids[self.quality.current()]
        args = [sys.executable, '-u', str(Path(dl.__file__)), '-o', self.folder.get(), '--part', str(self.page.current()+1), '-q', str(q), self.info['bvid']]
        self.progress['value'] = 0
        def run():
            failure = ''; output = ''
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf8', errors='replace', env={**os.environ, 'PYTHONIOENCODING':'utf-8'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
                self.proc = proc
                for line in proc.stdout:
                    line = line.strip()
                    m = re.search(r'\] ([\s\d.]+)%', line)
                    if m:
                        self.events.put(lambda n=float(m[1]), s=line: (self.progress.configure(value=n), self.note.set(s)))
                    if line.startswith(('[失败]', '[错误]')): failure = line
                    if '完成: ' in line or '已存在，跳过 ->' in line: output = line
                status = proc.wait()
            self.proc = None
            if status: raise dl.BiliError(failure or '下载未完成')
            return output
        self.worker('正在准备下载…', run, lambda s: (self.progress.configure(value=100), self.note.set(s or '下载完成')))

    def account_click(self):
        if COOKIE.exists():
            if not messagebox.askyesno('清除本机登录', '移除此工具保存的登录？不会退出手机上的账号。', parent=self.root): return
            COOKIE.unlink(missing_ok=True)
            self.lock(False)
            if self.info: self.formats()
            return
        def signin():
            try: import qrcode
            except ImportError: raise dl.BiliError('扫码需要安装：python -m pip install -r requirements-login.txt')
            gen, _ = login.get_json(login.GEN)
            data = gen.get('data') or {}
            buf = io.BytesIO(); qrcode.make(data['url']).save(buf, format='PNG')
            return data['qrcode_key'], base64.b64encode(buf.getvalue())
        def show(result):
            key, png = result
            win = tk.Toplevel(self.root); win.title('使用哔哩哔哩 App 扫码'); win.transient(self.root)
            image = tk.PhotoImage(data=png); win.image = image
            ttk.Label(win, image=image).pack()
            cancelled = threading.Event()
            win.protocol('WM_DELETE_WINDOW', lambda: (cancelled.set(), win.destroy()))
            def poll():
                try:
                    for _ in range(90):
                        if cancelled.wait(2): raise dl.BiliError('已取消扫码')
                        js, hdr = login.get_json(login.POLL + '?' + urlencode({'qrcode_key':key}))
                        d = js.get('data') or {}; code = d.get('code')
                        if js.get('code') != 0: raise dl.BiliError('扫码请求失败')
                        if code == 86090:
                            self.events.put(lambda: self.note.set('已扫码，请在手机上确认')); continue
                        if code == 86101: continue
                        if code != 0: raise dl.BiliError('二维码已失效，请重新扫码')
                        cookie = login.parse_cookies(hdr, d)
                        if not cookie or not login.verify(cookie)[0]: raise dl.BiliError('未能验证账号，登录未保存')
                        if cancelled.is_set(): raise dl.BiliError('已取消扫码')
                        save(cookie); return
                    raise dl.BiliError('扫码超时')
                finally:
                    self.events.put(lambda: win.destroy() if win.winfo_exists() else None)
            self.worker('请用哔哩哔哩 App 扫码', poll, lambda _: self.formats() if self.info else self.note.set('登录成功'))
        self.worker('正在获取二维码…', signin, show)

    def close(self):
        if self.busy:
            messagebox.showinfo('任务进行中', '请等待当前操作完成，扫码可关闭二维码窗口取消。', parent=self.root); return
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk(); Desk(root); root.mainloop()
