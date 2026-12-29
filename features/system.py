"""Manage running processes and systemd services."""
import os
import re
import shutil
import subprocess

import psutil
from flask import flash, redirect, render_template, request, url_for

from features import common

SERVICE_NAME = re.compile(r'[A-Za-z0-9@_.\\:][A-Za-z0-9@_.\\:-]*\.service')
ACTIONS = ('start', 'stop', 'restart')


def processes(query=''):
    found = []
    for process in psutil.process_iter(['pid', 'name', 'username', 'memory_info', 'cpu_percent', 'cmdline']):
        info = process.info
        command = ' '.join(info['cmdline'] or []) or info['name'] or ''
        if query.lower() in command.lower() or query == str(info['pid']):
            found.append({'pid': info['pid'], 'name': info['name'], 'user': info['username'],
                          'memory': info['memory_info'].rss if info['memory_info'] else 0,
                          'cpu': info['cpu_percent'] or 0.0, 'command': command[:200]})
    return sorted(found, key=lambda item: item['memory'], reverse=True)[:150]


def services():
    if not shutil.which('systemctl'):
        return None
    result = subprocess.run(['systemctl', 'list-units', '--type=service', '--all', '--plain', '--no-legend',
                             '--no-pager'], capture_output=True, text=True, timeout=20)
    if result.returncode != 0:
        return None
    found = []
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) >= 4:
            found.append({'name': fields[0], 'active': fields[2], 'state': fields[3],
                          'description': fields[4] if len(fields) > 4 else ''})
    return found


def register(ctx):
    login_required = common.login_required(ctx)

    @ctx.app.route('/processes')
    @login_required
    def processes_page():
        query = request.args.get('q', '')
        return render_template('processes.html', processes=processes(query), query=query, own=os.getpid())

    @ctx.app.route('/processes/kill', methods=['POST'])
    @login_required
    def kill_process():
        try:
            pid = int(request.form.get('pid', ''))
            if pid in (0, 1, os.getpid()) or pid < 0:
                raise ValueError('This process cannot be stopped from here')
            process = psutil.Process(pid)
            process.kill() if request.form.get('force') else process.terminate()
            flash(f'Signal sent to process {pid}.', 'success')
        except (ValueError, psutil.Error) as error:
            flash(str(error), 'danger')
        return redirect(url_for('processes_page', q=request.form.get('q', '')))

    @ctx.app.route('/services')
    @login_required
    def services_page():
        return render_template('services.html', services=services())

    @ctx.app.route('/services/action', methods=['POST'])
    @login_required
    def service_action():
        name = request.form.get('name', '')
        action = request.form.get('action', '')
        if not SERVICE_NAME.fullmatch(name) or action not in ACTIONS:
            flash('Invalid service or action.', 'danger')
        else:
            result = subprocess.run(['systemctl', '--no-block', action, '--', name],
                                    capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                flash(f'{action} requested for {name}.', 'success')
            else:
                flash(result.stderr.strip() or 'The command failed.', 'danger')
        return redirect(url_for('services_page'))
