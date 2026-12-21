# Copyright (C) 2026 Skytis
# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimize/restore this process's windows through KWin, without activation."""
import os
import tempfile
import uuid

from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage


class PlasmaUnavailable(RuntimeError):
    pass


class PlasmaToggle:
    def ensure_available(self):
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected() or not bus.interface().isServiceRegistered('org.kde.KWin').value():
            raise PlasmaUnavailable('Minimize / restore mode requires KDE Plasma (KWin). Use Hide window instead.')

    def call(self, path, interface, method, arguments):
        message = QDBusMessage.createMethodCall('org.kde.KWin', path, interface, method)
        message.setArguments(arguments)
        reply = QDBusConnection.sessionBus().call(message, QDBus.CallMode.Block, 2000)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            raise PlasmaUnavailable(f'KWin {method}: {reply.errorMessage()}')
        return reply.arguments()

    def run(self, restore=False):
        self.ensure_available()
        # KWin owns the minimized state. Derive toggle direction there too, so
        # restoring via the taskbar cannot leave Waydock's toggle out of sync.
        script = """
const windows = workspace.windowList().filter(w => w.pid === PID && w.minimizable);
const minimize = RESTORE ? false : windows.some(w => !w.minimized);
for (const window of windows) {
    window.minimized = minimize;
}
""".replace('PID', str(os.getpid())).replace('RESTORE', 'true' if restore else 'false')
        name = 'waydock-toggle-' + uuid.uuid4().hex
        with tempfile.NamedTemporaryFile(mode='w', suffix='.js', prefix='waydock-') as file:
            file.write(script)
            file.flush()
            script_id, = self.call('/Scripting', 'org.kde.kwin.Scripting', 'loadScript', [file.name, name])
            if script_id < 0:
                raise PlasmaUnavailable('KWin could not load the temporary minimize / restore helper.')
            try:
                self.call(f'/Scripting/Script{script_id}', 'org.kde.kwin.Script', 'run', [])
            finally:
                self.call('/Scripting', 'org.kde.kwin.Scripting', 'unloadScript', [name])
