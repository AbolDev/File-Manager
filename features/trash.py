"""Deleted items are moved to a trash folder and can be restored."""
import os
import secrets
import shutil
import time

from flask import flash, redirect, render_template, request, url_for

from features import common

KEEP_DAYS = 30


def trash_dir():
    path = common.data_path('trash')
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _remove(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def move(path):
    """Move a file or folder to the trash. A link is moved itself, not its target."""
    path = os.path.abspath(path)
    if not os.path.lexists(path):
        return
    trash = os.path.realpath(trash_dir())
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    if _inside(trash, real):
        raise ValueError(f'{path} contains the trash folder and cannot be deleted here')
    if _inside(real, trash):
        _remove(path)
        return
    entry = os.path.join(trash, f'{int(time.time())}-{secrets.token_hex(4)}')
    os.mkdir(entry, 0o700)
    common.write_json(os.path.join(entry, 'meta.json'), {'path': path, 'deleted_at': time.time()})
    try:
        shutil.move(path, os.path.join(entry, 'item'))
    except Exception:
        if not os.path.lexists(os.path.join(entry, 'item')):
            shutil.rmtree(entry, ignore_errors=True)
        raise


def entries():
    items = []
    for name in os.listdir(trash_dir()):
        entry = os.path.join(trash_dir(), name)
        meta = common.read_json(os.path.join(entry, 'meta.json'), None)
        if meta and os.path.lexists(os.path.join(entry, 'item')):
            items.append({'id': name, 'path': meta['path'], 'deleted_at': meta['deleted_at'],
                          'is_dir': os.path.isdir(os.path.join(entry, 'item'))})
    return sorted(items, key=lambda item: item['deleted_at'], reverse=True)


def _entry(entry_id):
    """Only ids that are really in the trash are accepted."""
    if entry_id not in os.listdir(trash_dir()):
        raise ValueError('This item is not in the trash')
    return os.path.join(trash_dir(), entry_id)


def restore(entry_id):
    entry = _entry(entry_id)
    target = common.read_json(os.path.join(entry, 'meta.json'), {})['path']
    if os.path.lexists(target):
        raise ValueError(f'{target} already exists')
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(os.path.join(entry, 'item'), target)
    shutil.rmtree(entry)
    return target


def purge(entry_id):
    shutil.rmtree(_entry(entry_id))


def purge_old():
    limit = time.time() - KEEP_DAYS * 86400
    for item in entries():
        if item['deleted_at'] < limit:
            purge(item['id'])


def register(ctx):
    login_required = common.login_required(ctx)

    @ctx.app.route('/trash')
    @login_required
    def trash_page():
        purge_old()
        return render_template('trash.html', items=entries(), keep_days=KEEP_DAYS,
                               when=lambda t: time.strftime('%Y-%m-%d %H:%M', time.localtime(t)))

    @ctx.app.route('/trash/action', methods=['POST'])
    @login_required
    def trash_action():
        action = request.form.get('action')
        try:
            if action == 'restore':
                flash(f'Restored {restore(request.form.get("id"))}', 'success')
            elif action == 'delete':
                purge(request.form.get('id'))
                flash('Deleted permanently.', 'success')
            elif action == 'empty':
                for item in entries():
                    purge(item['id'])
                flash('The trash is empty.', 'success')
        except (OSError, ValueError) as error:
            flash(str(error), 'danger')
        return redirect(url_for('trash_page'))
