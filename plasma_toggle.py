# Copyright (C) 2026 Skytis
# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimize/restore this process's windows through KWin, without activation."""
from contextlib import ExitStack
import os
import tempfile
import uuid
import xml.etree.ElementTree as ET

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
        self._run_script(script)

    def _run_script(self, script):
        # KWin can assign IDs by script count. After another script unloads,
        # the next ID may still belong to a running script on D-Bus.
        xml, = self.call('/Scripting', 'org.freedesktop.DBus.Introspectable', 'Introspect', [])
        try:
            occupied = {node.get('name') for node in ET.fromstring(xml).findall('node')}
        except ET.ParseError as exc:
            raise PlasmaUnavailable('Could not read the list of KWin scripts.') from exc

        with tempfile.NamedTemporaryFile(mode='w', suffix='.js', prefix='waydock-') as file, ExitStack() as cleanup:
            file.write(script)
            file.flush()
            # Keep skipped copies loaded until we get a free ID. Unloading
            # immediately would let KWin return the same occupied ID again.
            for _ in range(len(occupied) + 1):
                name = 'waydock-toggle-' + uuid.uuid4().hex
                script_id, = self.call('/Scripting', 'org.kde.kwin.Scripting', 'loadScript', [file.name, name])
                if script_id < 0:
                    raise PlasmaUnavailable('KWin could not load the temporary minimize / restore helper.')
                cleanup.callback(self.call, '/Scripting', 'org.kde.kwin.Scripting', 'unloadScript', [name])
                if f'Script{script_id}' not in occupied:
                    self.call(f'/Scripting/Script{script_id}', 'org.kde.kwin.Script', 'run', [])
                    return
            raise PlasmaUnavailable('KWin could not assign a free script ID for minimize / restore.')
