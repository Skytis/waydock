"""Exercise real D-Bus messages against a fake portal on an isolated bus."""
import asyncio
import contextlib
import queue
import shutil
import subprocess
import unittest

from jeepney import DBusAddress, HeaderFields, MatchRule, new_error, new_method_call, new_method_return, new_signal
from jeepney.io.asyncio import open_dbus_router

from global_shortcuts import ACTIONS, APP_ID, BUS, IFACE, PATH, PortalClient


class FakePortal:
    def __init__(self, router):
        self.router = router
        self.calls = []
        self.sessions = []
        self.cancel = False
        self.pending = False
        self.version = 2
        self.register_error = False
        self.missing_interface = False
        self.bindings = [(sid, {'trigger_description': ('s', 'Ctrl+Alt+F1')}) for sid in ACTIONS]

    async def signal(self, interface, member, signature, body, path=PATH):
        await self.router.send(new_signal(DBusAddress(path, interface=interface), member, signature, body))

    async def serve(self, messages):
        while True:
            msg = await messages.get()
            member = msg.header.fields[HeaderFields.member]
            self.calls.append(member)
            if member == 'Get' and self.missing_interface:
                await self.router.send(new_error(msg, 'org.freedesktop.DBus.Error.UnknownInterface'))
                continue
            if member == 'Register' and self.register_error:
                await self.router.send(new_error(msg, 'org.freedesktop.DBus.Error.UnknownInterface'))
                continue
            if member == 'Register':
                assert msg.body == (APP_ID, {})
                reply = new_method_return(msg)
            elif member == 'Get':
                reply = new_method_return(msg, 'v', (('u', self.version),))
            elif member in ('CreateSession', 'BindShortcuts'):
                options = msg.body[-1]
                sender = msg.header.fields[HeaderFields.sender].lstrip(':').replace('.', '_')
                token = options['handle_token'][1]
                path = f'/org/freedesktop/portal/desktop/request/{sender}/{token}'
                if member == 'CreateSession':
                    session = '/org/freedesktop/portal/desktop/session/' + sender + '/' + options['session_handle_token'][1]
                    self.sessions.append(session)
                    results = {'session_handle': ('s', session)}
                else:
                    assert msg.body[0] == self.sessions[-1]
                    assert set(sid for sid, _ in msg.body[1]) == set(ACTIONS)
                    results = {'shortcuts': ('a(sa{sv})', self.bindings)}
                # Deliberately emit before the method reply (a real portal race).
                if not self.pending:
                    await self.signal('org.freedesktop.portal.Request', 'Response', 'ua{sv}',
                                      (1 if self.cancel and member == 'BindShortcuts' else 0, results), path)
                reply = new_method_return(msg, 'o', (path,))
            else:
                reply = new_method_return(msg)
            await self.router.send(reply)


@unittest.skipUnless(shutil.which('dbus-daemon'), 'requires dbus-daemon')
class PortalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bus = subprocess.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1', '--nopidfile'],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        address = self.bus.stdout.readline().strip()
        if not address:
            _, error = self.bus.communicate(timeout=3)
            raise RuntimeError('Cannot start private D-Bus: ' + error)
        self.contexts = contextlib.AsyncExitStack()
        service = await self.contexts.enter_async_context(open_dbus_router(bus=address))
        self.filter = service.filter(MatchRule(type='method_call'), bufsize=64)
        messages = self.filter.__enter__()
        await service.send_and_get_reply(new_method_call(
            DBusAddress('/org/freedesktop/DBus', bus_name='org.freedesktop.DBus', interface='org.freedesktop.DBus'),
            'RequestName', 'su', (BUS, 0)))
        self.fake = FakePortal(service)
        self.server = asyncio.create_task(self.fake.serve(messages))
        router = await self.contexts.enter_async_context(open_dbus_router(bus=address))
        self.actions, self.statuses = [], []
        self.client = PortalClient(router, self.actions.append, self.statuses.append)
        self.commands = queue.Queue()
        self.task = None

    async def asyncTearDown(self):
        for task in (self.task, self.server):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, RuntimeError):
                    await task
        self.filter.__exit__(None, None, None)
        await self.contexts.aclose()
        self.bus.terminate()
        self.bus.communicate(timeout=3)

    async def until(self, predicate):
        async with asyncio.timeout(3):
            while not predicate():
                if self.task and self.task.done():
                    await self.task
                await asyncio.sleep(0.01)

    async def start(self):
        self.task = asyncio.create_task(self.client.run(self.commands))
        await self.until(lambda: any(s.startswith('registered') for s in self.statuses))

    async def test_registration_activation_changes_configure_and_cleanup(self):
        await self.start()
        self.assertEqual(self.fake.calls[:4], ['Register', 'Get', 'CreateSession', 'BindShortcuts'])
        session = self.client.session
        await self.fake.signal(IFACE, 'Activated', 'osta{sv}', (session, 'toggle', 1, {}))
        await self.fake.signal(IFACE, 'Activated', 'osta{sv}', (session, 'unknown', 2, {}))
        await self.fake.signal(IFACE, 'Activated', 'osta{sv}', ('/wrong/session', 'next-page', 3, {}))
        await self.until(lambda: len(self.actions) == 1)
        self.assertEqual(self.actions, ['toggle'])
        await self.fake.signal(IFACE, 'ShortcutsChanged', 'oa(sa{sv})',
                               (session, [('toggle', {'trigger_description': ('s', 'Meta+F9')})]))
        await self.until(lambda: 'Meta+F9' in self.statuses[-1])
        self.commands.put('configure')
        await self.until(lambda: 'ConfigureShortcuts' in self.fake.calls)
        self.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.task
        self.assertIn('Close', self.fake.calls)

    async def test_cancelled_permission_closes_session(self):
        self.fake.cancel = True
        self.task = asyncio.create_task(self.client.run(self.commands))
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            await self.task
        self.assertIn('Close', self.fake.calls)

    async def test_stop_while_permission_request_pending_closes_request(self):
        self.fake.pending = True
        self.task = asyncio.create_task(self.client.run(self.commands))
        await self.until(lambda: 'CreateSession' in self.fake.calls)
        self.task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await self.task
        self.assertIn('Close', self.fake.calls)

    async def test_old_registry_and_v1_portal(self):
        self.fake.register_error = True
        self.fake.version = 1
        await self.start()
        self.assertIn('app ID registration unavailable', self.statuses[-1])
        self.commands.put('configure')
        await self.until(lambda: 'portal v1' in self.statuses[-1])
        self.assertNotIn('ConfigureShortcuts', self.fake.calls)

    async def test_session_closed(self):
        await self.start()
        await self.fake.signal('org.freedesktop.portal.Session', 'Closed', 'a{sv}', ({},), self.client.session)
        with self.assertRaisesRegex(RuntimeError, 'session closed'):
            await asyncio.wait_for(self.task, 3)

    async def test_missing_portal_interface_fails_without_hanging(self):
        self.fake.missing_interface = True
        self.task = asyncio.create_task(self.client.run(self.commands))
        with self.assertRaisesRegex(RuntimeError, 'UnknownInterface'):
            await asyncio.wait_for(self.task, 3)
        self.assertNotIn('BindShortcuts', self.fake.calls)


if __name__ == '__main__':
    unittest.main()
