"""
What a port can report. No UI here.
"""
from typing import Dict

from pylgbst.aio.peripherals import Peripheral
from pylgbst.messages import MsgPortInfo, MsgPortInfoRequest, MsgPortModeInfo, MsgPortModeInfoRequest


async def input_modes(peripheral: Peripheral) -> Dict[int, str]:
    """Names of the port's input modes, by mode number"""
    hub, port = peripheral.hub, peripheral.port
    info = await hub.request(MsgPortInfoRequest(port, MsgPortInfoRequest.INFO_MODE_INFO))
    assert isinstance(info, MsgPortInfo)
    names = {}
    for mode in info.input_modes:
        name = await hub.request(MsgPortModeInfoRequest(port, mode, MsgPortModeInfoRequest.INFO_NAME))
        assert isinstance(name, MsgPortModeInfo)
        names[mode] = name.value
    return names
