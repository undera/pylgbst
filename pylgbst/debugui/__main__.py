import argparse
import asyncio
import logging

from pylgbst.aio.ble import connect
from pylgbst.aio.connection import Connection
from pylgbst.aio.hub import Hub

from .tap import TappedConnection
from .window import DebugWindow

log = logging.getLogger(__name__)


async def run(connection: Connection) -> None:
    """Show the window for the hub behind `connection` until it is closed"""
    window = DebugWindow(read_only=False)
    try:
        hub = Hub(TappedConnection(connection, window.frame_log.show_frame))
        window.hub_view.show(hub)
        async with hub:
            await window.run()
    finally:
        window.destroy()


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
