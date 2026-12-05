"""
Frame tap on a connection, and the text form of a frame. No UI here.
"""
import logging
from typing import Callable

from pylgbst.aio.connection import Connection, FrameHandler
from pylgbst.messages import MsgPortValueCombined, MsgPortValueSingle, decode_upstream, payload_offset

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
