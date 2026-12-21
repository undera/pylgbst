"""
Frame tap on a connection, a hub model fed by tapped frames, and the text form of a frame. No UI here.
"""
import asyncio
import logging
from typing import Callable, Dict, Optional, Tuple

from pylgbst.aio.connection import Connection, FrameHandler
from pylgbst.aio.hub import Hub
from pylgbst.aio.peripherals import DATASET_SIZES, CombinedMode
from pylgbst.messages import (
    MsgPortInputFmtSetupCombined, MsgPortInputFmtSingle, MsgPortModeInfo, MsgPortModeInfoRequest,
    MsgPortValueCombined, MsgPortValueSingle, decode_upstream, payload_offset,
)

log = logging.getLogger(__name__)

FrameTap = Callable[[bool, bytes], None]  # (outgoing, frame)

_PORT_VALUE_TYPES = (MsgPortValueSingle.TYPE, MsgPortValueCombined.TYPE)


class TappedConnection(Connection):
    """Passes frames through to `inner`, showing each to `tap` on its way"""

    def __init__(self, inner: Connection, tap: FrameTap):
        super().__init__()
        self.disconnected = inner.disconnected
        self._inner = inner
        self._tap = tap

    async def start(self, on_frame: FrameHandler) -> None:
        def tapped(frame: bytes) -> None:
            self._tap(False, frame)
            on_frame(frame)

        await self._inner.start(tapped)

    async def write(self, frame: bytes) -> None:
        self._tap(True, frame)
        await self._inner.write(frame)

    async def disconnect(self) -> None:
        await self._inner.disconnect()


class ObservedConnection(Connection):
    """Frames of a hub someone else talks to, as `feed()` gets them; it takes no writes"""

    def __init__(self, disconnected: asyncio.Event):
        super().__init__()
        self.disconnected = disconnected
        self._on_frame: Optional[FrameHandler] = None

    async def start(self, on_frame: FrameHandler) -> None:
        self._on_frame = on_frame

    def feed(self, frame: bytes) -> None:
        self._on_frame(frame)

    async def write(self, frame: bytes) -> None:
        raise RuntimeError("Read-only connection, not sent: %s" % frame.hex())

    async def disconnect(self) -> None:
        """Whoever talks to the hub holds the link, not the observer"""


class ObservedHub(Hub):
    """
    The state of a hub someone else drives, kept from the frames passing both ways.
    Its peripherals decode values in the formats the driver set up and the hub confirmed.
    """

    def __init__(self, connection: ObservedConnection):
        super().__init__(connection)
        self._dataset_sizes: Dict[Tuple[int, int], int] = {}  # (port, mode) -> as the hub told the driver
        self.add_message_handler(MsgPortInputFmtSingle, self._on_input_format)
        self.add_message_handler(MsgPortModeInfo, self._on_mode_info)

    def on_outgoing(self, frame: bytes) -> None:
        """A frame the driver sends: its combined mode setup tells how to read the values to come"""
        offset = payload_offset(frame)
        payload = frame[offset:]  # port, subcommand, combination, (mode << 4 | dataset) per entry
        setup = MsgPortInputFmtSetupCombined
        if frame[offset - 1] != setup.TYPE or payload[1] != setup.SUB_SET_MODES:
            return
        port, entries = payload[0], [(byte >> 4, byte & 0x0F) for byte in payload[3:]]
        peripheral = self.peripherals.get(port)
        sizes = [self._dataset_sizes.get((port, mode)) for mode, _ in entries]
        if peripheral is None or None in sizes:
            log.info("Combined values of port 0x%x stay undecoded: no device or value format known for %r",
                     port, entries)
            return
        peripheral.combined_mode = CombinedMode(tuple(sorted({mode for mode, _ in entries})), entries, sizes)

    def _on_input_format(self, msg: MsgPortInputFmtSingle) -> None:
        """Comes for a single mode, as well as for combined mode's lock and reset"""
        peripheral = self.peripherals.get(msg.port)
        if peripheral:
            peripheral.port_mode = msg
            peripheral.combined_mode = None

    def _on_mode_info(self, msg: MsgPortModeInfo) -> None:
        if msg.info_type == MsgPortModeInfoRequest.INFO_VALUE_FORMAT:
            self._dataset_sizes[(msg.port, msg.mode)] = DATASET_SIZES[msg.value["type"]]


def is_port_value(frame: bytes) -> bool:
    return frame[payload_offset(frame) - 1] in _PORT_VALUE_TYPES


def describe_frame(outgoing: bool, frame: bytes) -> str:
    """Hex of the frame; frames from the hub come with their decoded messages"""
    if outgoing:
        return "-> " + frame.hex()
    try:
        decoded = ", ".join(repr(msg) for msg in decode_upstream(frame))
    except Exception as exc:  # whatever the decoder chokes on is exactly what a debug tool has to show
        log.debug("Undecodable frame %s: %r", frame.hex(), exc)
        decoded = "undecodable: %r" % exc
    return "<- %s  %s" % (frame.hex(), decoded)
