"""Download a file from a web address straight to the server."""
import os
import secrets
from urllib.parse import unquote, urlsplit

import requests
from flask import flash, redirect, render_template, request, url_for

from features import common

jobs = {}   # id -> progress of a download, kept while the app runs


def free_name(path):
    base, extension = os.path.splitext(path)
    number = 1
    while os.path.lexists(path):
        path = f'{base} ({number}){extension}'
        number += 1
    return path


def run(job):
    temporary = f'{job["target"]}.part-{job["id"]}'
    try:
        with requests.get(job['url'], stream=True, timeout=30) as response:
            response.raise_for_status()
            job['total'] = int(response.headers.get('Content-Length') or 0)
            with open(temporary, 'xb') as file:
                for chunk in response.iter_content(256 * 1024):
                    if job['cancel']:
                        raise InterruptedError('Cancelled')
                    file.write(chunk)
                    job['done'] += len(chunk)
        job['target'] = free_name(job['target'])
        os.replace(temporary, job['target'])
        job['state'] = 'finished'
    except Exception as error:
        job['state'] = f'failed: {error}'
        if os.path.exists(temporary):
            os.remove(temporary)


def register(ctx):
    login_required = common.login_required(ctx)

    @ctx.app.route('/downloads')
    @login_required
    def downloads_page():
        return render_template('downloads.html', jobs=list(jobs.values())[::-1],
                               path=request.args.get('path', ''),
                               running=any(job['state'] == 'running' for job in jobs.values()))

    @ctx.app.route('/downloads/action', methods=['POST'])
    @login_required
    def downloads_action():
        path = request.form.get('path', '')
        if request.form.get('action') == 'cancel':
            if request.form.get('id') in jobs:
                jobs[request.form['id']]['cancel'] = True
        else:
            url = request.form.get('url', '').strip()
            parts = urlsplit(url)
            name = os.path.basename(request.form.get('name', '').strip() or unquote(parts.path)) or 'download'
            folder = common.full_path(path)
            if parts.scheme not in ('http', 'https') or not parts.netloc:
                flash('Enter an http or https address.', 'danger')
            elif not os.path.isdir(folder) or name in ('.', '..'):
                flash('Choose an existing folder and a valid file name.', 'danger')
            else:
                job = {'id': secrets.token_hex(6), 'url': url, 'target': os.path.join(folder, name),
                       'done': 0, 'total': 0, 'state': 'running', 'cancel': False}
                jobs[job['id']] = job
                ctx.socketio.start_background_task(run, job)
        return redirect(url_for('downloads_page', path=path))
