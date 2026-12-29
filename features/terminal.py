"""A real terminal: a shell on a pseudo terminal, shown in the browser with xterm.js."""
import codecs
import os
import select
import signal
import struct
import subprocess

from flask import request
from gevent.lock import Semaphore

try:
    import fcntl
    import pty
    import termios
except ImportError:   # Windows keeps the simple terminal
    pty = None

AVAILABLE = pty is not None
MAX_SESSIONS = 10
sessions = {}   # socket id -> running shell


def _resize(fd, rows, cols):
    rows, cols = max(1, min(int(rows), 500)), max(1, min(int(cols), 500))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))


def close(sid):
    shell = sessions.pop(sid, None)
    if not shell:
        return
    with shell['lock']:
        try:
            os.killpg(shell['process'].pid, signal.SIGHUP)
            os.killpg(shell['process'].pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.close(shell['fd'])
    shell['process'].wait()


def _take_terminal():
    # A new session first: only its leader can take the pseudo terminal
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def register(ctx):
    if not AVAILABLE:
        return
    socketio = ctx.socketio

    def read_output(sid, shell):
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        while sessions.get(sid) is shell:
            # A changed username or password closes open shells
            if shell['token'] != ctx.auth_token():
                break
            try:
                ready, _, _ = select.select([shell['fd']], [], [], 0.5)
                if not ready:
                    continue
                data = os.read(shell['fd'], 65536)
            except (OSError, ValueError):
                break
            if not data:
                break
            socketio.emit('pty_output', {'data': decoder.decode(data)}, to=sid)
        if sessions.get(sid) is shell:
            close(sid)
            socketio.emit('pty_exit', {}, to=sid)

    @socketio.on('pty_start')
    def start(data):
        sid = request.sid
        if not ctx.is_logged_in() or sid in sessions or len(sessions) >= MAX_SESSIONS:
            socketio.emit('pty_exit', {}, to=sid)
            return
        master, slave = pty.openpty()
        _resize(master, data.get('rows', 24), data.get('cols', 80))
        shell_path = os.environ.get('SHELL') or ('/bin/bash' if os.path.exists('/bin/bash') else '/bin/sh')
        process = subprocess.Popen(
            [shell_path, '-l'], stdin=slave, stdout=slave, stderr=slave, preexec_fn=_take_terminal,
            cwd=os.path.expanduser('~'), env={**os.environ, 'TERM': 'xterm-256color'})
        os.close(slave)
        sessions[sid] = {'process': process, 'fd': master, 'token': ctx.auth_token(), 'lock': Semaphore()}
        socketio.start_background_task(read_output, sid, sessions[sid])

    @socketio.on('pty_input')
    def write(data):
        shell = sessions.get(request.sid)
        if not shell:
            return
        if not ctx.is_logged_in():
            close(request.sid)
            return
        pending = str(data.get('data', '')).encode()
        with shell['lock']:
            while pending and sessions.get(request.sid) is shell:
                _, ready, _ = select.select([], [shell['fd']], [], 5)
                if not ready:
                    break
                pending = pending[os.write(shell['fd'], pending[:1024]):]

    @socketio.on('pty_resize')
    def resize(data):
        shell = sessions.get(request.sid)
        if shell and ctx.is_logged_in():
            _resize(shell['fd'], data.get('rows', 24), data.get('cols', 80))

    @socketio.on('disconnect')
    def disconnected(*args):
        close(request.sid)
