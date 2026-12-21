# SPDX-License-Identifier: GPL-3.0-or-later
"""XDG GlobalShortcuts portal, using a dedicated D-Bus connection and Qt thread.

Protocol: https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html
"""
import asyncio
import queue
import uuid

from PySide6.QtCore import QObject, QThread, Signal

BUS = 'org.freedesktop.portal.Desktop'
PATH = '/org/freedesktop/portal/desktop'
IFACE = 'org.freedesktop.portal.GlobalShortcuts'
APP_ID = 'org.waydock.Waydock'
ACTIONS = {
    'toggle': 'Hide / show Waydock',
    'next-page': 'Next page',
    'prev-page': 'Previous page',
    'next-profile': 'Next profile',
    'prev-profile': 'Previous profile',
}


class PortalClient:
    """Async protocol client; UI callbacks are delivered through Qt signals."""
    def __init__(self, router, action, status):
        from jeepney import DBusAddress, new_method_call
        self.router, self.action, self.status = router, action, status
        self.address = DBusAddress
        self.method = new_method_call
        self.session = None
        self.owner = None
        self.version = 1
        self.registry_note = ''

    async def call(self, interface, member, signature='', body=(), path=PATH, bus=BUS):
        from jeepney import MessageType, HeaderFields
        reply = await asyncio.wait_for(self.router.send_and_get_reply(
            self.method(self.address(path, bus_name=bus, interface=interface), member, signature, body)), 3)
        if reply.header.message_type == MessageType.error:
            raise RuntimeError(str(reply.header.fields.get(HeaderFields.error_name)) + ': ' + str(reply.body))
        return reply.body

    async def add_match(self, rule):
        await self.call('org.freedesktop.DBus', 'AddMatch', 's', (rule,),
                        path='/org/freedesktop/DBus', bus='org.freedesktop.DBus')

    async def request(self, member, signature, body, options):
        from jeepney import MatchRule, HeaderFields
        token = 'waydock_' + uuid.uuid4().hex
        options['handle_token'] = ('s', token)
        sender = self.router.unique_name.lstrip(':').replace('.', '_')
        path = f'/org/freedesktop/portal/desktop/request/{sender}/{token}'
        rule = MatchRule(type='signal', sender=self.owner,
                         interface='org.freedesktop.portal.Request', member='Response')
        # Match/filter before calling: Response may precede the method reply.
        with self.router.filter(rule, bufsize=32) as responses:
            try:
                path, = await self.call(IFACE, member, signature, body)
                while True:
                    response = await responses.get()
                    if response.header.fields.get(HeaderFields.path) != path:
                        continue
                    code, results = response.body
                    if code:
                        raise RuntimeError('shortcut request cancelled' if code == 1 else 'shortcut request denied/failed')
                    return {k: v[1] for k, v in results.items()}
            except asyncio.CancelledError:
                try:
                    await self.call('org.freedesktop.portal.Request', 'Close', path=path)
                except Exception:
                    pass
                raise

    def bindings(self, shortcuts):
        bindings = ', '.join(f'{ACTIONS[sid]}: {props.get("trigger_description", ("s", "unassigned"))[1]}'
                             for sid, props in shortcuts if sid in ACTIONS)
        self.status('registered — ' + (bindings or 'no keys assigned') + self.registry_note)

    async def run(self, commands):
        from jeepney import MatchRule, HeaderFields
        # Must be the first portal call on this connection. Older portals may
        # lack Registry; sandboxed apps may be refused and already have an ID.
        try:
            await self.call('org.freedesktop.host.portal.Registry', 'Register', 'sa{sv}', (APP_ID, {}))
        except Exception as exc:
            self.registry_note = f' (app ID registration unavailable: {exc})'
        self.owner, = await self.call('org.freedesktop.DBus', 'GetNameOwner', 's', (BUS,),
                                     path='/org/freedesktop/DBus', bus='org.freedesktop.DBus')
        version, = await self.call('org.freedesktop.DBus.Properties', 'Get', 'ss', (IFACE, 'version'))
        self.version = version[1]
        await self.add_match(f"type='signal',sender='{self.owner}',path_namespace='/org/freedesktop/portal/desktop'")
        await self.add_match("type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='org.freedesktop.portal.Desktop'")
        signal_rule = MatchRule(type='signal')
        with self.router.filter(signal_rule, bufsize=128) as signals:
            try:
                self.status('waiting for desktop shortcut permission/configuration')
                options = {'session_handle_token': ('s', 'waydock_' + uuid.uuid4().hex)}
                result = await self.request('CreateSession', 'a{sv}', (options,), options)
                self.session = result['session_handle']
                options = {}
                shortcuts = [(sid, {'description': ('s', description)}) for sid, description in ACTIONS.items()]
                result = await self.request('BindShortcuts', 'oa(sa{sv})sa{sv}',
                                            (self.session, shortcuts, '', options), options)
                self.bindings(result.get('shortcuts', []))
                while True:
                    try:
                        command = commands.get_nowait()
                    except queue.Empty:
                        command = None
                    if command == 'configure':
                        if self.version >= 2:
                            await self.call(IFACE, 'ConfigureShortcuts', 'osa{sv}', (self.session, '', {}))
                        else:
                            self.status('registered — configure keys in your desktop shortcut settings (portal v1)')
                    try:
                        msg = await asyncio.wait_for(signals.get(), 0.2)
                    except asyncio.TimeoutError:
                        continue
                    fields = msg.header.fields
                    interface, member = fields.get(HeaderFields.interface), fields.get(HeaderFields.member)
                    if interface == 'org.freedesktop.DBus' and member == 'NameOwnerChanged' and msg.body[0] == BUS:
                        raise RuntimeError('desktop portal restarted; use Re-register global shortcuts')
                    if fields.get(HeaderFields.sender) != self.owner:
                        continue
                    if interface == 'org.freedesktop.portal.Session' and member == 'Closed' and fields.get(HeaderFields.path) == self.session:
                        raise RuntimeError('shortcut session closed; use Re-register global shortcuts')
                    if interface != IFACE or not msg.body or msg.body[0] != self.session:
                        continue
                    if member == 'Activated' and msg.body[1] in ACTIONS:
                        self.action(msg.body[1])
                    elif member == 'ShortcutsChanged':
                        self.bindings(msg.body[1])
            finally:
                if self.session:
                    try:
                        await self.call('org.freedesktop.portal.Session', 'Close', path=self.session)
                    except Exception:
                        pass
                    self.session = None


class PortalWorker(QThread):
    activated = Signal(str)
    status_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.commands = queue.Queue()

    def run(self):
        try:
            asyncio.run(self.main())
        except Exception as exc:
            self.status_changed.emit(f'unavailable — {exc}. Command shortcuts still work.')

    async def main(self):
        from jeepney.io.asyncio import open_dbus_router
        async with open_dbus_router() as router:
            client = PortalClient(router, self.activated.emit, self.status_changed.emit)
            task = asyncio.create_task(client.run(self.commands))
            try:
                while not task.done() and not self.isInterruptionRequested():
                    await asyncio.sleep(0.1)
                if not task.done():
                    task.cancel()
                await task
            except asyncio.CancelledError:
                pass
            finally:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass


class GlobalShortcuts(QObject):
    activated = Signal(str)
    status_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker = None
        self.enabled = True
        self.restart_pending = False
        self.status = 'not started'

    def set_status(self, text):
        self.status = text
        self.status_changed.emit(text)

    def start(self):
        if not self.enabled:
            self.set_status('disabled; command shortcuts still work')
            return
        if self.worker is not None:
            return
        self.set_status('connecting to desktop portal')
        self.worker = PortalWorker(self)
        self.worker.activated.connect(self.activated)
        self.worker.status_changed.connect(self.set_status)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if self.restart_pending:
            self.restart_pending = False
            self.start()

    def restart(self):
        if self.worker is None:
            self.start()
        else:
            self.restart_pending = True
            self.worker.requestInterruption()

    def configure(self):
        if self.worker is None:
            self.start()
        else:
            self.worker.commands.put('configure')

    def set_enabled(self, enabled):
        self.enabled = enabled
        if enabled:
            self.restart()
        else:
            self.restart_pending = False
            if self.worker:
                self.worker.requestInterruption()
            self.set_status('disabled; command shortcuts still work')

    def stop(self):
        self.restart_pending = False
        if self.worker:
            self.worker.requestInterruption()
            self.worker.wait()
