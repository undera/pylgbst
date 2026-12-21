import asyncio
import unittest
from contextlib import aclosing

from pylgbst.aio.hub import Hub, MoveHub
from pylgbst.aio.peripherals import EncodedMotor
from pylgbst.debugui.modes import input_modes
from pylgbst.debugui.tap import ObservedConnection, ObservedHub, TappedConnection, describe_frame, is_port_value
from pylgbst.messages import decode_upstream

from .test_aio_hub import AnnouncingConnection, combined_mode_connection

ATTACH_MOTOR_A = '0f0004000127000000001000000010'


class TapTest(unittest.IsolatedAsyncioTestCase):
    async def test_frames_pass_through_and_are_shown(self):
        inner = AnnouncingConnection([ATTACH_MOTOR_A])
        seen, received = [], []
        tapped = TappedConnection(inner, lambda outgoing, frame: seen.append((outgoing, frame.hex())))
        await tapped.start(received.append)
        await tapped.write(bytes.fromhex('0500010605'))
        await asyncio.sleep(0)
        self.assertEqual([bytes.fromhex(ATTACH_MOTOR_A)], received)
        self.assertEqual([bytes.fromhex('0500010605')], inner.written)
        self.assertEqual([(True, '0500010605'), (False, ATTACH_MOTOR_A)], seen)

    async def test_disconnect_is_the_inner_one(self):
        inner = AnnouncingConnection([])
        tapped = TappedConnection(inner, lambda outgoing, frame: None)
        await tapped.disconnect()
        self.assertTrue(tapped.disconnected.is_set())

    def test_describe(self):
        self.assertEqual("-> 0500010605", describe_frame(True, bytes.fromhex('0500010605')))
        self.assertRegex(describe_frame(False, bytes.fromhex('050082000a')), r"^<- 050082000a  MsgPortOutputFeedback\(")
        self.assertIn("undecodable", describe_frame(False, bytes.fromhex('0400ee00')))

    def test_port_value_frames(self):
        self.assertTrue(is_port_value(bytes.fromhex('0800450001000000')))
        self.assertFalse(is_port_value(bytes.fromhex('050082000a')))


class ObservedHubTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = ObservedConnection(asyncio.Event())
        self.hub = ObservedHub(self.conn)
        await self.hub.start()

    async def test_follows_the_formats_the_hub_confirms(self):
        self.conn.feed(bytes.fromhex(ATTACH_MOTOR_A))
        self.conn.feed(bytes.fromhex('0a004700020100000001'))  # port A in mode 2 (angle), updates on
        motor = self.hub.peripherals[0]
        value, = decode_upstream(bytes.fromhex('080045005a000000'))
        self.assertEqual(2, motor.port_mode.mode)
        self.assertEqual((90,), motor.decode_port_data(value))

    async def test_follows_a_combined_mode_setup(self):
        conn = combined_mode_connection()
        observed = ObservedConnection(conn.disconnected)
        watcher = ObservedHub(observed)
        await watcher.start()

        def tap(outgoing, frame):
            if outgoing:
                watcher.on_outgoing(frame)
            else:
                observed.feed(frame)

        async with MoveHub(TappedConnection(conn, tap), request_timeout=0.2) as hub:
            motor = watcher.peripherals[0]
            async with aclosing(hub.motor_A.values((EncodedMotor.SENSOR_ANGLE, EncodedMotor.SENSOR_SPEED))) as values:
                async for driver_got in values:
                    combined = motor.combined_mode
                    self.assertTrue(combined.is_complete())
                    seen = {mode: motor.decode_mode_data(mode, combined.mode_data(mode)) for mode in combined.modes}
                    expected = {EncodedMotor.SENSOR_ANGLE: driver_got[:1], EncodedMotor.SENSOR_SPEED: driver_got[1:]}
                    self.assertEqual(expected, seen)
                    break
            self.assertIsNone(motor.combined_mode)  # reset once unsubscribed

    async def test_sends_nothing(self):
        self.conn.feed(bytes.fromhex(ATTACH_MOTOR_A))
        with self.assertRaises(RuntimeError):
            await self.hub.peripherals[0].get_sensor_data(2)


class ModesTest(unittest.IsolatedAsyncioTestCase):
    async def test_input_modes(self):
        conn = AnnouncingConnection([ATTACH_MOTOR_A])
        conn.replies = {
            '0500210001': ['0b004300010f0306000700'],  # input modes 1 and 2
            '060022000100': ['1100440001005350454544000000000000'],
            '060022000200': ['110044000200414e474c45000000000000'],
        }
        hub = Hub(conn, request_timeout=0.2)
        async with hub:
            await asyncio.sleep(0)
            self.assertEqual({1: "SPEED", 2: "ANGLE"}, await input_modes(hub.peripherals[0]))
