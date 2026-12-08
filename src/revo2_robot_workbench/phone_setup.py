"""Temporarily share the robot endpoint with the operator's phone, without login secrets."""
import ipaddress
import json
import re
import queue
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from tkinter import Toplevel, filedialog, ttk

PORT = 41952
TYPE = 'studio.revo2.endpoint.v1'
QUERY = b'REVO2-CONFIG/1 '


def make_profile(host, user, port=22):
    host, user = host.strip(), user.strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}', host) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}', user):
        raise ValueError('请先在工作台填写机器人地址和登录账号。')
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('机器人端口无效。')
    return dict(type=TYPE, host=host, port=port, user=user)


def desktop_profile(host, user):
    original = make_profile(host, user)
    # ssh -G prints the effective local config, including aliases and the port.
    cfg = subprocess.run(['ssh', '-G', f'{user}@{host}'], capture_output=True, timeout=3,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if cfg.returncode:
        raise ValueError('无法读取桌面 SSH 配置，请检查连接设置。')
    options = dict(line.split(' ', 1) for line in cfg.stdout.decode('utf8', 'replace').splitlines() if ' ' in line)
    if any(options.get(key, 'none') != 'none' for key in ('proxycommand', 'proxyjump')):
        raise ValueError('此配置使用跳板机。手机需要可直达的机器人地址。')
    return make_profile(options.get('hostname', original['host']), options.get('user', original['user']),
                        int(options.get('port', original['port'])))


def reply(data, profile, code):
    if not data.startswith(QUERY) or not re.fullmatch(b'[0-9a-f]{32}', data[len(QUERY):]):
        return None
    return json.dumps(dict(profile, nonce=data[len(QUERY):].decode('ascii'), code=code)).encode('utf8')


def share(profile, code, listener, stopped):
    with listener:
        listener.settimeout(.3)
        deadline = time.monotonic()+120
        while not stopped.is_set() and time.monotonic()<deadline:
            try:
                packet, peer = listener.recvfrom(256)
                if not ipaddress.ip_address(peer[0]).is_private:
                    continue
                response = reply(packet, profile, code)
                if response: listener.sendto(response, peer)
            except socket.timeout:
                continue
            except OSError:
                break


def show_phone_setup(app):
    existing = getattr(app, '_phone_setup_window', None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        return
    host, user = app.host.get(), app.user.get()
    win = app._phone_setup_window = Toplevel(app.root)
    win.title('分享给手机')
    win.transient(app.root)
    panel = ttk.Frame(win, padding=18)
    panel.pack(fill='both', expand=True)
    code = f'{secrets.randbelow(10000):04d}'
    stopped = threading.Event()
    result = queue.Queue()
    timer = None
    profile = None
    ttk.Label(panel, text='在手机的「设备」页点「一键配置」').pack(anchor='w')
    code_label = ttk.Label(panel, font=('Microsoft YaHei UI', 19, 'bold'))
    code_label.pack(anchor='w', pady=8)
    endpoint = ttk.Label(panel)
    endpoint.pack(anchor='w')
    status = ttk.Label(panel, text='正在读取电脑上的机器人配置…')
    status.pack(anchor='w', pady=8)

    def export():
        target = filedialog.asksaveasfilename(parent=win, initialfile='Revo2.revo', defaultextension='.revo',
                                              filetypes=[('手机配置', '*.revo')])
        if target:
            try:
                Path(target).write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf8')
                status.configure(text='已导出。将文件传到手机后，点「导入配置文件」。')
            except OSError:
                status.configure(text='写入失败，请重新选择保存位置。')

    export_button = ttk.Button(panel, text='导出配置文件', command=export, state='disabled')
    export_button.pack(side='left')
    ttk.Button(panel, text='结束分享', command=win.destroy).pack(side='right')

    def close(event):
        if event.widget is win:
            stopped.set()
            if timer is not None:
                win.after_cancel(timer)

    def read_settings():
        try:
            result.put(desktop_profile(host, user))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            result.put(exc)

    def poll():
        nonlocal timer, profile
        timer = None
        try:
            value = result.get_nowait()
        except queue.Empty:
            timer = win.after(60, poll)
            return
        if isinstance(value, Exception):
            status.configure(text=f'读取失败。{value}')
            return
        profile = value
        endpoint.configure(text=f"{profile['user']} @ {profile['host']}  ·  {profile['port']}")
        export_button.configure(state='normal')
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            listener.bind(('', PORT))
        except OSError:
            listener.close()
            status.configure(text='局域网分享不可用，可导出配置文件后在手机上导入。')
            return
        status.configure(text='请让电脑和手机接入同一局域网。配置分享开放两分钟。')
        code_label.configure(text=f'核对码   {code}')
        threading.Thread(target=share, args=(profile, code, listener, stopped), daemon=True).start()
        timer = win.after(120000, lambda: status.configure(text='局域网分享已结束。仍可导出配置文件。'))

    win.bind('<Destroy>', close)
    threading.Thread(target=read_settings, daemon=True).start()
    timer = win.after(60, poll)
