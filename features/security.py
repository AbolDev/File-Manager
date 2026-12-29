"""Two-step login with time based codes (TOTP, RFC 6238) and recovery codes."""
import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote

from flask import flash, redirect, render_template, request, session, url_for

from features import common

pending = {}   # session key -> secret waiting to be confirmed


def code_at(secret, step):
    digest = hmac.new(base64.b32decode(secret), struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f'{number % 1000000:06d}'


def matching_step(secret, code, after=0):
    """The time step the code belongs to, allowing 30 seconds of clock difference."""
    now = int(time.time()) // 30
    for step in (now - 1, now, now + 1):
        if step > after and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


def verify_login(config, save_config, code):
    """Check a code at login. Every code, and every recovery code, works only once."""
    code = (code or '').replace(' ', '').replace('-', '').lower()
    if not code.isascii():
        return False
    step = matching_step(config['totp_secret'], code, config.get('totp_last', 0))
    if step:
        config['totp_last'] = step
    elif _hash(code) in config.get('recovery_codes', []):
        config['recovery_codes'].remove(_hash(code))
    else:
        return False
    save_config(config)
    return True


def _qr_image(text):
    try:
        import qrcode   # optional: the key can also be typed by hand
    except ImportError:
        return None
    buffer = io.BytesIO()
    qrcode.make(text).save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def register(ctx):
    login_required = common.login_required(ctx)

    def page(**extra):
        config = ctx.config()
        values = {'enabled': bool(config.get('totp_secret')), 'secret': None, 'uri': None, 'qr': None,
                  'recovery': None, 'left': len(config.get('recovery_codes', []))}
        values.update(extra)
        return render_template('security.html', **values)

    @ctx.app.route('/security')
    @login_required
    def security_page():
        return page()

    @ctx.app.route('/security/action', methods=['POST'])
    @login_required
    def security_action():
        action = request.form.get('action')
        config = ctx.config()
        key = session.get('auth')
        if action == 'start' and not config.get('totp_secret'):
            secret = base64.b32encode(secrets.token_bytes(20)).decode()
            pending[key] = secret
            uri = f'otpauth://totp/File%20Manager:{quote(config["username"])}?secret={secret}&issuer=File%20Manager'
            return page(secret=secret, uri=uri, qr=_qr_image(uri))
        if action == 'confirm' and key in pending:
            step = matching_step(pending[key], request.form.get('code', '').strip())
            if not step:
                flash('Wrong code. Start again and check the clock of your phone and server.', 'danger')
                return redirect(url_for('security_page'))
            codes = [secrets.token_hex(5) for _ in range(8)]
            config.update(totp_secret=pending.pop(key), totp_last=step, recovery_codes=[_hash(c) for c in codes])
            ctx.save_config(config)
            session['auth'] = ctx.auth_token()   # stay logged in; everyone else is logged out
            return page(recovery=codes)
        if action == 'disable':
            if not hmac.compare_digest(request.form.get('password', '').encode(), str(config['password']).encode()):
                flash('Wrong password.', 'danger')
            else:
                for name in ('totp_secret', 'totp_last', 'recovery_codes'):
                    config.pop(name, None)
                ctx.save_config(config)
                session['auth'] = ctx.auth_token()
                flash('Two-step login is off.', 'success')
        return redirect(url_for('security_page'))
