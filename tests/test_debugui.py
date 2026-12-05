import asyncio
import unittest

from pylgbst.aio.hub import Hub
from pylgbst.debugui.modes import input_modes
from pylgbst.debugui.tap import TappedConnection, describe_frame, is_port_value

from .test_aio_hub import AnnouncingConnection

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
