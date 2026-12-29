"""Helpers shared by the feature modules."""
import json
import os
import tempfile
from functools import wraps

from flask import jsonify, redirect, request, session, url_for

DATA_DIR = os.path.join(os.path.expanduser('~'), '.file-manager')


def data_path(*parts):
    """A path in the private data folder. It lives outside the installation, so it survives updates."""
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    return os.path.join(DATA_DIR, *parts)


def read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as file:
            return json.load(file)
    except (OSError, ValueError):
        return default


def write_json(path, value):
    """Replace the file in one step; only its owner can read it."""
    folder = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=folder)
    with os.fdopen(handle, 'w', encoding='utf-8') as file:
        json.dump(value, file)
    os.replace(temporary, path)


def full_path(path):
    """The app addresses files without the leading slash."""
    return os.path.abspath(os.path.join('/', (path or '').replace('/', os.sep)))


def login_required(ctx):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not ctx.is_logged_in():
                if request.path.startswith('/api/'):
                    return jsonify({'success': False, 'error': 'Unauthorized'}), 401
                return redirect(url_for('login'))
            return view(*args, **kwargs)
        return wrapper
    return decorator
