"""Optional features, each in its own module. register() wires them into the app."""
from types import SimpleNamespace

from features import backups, downloads, search, security, shares, system, terminal, trash, uploads


def register(app, socketio, **context):
    ctx = SimpleNamespace(app=app, socketio=socketio, **context)
    for module in (trash, shares, search, uploads, security, downloads, system, backups, terminal):
        module.register(ctx)
