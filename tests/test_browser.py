"""Smoke-test the actual embedded OBS page and Qt bridge with a fake OBS."""
import json
import os
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QUrl
from PySide6.QtNetwork import QHostAddress
from PySide6.QtQml import QJSEngine
from PySide6.QtWebSockets import QWebSocketServer
from PySide6.QtWidgets import QApplication

import waydock
from global_shortcuts import GlobalShortcuts


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='waydock-test-')
        os.environ['XDG_CONFIG_HOME'] = cls.tmp.name
        os.environ['XDG_DATA_HOME'] = cls.tmp.name
        os.environ['XDG_CACHE_HOME'] = cls.tmp.name
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setApplicationName('waydock-test')
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cls.tmp.name)
        waydock.SOCK = os.path.join(cls.tmp.name, 'control.sock')

    @classmethod
    def tearDownClass(cls):
        cls.app.processEvents()
        cls.tmp.cleanup()

    def wait(self, predicate, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail('Timed out waiting for Qt/browser state: ' + str(list(waydock.LOG)))

    def evaluate(self, page, expression):
        result = []
        page.runJavaScript(expression, 0, lambda v: result.append(v))
        self.wait(lambda: bool(result))
        return result[0]

    def test_chat_emotes_are_scoped_to_chat_popouts(self):
        script = waydock.chat_emote_script('window.bundleSource = document.currentScript.src;')
        routes = [
            ('https://www.twitch.tv/popout/example/chat?popout=', True),
            ('https://dashboard.twitch.tv/popout/u/example/stream-manager/chat?uuid=example', True),
            ('https://www.youtube.com/live_chat?v=example&is_popout=1', True),
            ('https://studio.youtube.com/live_chat?is_popout=1&v=example', True),
            ('https://accounts.google.com/ServiceLogin', False),
            ('https://dashboard.twitch.tv/popout/u/example/stream-manager/activity-feed', False),
            ('https://www.youtube.com/live_chat_replay?v=example', False),
            ('https://www.twitch.tv.example.org/popout/example/chat', False),
            ('http://www.twitch.tv/popout/example/chat', False),
        ]
        for address, expected in routes:
            with self.subTest(address=address):
                url = QUrl(address)
                self.assertEqual(waydock.is_chat_popout(url), expected)
                engine = QJSEngine()
                origin = f'{url.scheme()}://{url.host()}'
                location = json.dumps(dict(origin=origin, pathname=url.path()))
                setup = engine.evaluate(f"""
                    var location = {location};
                    var document = {{}}, window = {{}};
                    window.top = window;
                    var localStorage = {{getItem: () => null, setItem: (key, value) => window.settings = JSON.parse(value)}};
                """)
                self.assertFalse(setup.isError(), setup.toString())
                result = engine.evaluate(script.sourceCode())
                self.assertFalse(result.isError(), result.toString())
                self.assertEqual(engine.evaluate('Boolean(window.bundleSource)').toBool(), expected)
                self.assertTrue(engine.evaluate('document.currentScript === undefined').toBool())
                if expected:
                    self.assertEqual(engine.evaluate('window.bundleSource').toString(), waydock.BETTERTTV_URL)
                    self.assertEqual(engine.evaluate('window.settings.emotes[0]').toInt(), 55)
                    self.assertTrue(engine.evaluate('window.settings.emoteMenu === 0 && !window.settings.emoteAutocomplete').toBool())

    def test_obs_websocket_bridge_and_profile_reload(self):
        server = QWebSocketServer('fake OBS', QWebSocketServer.SslMode.NonSecureMode)
        server.setSupportedSubprotocols(['obswebsocket.json'])
        self.assertTrue(server.listen(QHostAddress.SpecialAddress.LocalHost, 0))
        peers = []
        messages = []
        active = [False]

        def send(peer, op, data):
            peer.sendTextMessage(json.dumps({'op': op, 'd': data}))

        def received(peer, message):
            msg = json.loads(message)
            messages.append(msg)
            if msg['op'] == 1:
                send(peer, 2, {'negotiatedRpcVersion': 1})
            elif msg['op'] == 6:
                d = msg['d']
                responses = {
                    'GetVideoSettings': {'fpsNumerator': 60, 'fpsDenominator': 1},
                    'GetVersion': {'obsVersion': 'test', 'obsWebSocketVersion': '5', 'platform': 'test'},
                    'GetStats': dict(activeFps=60, averageFrameRenderTime=1, cpuUsage=1, memoryUsage=100,
                                     availableDiskSpace=10000, renderSkippedFrames=0, renderTotalFrames=100,
                                     outputSkippedFrames=0, outputTotalFrames=100),
                    'GetStreamStatus': dict(outputActive=active[0], outputDuration=14400000 if active[0] else 0,
                                            outputReconnecting=False, outputBytes=1000, outputSkippedFrames=0,
                                            outputTotalFrames=100, outputCongestion=0),
                }
                send(peer, 7, dict(requestId=d['requestId'], requestStatus={'result': True},
                                   responseData=responses.get(d['requestType'], {})))

        def connected():
            peer = server.nextPendingConnection()
            peers.append(peer)
            peer.textMessageReceived.connect(lambda m, peer=peer: received(peer, m))
            send(peer, 0, {'rpcVersion': 1})

        server.newConnection.connect(connected)
        cfg = waydock.default_config()
        cfg['portal_shortcuts'] = False
        cfg['profiles'][0]['panels'] = cfg['profiles'][0]['panels'][:1]
        cfg['obs']['url'] = f'ws://127.0.0.1:{server.serverPort()}'
        window = waydock.Dashboard(cfg, reset=True)
        window.show()
        try:
            self.wait(lambda: bool(peers))
            clock = window.obs_clocks[cfg['obs']['url']]
            page = window.docks[0].widget().page()
            try:
                self.wait(lambda: clock.active is False)
            except AssertionError:
                self.fail('OBS messages: ' + repr(messages) + '\nBrowser: ' + str(self.evaluate(page, 'JSON.stringify(window.__diag)')))
            active[0] = True
            send(peers[-1], 5, {'eventType': 'StreamStateChanged', 'eventData':
                                {'outputState': 'OBS_WEBSOCKET_OUTPUT_STARTED', 'outputActive': True}})
            self.wait(lambda: clock.start is not None)
            original_start = clock.start
            page = window.docks[0].widget().page()
            self.wait(lambda: self.evaluate(page, 'JSON.stringify(window.__diag.uptime||{})') != '{}')
            # Force a fresh tick and await its completion in the browser.
            self.evaluate(page, 'tick()')
            self.wait(lambda: 'observed start' in self.evaluate(page, 'JSON.stringify(window.__diag.uptime||{})'))
            result = json.loads(self.evaluate(page, 'JSON.stringify(window.__diag.uptime)'))
            self.assertLess(result['seconds'], 10)
            self.assertNotIn('04:00:00', self.evaluate(page, "document.getElementById('st').innerText"))
            window.reload_panels()
            self.wait(lambda: len(peers) >= 2)
            self.assertIs(window.obs_clocks[cfg['obs']['url']], clock)
            self.assertEqual(clock.start, original_start)
        finally:
            window.shortcuts.stop()
            window.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            server.close()

    def test_unavailable_bus_falls_back_and_disabled_does_not_start(self):
        old = os.environ.get('DBUS_SESSION_BUS_ADDRESS')
        os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=' + self.tmp.name + '/missing.sock'
        shortcuts = GlobalShortcuts()
        try:
            shortcuts.start()
            self.wait(lambda: shortcuts.worker is None)
            self.assertIn('unavailable', shortcuts.status)
            self.assertIn('Command shortcuts still work', shortcuts.status)
            shortcuts.set_enabled(False)
            shortcuts.start()
            self.assertIsNone(shortcuts.worker)
            self.assertIn('disabled', shortcuts.status)
        finally:
            shortcuts.stop()
            if old is None:
                os.environ.pop('DBUS_SESSION_BUS_ADDRESS', None)
            else:
                os.environ['DBUS_SESSION_BUS_ADDRESS'] = old


if __name__ == '__main__':
    unittest.main()
