"""Upload big files in pieces, so an interrupted upload continues where it stopped."""
import hashlib
import os

from flask import jsonify, request

from features import common


def destination(folder, name):
    parts = (name or '').split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise ValueError('Invalid file path')
    return os.path.join(common.full_path(folder), *parts)


def part_path(target, name, size, modified):
    key = hashlib.sha256(f'{name}|{size}|{modified}'.encode()).hexdigest()[:12]
    return f'{target}.part-{key}'


def register(ctx):
    login_required = common.login_required(ctx)

    def details(values):
        name = values.get('name', '')
        size = int(values.get('size', -1))
        if size < 0:
            raise ValueError('Invalid size')
        target = destination(values.get('dir', ''), name)
        return target, part_path(target, name, size, values.get('modified', '')), size

    @ctx.app.route('/api/upload/status')
    @login_required
    def upload_status():
        try:
            _, part, _ = details(request.args)
            return jsonify({'success': True, 'offset': os.path.getsize(part) if os.path.exists(part) else 0})
        except (OSError, ValueError) as error:
            return jsonify({'success': False, 'error': str(error)}), 400

    @ctx.app.route('/api/upload/chunk', methods=['POST'])
    @login_required
    def upload_chunk():
        try:
            target, part, size = details(request.form)
            offset = int(request.form.get('offset', 0))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if offset != have:
                return jsonify({'success': False, 'offset': have, 'error': 'Wrong offset'}), 409
            data = request.files['chunk'].read()
            if have + len(data) > size:
                return jsonify({'success': False, 'error': 'Too much data'}), 400
            with open(part, 'ab') as file:
                file.write(data)
            have += len(data)
            if have == size:
                os.replace(part, target)
            return jsonify({'success': True, 'offset': have, 'done': have == size})
        except (KeyError, OSError, ValueError) as error:
            return jsonify({'success': False, 'error': str(error)}), 400
