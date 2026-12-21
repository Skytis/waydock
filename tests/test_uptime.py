import unittest

from obs_uptime import StreamClock


class UptimeTests(unittest.TestCase):
    def setUp(self):
        self.time = 1000.0
        self.clock = StreamClock(lambda: self.time)

    def test_observed_start_is_independent_of_track_rate(self):
        for rate in (1, 3.5, 4, 5):
            with self.subTest(rate=rate):
                self.setUp()
                self.clock.update(False, 0)
                self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
                self.time += 3600
                self.assertEqual(self.clock.update(True, rate * 3600000)['text'], '01:00:00')

    def test_join_midstream_calibrates_regular_and_enhanced(self):
        for rate in (1, 3.5, 4, 4.2):
            with self.subTest(rate=rate):
                self.setUp()
                self.assertEqual(self.clock.update(True, 3600000 * rate)['text'], 'Measuring…')
                for i in range(1, 61):
                    self.time = 1000 + i
                    result = self.clock.update(True, (3600 + i) * rate * 1000)
                self.assertAlmostEqual(result['seconds'], 3660, delta=1)
                self.assertAlmostEqual(result['rate'], rate)
                self.assertTrue(result['text'].startswith('≈ '))
                # Later track-rate changes must not speed up the local clock.
                self.time += 3600
                result = self.clock.update(True, 999999999)
                self.assertAlmostEqual(result['seconds'], 7260, delta=1)

    def test_delayed_duplicate_started_event_does_not_reset_clock(self):
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 10
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.assertEqual(self.clock.update(True, 40000)['seconds'], 10)

    def test_started_event_after_first_active_poll_replaces_unknown_start(self):
        self.clock.update(True, 400)
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 5
        self.assertEqual(self.clock.update(True, 20400)['seconds'], 5)

    def test_stop_and_start_resets(self):
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 3600
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STOPPED')
        self.assertEqual(self.clock.result()['text'], '–')
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 10
        self.assertEqual(self.clock.update(True, 40000)['text'], '00:00:10')

    def test_missed_start_event_polling_fallback(self):
        self.clock.update(False, 0)
        self.time += 100
        self.clock.update(True, 4000)
        self.time += 5
        self.assertEqual(self.clock.update(True, 24000)['seconds'], 5)

    def test_start_while_disconnected_is_not_an_observed_start(self):
        self.clock.update(False, 0)
        self.clock.disconnect()
        self.time += 3600
        self.assertEqual(self.clock.update(True, 14400000)['text'], 'Measuring…')

    def test_multiple_panels_do_not_prevent_calibration(self):
        for i in range(241):
            self.time = 1000 + i / 4
            self.clock.update(True, (3600 + i / 4) * 4000)
        self.assertTrue(self.clock.calibrated)
        self.assertAlmostEqual(self.clock.result()['seconds'], 3660, delta=1)

    def test_reconnect_frame_counter_reset_keeps_observed_start(self):
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 100
        self.clock.update(True, 400000)
        self.time += 20
        self.clock.update(True, 0, reconnecting=True)
        self.time += 10
        self.assertEqual(self.clock.update(True, 40000)['seconds'], 130)

    def test_missed_restart_during_disconnect_recalibrates(self):
        self.clock.event('OBS_WEBSOCKET_OUTPUT_STARTED')
        self.time += 100
        self.clock.update(True, 400000)
        self.clock.disconnect()
        self.time += 60
        self.assertEqual(self.clock.update(True, 40000)['text'], 'Measuring…')

    def test_join_calibration_tolerates_transport_jitter(self):
        for i in range(61):
            self.time = 1000 + i + (0.003 if i % 2 else 0)
            result = self.clock.update(True, (3600 + i) * 4000)
        self.assertAlmostEqual(result['seconds'], 3660, delta=1)

    def test_offline_and_invalid_duration(self):
        self.assertEqual(self.clock.update(False, 0)['text'], '–')
        self.clock = StreamClock(lambda: self.time)
        self.assertEqual(self.clock.update(True, float('nan'))['text'], 'Measuring…')


if __name__ == '__main__':
    unittest.main()
