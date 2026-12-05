import argparse
import asyncio
import logging
import tkinter as tk
from tkinter import ttk

from pylgbst.aio.ble import connect
from pylgbst.aio.connection import Connection
from pylgbst.aio.hub import Hub

from .tap import TappedConnection
from .window import FrameLog, HubView

log = logging.getLogger(__name__)

UI_TICK = 0.02  # seconds between rounds of window events


async def run(connection: Connection) -> None:
    """Show the window for the hub behind `connection` until it is closed"""
    root = tk.Tk()
    root.title("pylgbst debug")
    root.geometry("1400x800")
    closed = asyncio.Event()
    root.protocol("WM_DELETE_WINDOW", closed.set)

    panes = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
    panes.pack(fill=tk.BOTH, expand=True)
    frame_log = FrameLog(panes)
    hub = Hub(TappedConnection(connection, frame_log.show_frame))
    hub_view = HubView(panes, hub, frame_log)  # before the hub starts: it announces its devices just once
    panes.add(hub_view, weight=1)
    panes.add(frame_log, weight=1)

    try:
        async with hub:
            try:
                while not closed.is_set():
                    root.update()
                    await asyncio.sleep(UI_TICK)
            finally:
                hub_view.close()
    finally:
        root.destroy()


async def _main(args: argparse.Namespace) -> None:
    await run(await connect(hub_mac=args.mac, hub_name=args.name))


def main():
    parser = argparse.ArgumentParser(prog="python3 -m pylgbst.debugui", description="Debug window for a hub")
    parser.add_argument('--mac', help="hub address")
    parser.add_argument('--name', help="hub advertised name; with neither given, any LEGO hub matches")
    parser.add_argument('--debug', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    try:
        asyncio.run(_main(args))
    except KeyboardInterrupt:
        log.info("Stopped")


if __name__ == '__main__':
    main()
