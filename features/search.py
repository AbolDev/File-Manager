"""Search file names, and optionally file contents, below a folder."""
import os
import time

from flask import render_template, request
from gevent import sleep

from features import common

MAX_RESULTS = 300
MAX_SECONDS = 15
MAX_CONTENT_BYTES = 1024 * 1024
SKIP = ('/proc', '/sys', '/dev', '/run')


def _matching_line(path, needle):
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > MAX_CONTENT_BYTES:
            return None
        with open(path, 'rb') as file:
            data = file.read()
    except OSError:
        return None
    if b'\0' in data[:1024]:
        return None
    for number, line in enumerate(data.decode('utf-8', errors='replace').splitlines(), 1):
        if needle in line.lower():
            return f'{number}: {line.strip()[:200]}'
    return None


def search(root, query, in_content):
    needle = query.lower()
    results, seen = [], 0
    deadline = time.time() + MAX_SECONDS
    for folder, folders, files in os.walk(root):
        folders[:] = [d for d in folders
                      if os.path.join(folder, d) not in SKIP and os.path.join(folder, d) != common.DATA_DIR]
        for name, is_dir in [(d, True) for d in folders] + [(f, False) for f in files]:
            seen += 1
            if seen % 100 == 0:
                sleep(0)   # let other requests run
            if len(results) >= MAX_RESULTS or time.time() > deadline:
                return results, False
            path = os.path.join(folder, name)
            line = None
            if needle not in name.lower():
                if not in_content or is_dir or os.path.islink(path):
                    continue
                line = _matching_line(path, needle)
                if line is None:
                    continue
            results.append({'path': path.lstrip(os.sep).replace(os.sep, '/'), 'is_dir': is_dir,
                            'parent': folder.lstrip(os.sep).replace(os.sep, '/'), 'line': line})
    return results, True


def register(ctx):
    login_required = common.login_required(ctx)

    @ctx.app.route('/search')
    @login_required
    def search_page():
        query = request.args.get('q', '').strip()
        path = request.args.get('path', os.path.expanduser('~').lstrip('/'))
        in_content = request.args.get('content') == 'on'
        results, complete = [], True
        if query and os.path.isdir(common.full_path(path)):
            results, complete = search(common.full_path(path), query, in_content)
        return render_template('search.html', query=query, path=path, in_content=in_content,
                               results=results, complete=complete)
