"""Scheduled backups of chosen folders, kept locally or sent to Telegram or an rclone remote."""
import os
import re
import shutil
import subprocess
import time

import requests
from flask import flash, redirect, render_template, request, url_for
from gevent import sleep
from gevent.lock import Semaphore

from features import common

TELEGRAM_PART = 45 * 1024 * 1024   # bots may send files up to 50 MB
TOKEN = re.compile(r'[0-9]+:[A-Za-z0-9_-]+')
running = Semaphore()

DEFAULTS = {'paths': [], 'interval_hours': 0, 'destination': 'local', 'keep': 5, 'telegram_token': '',
            'telegram_chat': '', 'rclone_remote': '', 'last_run': 0, 'last_status': ''}


def settings():
    return {**DEFAULTS, **common.read_json(common.data_path('backup.json'), {})}


def save(values):
    common.write_json(common.data_path('backup.json'), values)


def backup_dir():
    path = common.data_path('backups')
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def make_archive(paths):
    archive = os.path.join(backup_dir(), time.strftime('backup-%Y%m%d-%H%M%S.tar.gz'))
    # tar runs as its own process, so the app keeps answering meanwhile
    result = subprocess.run(['tar', '-czf', archive, f'--exclude={common.DATA_DIR.lstrip("/")}',
                             '-C', '/', '--', *[p.lstrip('/') or '.' for p in paths]],
                            capture_output=True, text=True)
    if result.returncode > 1:   # 1 only means a file changed while it was read
        if os.path.exists(archive):
            os.remove(archive)
        raise RuntimeError(result.stderr.strip()[-300:] or 'tar failed')
    os.chmod(archive, 0o600)
    return archive


def send_telegram(archive, token, chat):
    name = os.path.basename(archive)
    split = os.path.getsize(archive) > TELEGRAM_PART
    with open(archive, 'rb') as file:
        number = 1
        while True:
            data = file.read(TELEGRAM_PART)
            if not data:
                break
            part = f'{name}.{number:03d}' if split else name
            try:
                response = requests.post(f'https://api.telegram.org/bot{token}/sendDocument',
                                         data={'chat_id': chat}, files={'document': (part, data)}, timeout=600)
                answer = response.json()
            except Exception as error:
                # the address holds the token: never show it
                raise RuntimeError(str(error).replace(token, '***'))
            if not answer.get('ok'):
                raise RuntimeError(f'Telegram: {answer.get("description", "request failed")}')
            number += 1


def prune(keep):
    archives = sorted(f for f in os.listdir(backup_dir()) if f.startswith('backup-'))
    for name in archives[:-keep]:
        os.remove(os.path.join(backup_dir(), name))


def run_backup():
    if not running.acquire(blocking=False):
        return
    try:
        values = settings()
        try:
            if not values['paths']:
                raise RuntimeError('No folders are chosen')
            archive = make_archive(values['paths'])
            if values['destination'] == 'telegram':
                send_telegram(archive, values['telegram_token'], values['telegram_chat'])
                os.remove(archive)
            elif values['destination'] == 'rclone':
                if not shutil.which('rclone'):
                    raise RuntimeError('rclone is not installed; the archive was kept on the server')
                result = subprocess.run(['rclone', 'copy', '--', archive, values['rclone_remote']],
                                        capture_output=True, text=True, timeout=3600)
                if result.returncode != 0:
                    raise RuntimeError(result.stderr.strip()[-300:])
                os.remove(archive)
            status = 'Successful'
        except Exception as error:
            status = f'Failed: {error}'
        prune(max(1, values['keep']))
        values = settings()   # the settings may have changed while the backup ran
        values.update(last_run=time.time(), last_status=status)
        save(values)
    finally:
        running.release()


def scheduler():
    while True:
        sleep(60)
        try:
            values = settings()
            hours = values['interval_hours']
            if hours and time.time() - values['last_run'] >= hours * 3600:
                run_backup()
        except Exception as error:
            print(f'Backup scheduler: {error}')


def register(ctx):
    login_required = common.login_required(ctx)
    ctx.socketio.start_background_task(scheduler)

    @ctx.app.route('/backups')
    @login_required
    def backups_page():
        values = settings()
        has_token = bool(values.pop('telegram_token'))   # never sent back to the browser
        archives = [{'name': name, 'size': os.path.getsize(os.path.join(backup_dir(), name))}
                    for name in sorted(os.listdir(backup_dir()), reverse=True)]
        last = time.strftime('%Y-%m-%d %H:%M', time.localtime(values['last_run'])) if values['last_run'] else 'never'
        return render_template('backups.html', values=values, has_token=has_token, archives=archives,
                               last=last, busy=running.locked(), folder=backup_dir().lstrip('/'))

    @ctx.app.route('/backups/action', methods=['POST'])
    @login_required
    def backups_action():
        form = request.form
        if form.get('action') == 'run':
            ctx.socketio.start_background_task(run_backup)
            flash('The backup started. Reload the page to see the result.', 'success')
            return redirect(url_for('backups_page'))

        values = settings()
        try:
            paths = [p.strip() for p in form.get('paths', '').splitlines() if p.strip()]
            missing = [p for p in paths if not os.path.isabs(p) or not os.path.exists(p)]
            if missing:
                raise ValueError(f'These are not existing absolute paths: {", ".join(missing)}')
            destination = form.get('destination')
            token = form.get('telegram_token', '').strip() or values['telegram_token']
            chat = form.get('telegram_chat', '').strip()
            remote = form.get('rclone_remote', '').strip()
            if destination not in ('local', 'telegram', 'rclone'):
                raise ValueError('Unknown destination')
            if destination == 'telegram' and not (TOKEN.fullmatch(token) and chat):
                raise ValueError('Enter a valid bot token and a chat id')
            if destination == 'rclone' and (':' not in remote or remote.startswith('-')):
                raise ValueError('Enter an rclone remote such as drive:backups')
            values.update(paths=paths, destination=destination, telegram_token=token, telegram_chat=chat,
                          rclone_remote=remote, interval_hours=max(0, int(form.get('interval_hours') or 0)),
                          keep=max(1, int(form.get('keep') or 5)))
            save(values)
            flash('Backup settings saved.', 'success')
        except ValueError as error:
            flash(str(error), 'danger')
        return redirect(url_for('backups_page'))
