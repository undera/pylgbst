"""
The relay's read-only debug window: shows the frames passing between the hub and the relay's clients, sends nothing
"""
import asyncio
from typing import Awaitable

from pylgbst.aio.connection import Connection

from .tap import ObservedConnection, ObservedHub, TappedConnection
from .window import DebugWindow


class RelayWindow:
    def __init__(self):
        """:raises tk.TclError: there is no display to show it on"""
        self._window = DebugWindow(read_only=True)

    async def observe(self, connection: Connection) -> Connection:
        """Give the relay `connection`, a fresh link to the hub, through this: the window shows what passes it"""
        observed = ObservedConnection(connection.disconnected)
        hub = ObservedHub(observed)
        self._window.hub_view.show(hub)
        await hub.start()  # before any frame comes: the hub announces its devices just once

        def tap(outgoing: bool, frame: bytes) -> None:
            self._window.frame_log.show_frame(outgoing, frame)
            if outgoing:
                hub.on_outgoing(frame)
            else:
                observed.feed(frame)

        return TappedConnection(connection, tap)

    async def run(self, serving: Awaitable) -> None:
        """Run `serving` until the window is closed; close the window once `serving` ends"""
        task = asyncio.ensure_future(serving)
        try:
            await self._window.run(until=task)
        finally:
            task.cancel()
            await asyncio.wait([task])  # its cleanup still shows in the window
            self._window.destroy()
        if not task.cancelled():
            task.result()  # raises what ended it
