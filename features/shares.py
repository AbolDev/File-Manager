"""Manage share links, and protect them with a password or an expiry date."""
import hashlib
import time

from flask import flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db
from features import common

MAX_FAILURES = 10
WINDOW_SECONDS = 15 * 60
failures = {}   # ip -> times of recent wrong share passwords


def hash_password(password):
    return generate_password_hash(password) if password else None


def expiry_from_days(days):
    """Days from now as milliseconds, or None for a link that does not expire."""
    try:
        days = float(days or 0)
    except ValueError:
        return None
    return int((time.time() + days * 86400) * 1000) if 0 < days <= 36500 else None


def _unlock_mark(file_share):
    # Changing the password locks the link again
    return hashlib.sha256(file_share.password.encode()).hexdigest()[:16]


def is_expired(file_share):
    return bool(file_share.expires_at) and time.time() * 1000 > file_share.expires_at


def is_locked(file_share):
    return bool(file_share.password) and \
        session.get('unlocked', {}).get(file_share.random_id) != _unlock_mark(file_share)


def gate(file_share, show_form=False):
    """The response that stops a visitor, or None when the share may be used."""
    if is_expired(file_share):
        return 'This link has expired.', 410
    if is_locked(file_share):
        if show_form:
            return render_template('share_password.html', link=request.path.strip('/').split('/')[0]), 401
        return '', 403
    return None


def register(ctx):
    login_required = common.login_required(ctx)

    @ctx.app.route('/unlock/<string:link>', methods=['POST'])
    def unlock_share(link):
        file_share = db.get_file_share(random_id=link, shared_url=link)
        if not file_share or not file_share.password or is_expired(file_share):
            return '', 403
        now = time.time()
        recent = [t for t in failures.get(request.remote_addr, []) if now - t < WINDOW_SECONDS]
        if len(recent) >= MAX_FAILURES:
            return 'Too many wrong passwords. Try again later.', 429
        if not check_password_hash(file_share.password, request.form.get('password', '')):
            failures[request.remote_addr] = recent + [now]
            flash('Wrong password.', 'danger')
        else:
            failures.pop(request.remote_addr, None)
            unlocked = dict(session.get('unlocked', {}))
            unlocked[file_share.random_id] = _unlock_mark(file_share)
            session['unlocked'] = unlocked
        return redirect(url_for('file_share', random_id_or_shared_url=link))

    @ctx.app.route('/shares')
    @login_required
    def shares_page():
        def when(value):
            return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(value) / 1000)) if value else ''
        return render_template('shares.html', shares=db.get_files_share(), when=when,
                               host=request.host_url, expired=is_expired)

    @ctx.app.route('/shares/action', methods=['POST'])
    @login_required
    def shares_action():
        random_id = request.form.get('random_id', '')
        action = request.form.get('action')
        if action == 'delete':
            db.delete_file_share(random_id)
            flash('The link was removed.', 'success')
        elif action == 'password':
            db.update_file_share(random_id, password=hash_password(request.form.get('password')))
            flash('Password updated.', 'success')
        elif action == 'expiry':
            db.update_file_share(random_id, expires_at=expiry_from_days(request.form.get('days')))
            flash('Expiry updated.', 'success')
        return redirect(url_for('shares_page'))
