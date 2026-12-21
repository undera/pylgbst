"""
The widgets: hub summary, a panel per attached device, the frame log, and the window holding them
"""
import asyncio
import logging
import time
import tkinter as tk
from struct import unpack
from tkinter import ttk
from typing import Awaitable, Callable, Dict, List, Optional, Set, Tuple

from pylgbst.aio.hub import Hub
from pylgbst.aio.peripherals import COLORS, EncodedMotor, LEDLight, LEDRGB, Motor, Peripheral, TrainMotor
from pylgbst.messages import (
    DevTypes, MsgHubAttachedIO, MsgHubProperties, MsgPortInputFmtCombined, MsgPortInputFmtSingle,
    MsgPortValueCombined, MsgPortValueSingle,
)
from pylgbst.utilities import usbyte, ushort

from .modes import input_modes
from .tap import describe_frame, is_port_value

log = logging.getLogger(__name__)

PAD = 3
START_SPEED = 20  # percent the speed sliders start at: slow enough for a mechanism met for the first time
UI_TICK = 0.02  # seconds between rounds of window events
SUMMARY = {  # hub property -> its text in the summary, in the summary's order
    MsgHubProperties.ADVERTISE_NAME: lambda data: data.decode(errors="replace"),
    MsgHubProperties.PRIMARY_MAC: lambda data: data.hex(":").upper(),
    MsgHubProperties.VOLTAGE_PERC: lambda data: "battery %d%%" % usbyte(data, 0),
    MsgHubProperties.RSSI: lambda data: "RSSI %d" % unpack("<b", data[:1])[0],
}


def values_text(values: Tuple) -> str:
    return ", ".join(str(value) for value in values)


class FrameLog(ttk.Frame):
    """Frames in both directions as they pass, and the errors of commands sent from the window"""

    MAX_LINES = 2000

    def __init__(self, master: tk.Misc):
        super().__init__(master)
        bar = ttk.Frame(self)
        bar.pack(fill=tk.X)
        self._port_values = tk.BooleanVar(value=False)  # subscribed sensors would flood everything else out
        ttk.Checkbutton(bar, text="Port values", variable=self._port_values).pack(side=tk.LEFT, padx=PAD)
        ttk.Button(bar, text="Clear", command=self._clear).pack(side=tk.LEFT, padx=PAD)

        scroll = ttk.Scrollbar(self)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        across = ttk.Scrollbar(self, orient=tk.HORIZONTAL)
        across.pack(side=tk.BOTTOM, fill=tk.X)
        self._text = tk.Text(self, state=tk.DISABLED, wrap=tk.NONE, yscrollcommand=scroll.set,
                             xscrollcommand=across.set)
        self._text.pack(fill=tk.BOTH, expand=True)
        scroll.configure(command=self._text.yview)
        across.configure(command=self._text.xview)

    def show_frame(self, outgoing: bool, frame: bytes) -> None:
        if outgoing or self._port_values.get() or not is_port_value(frame):
            self.line(describe_frame(outgoing, frame))

    def line(self, text: str) -> None:
        now = time.time()
        stamp = "%s.%03d" % (time.strftime("%H:%M:%S", time.localtime(now)), now % 1 * 1000)
        follow = self._text.yview()[1] == 1.0  # keep the place of whoever scrolled back to read
        self._text.configure(state=tk.NORMAL)
        self._text.insert(tk.END, "%s %s\n" % (stamp, text))
        self._text.delete("1.0", "end - %d lines" % (self.MAX_LINES + 1))
        self._text.configure(state=tk.DISABLED)
        if follow:
            self._text.see(tk.END)

    def _clear(self) -> None:
        self._text.configure(state=tk.NORMAL)
        self._text.delete("1.0", tk.END)
        self._text.configure(state=tk.DISABLED)


class Commands:
    """Runs hub commands started from widgets; a failed one is reported to the frame log"""

    def __init__(self, frame_log: FrameLog):
        self._log = frame_log
        self._tasks: Set[asyncio.Task] = set()  # the loop keeps only weak references to tasks

    def run(self, title: str, command: Callable[[], Awaitable]) -> None:
        task = asyncio.create_task(self._report(title, command), name=title)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def cancel(self) -> None:
        for task in self._tasks:
            task.cancel()

    async def _report(self, title: str, command: Callable[[], Awaitable]) -> None:
        try:
            await command()
        except Exception as exc:  # the end of the line for a command's error: show it, whatever it is
            log.warning("%s failed: %r", title, exc)
            self._log.line("!! %s failed: %r" % (title, exc))


class PortPanel(ttk.LabelFrame):
    """
    One attached device: its values in a chosen mode, and controls for what it can do.
    Read-only, it has no controls and shows the values in whatever mode the hub's driver set.
    """

    def __init__(self, master: tk.Misc, peripheral: Peripheral, type_name: str, commands: Commands,
                 read_only: bool):
        title = "0x%02x  %s  %s" % (peripheral.port, type(peripheral).__name__, type_name)
        if peripheral.virtual_ports:
            title += "  (pair of 0x%02x + 0x%02x, not a motor of its own)" % peripheral.virtual_ports
        super().__init__(master, text=title, padding=PAD)
        self._peripheral = peripheral
        self._commands = commands
        self._name = "0x%02x" % peripheral.port
        self._modes: List[int] = []
        self._subscribed = False
        self._subscription_change = asyncio.Lock()
        self._raw = tk.StringVar()
        self._decoded = tk.StringVar()
        self._input_format = tk.StringVar()

        if read_only:
            self._add_observed_values_row()  # a virtual port's stays empty, it keeps the title in sight
        else:
            if not peripheral.virtual_ports:  # a virtual port has no input modes of its own
                self._add_values_row()
            self._add_controls(peripheral)

    def show_raw(self, data: bytes) -> None:
        self._raw.set(data.hex())

    def show_decoded(self, text: str) -> None:
        self._decoded.set(text)

    def show_input_format(self, text: str) -> None:
        self._input_format.set(text)

    def _add_controls(self, peripheral: Peripheral) -> None:
        if isinstance(peripheral, Motor):
            self._add_motor_rows(peripheral)
        elif isinstance(peripheral, TrainMotor):
            self._add_train_motor_row(peripheral)
        elif isinstance(peripheral, LEDRGB):
            self._add_led_row(peripheral)
        elif isinstance(peripheral, LEDLight):
            self._add_light_row(peripheral)

    def _row(self) -> ttk.Frame:
        row = ttk.Frame(self)
        row.pack(fill=tk.X, pady=1)
        return row

    def _button(self, row: ttk.Frame, text: str, command: Callable[[], Awaitable]) -> ttk.Button:
        button = ttk.Button(row, text=text, width=len(text) + 1,
                            command=lambda: self._commands.run("%s %s" % (self._name, text), command))
        button.pack(side=tk.LEFT, padx=PAD)
        return button

    def _hold_button(self, row: ttk.Frame, text: str, start: Callable[[], Awaitable],
                     stop: Callable[[], Awaitable]) -> None:
        """For commands with no end of their own: the motor runs only while the button is held"""
        button = ttk.Button(row, text="Hold: " + text, width=len(text) + 7)
        button.bind("<ButtonPress-1>", lambda _event: self._commands.run("%s %s" % (self._name, text), start))
        button.bind("<ButtonRelease-1>", lambda _event: self._commands.run("%s stop" % self._name, stop))
        button.pack(side=tk.LEFT, padx=PAD)

    @staticmethod
    def _scale(row: ttk.Frame, low: int, high: int, value: int) -> tk.Scale:
        scale = tk.Scale(row, from_=low, to=high, orient=tk.HORIZONTAL, length=160)
        scale.set(value)
        scale.pack(side=tk.LEFT, padx=PAD)
        return scale

    @staticmethod
    def _entry(row: ttk.Frame, label: str, value: str) -> ttk.Entry:
        ttk.Label(row, text=label).pack(side=tk.LEFT, padx=(PAD, 0))
        entry = ttk.Entry(row, width=6)
        entry.insert(0, value)
        entry.pack(side=tk.LEFT, padx=PAD)
        return entry

    # values

    def _add_observed_values_row(self) -> None:
        row = self._row()
        for variable in (self._input_format, self._decoded):
            ttk.Label(row, textvariable=variable).pack(side=tk.LEFT, padx=PAD)
        ttk.Label(row, textvariable=self._raw, foreground="gray40").pack(side=tk.LEFT, padx=PAD)

    def _add_values_row(self) -> None:
        row = self._row()
        self._mode_box = ttk.Combobox(row, state=tk.DISABLED, width=14)
        self._mode_box.pack(side=tk.LEFT, padx=PAD)
        self._mode_box.bind("<<ComboboxSelected>>", lambda _event: self._change_subscription())
        self._updates = tk.BooleanVar(value=False)
        self._updates_box = ttk.Checkbutton(row, text="Updates", variable=self._updates, state=tk.DISABLED,
                                            command=self._change_subscription)
        self._updates_box.pack(side=tk.LEFT, padx=PAD)
        self._read_button = self._button(row, "Read", self._read)
        self._read_button.configure(state=tk.DISABLED)
        ttk.Label(row, textvariable=self._decoded).pack(side=tk.LEFT, padx=PAD)
        ttk.Label(row, textvariable=self._raw, foreground="gray40").pack(side=tk.LEFT, padx=PAD)
        self._commands.run("%s modes" % self._name, self._load_modes)

    async def _load_modes(self) -> None:
        names = await input_modes(self._peripheral)
        if not names:
            return
        self._modes = list(names)
        self._mode_box.configure(values=["%d: %s" % item for item in names.items()], state="readonly")
        default = self._peripheral.DEFAULT_MODE
        self._mode_box.current(self._modes.index(default) if default in names else 0)
        self._updates_box.configure(state=tk.NORMAL)
        self._read_button.configure(state=tk.NORMAL)

    def _mode(self) -> int:
        return self._modes[self._mode_box.current()]

    def _change_subscription(self) -> None:
        self._commands.run("%s updates" % self._name, self._apply_subscription)

    async def _apply_subscription(self) -> None:
        async with self._subscription_change:  # a port takes one mode at a time: leave the old one first
            if self._subscribed:
                self._subscribed = False
                await self._peripheral.unsubscribe(self._on_values)
            if self._updates.get():
                await self._peripheral.subscribe(self._on_values, self._mode())
                self._subscribed = True

    async def _read(self) -> None:
        self.show_decoded(values_text(await self._peripheral.get_sensor_data(self._mode())))

    def _on_values(self, *values) -> None:
        self.show_decoded(values_text(values))

    # controls

    def _add_motor_rows(self, motor: Motor) -> None:
        row = self._row()
        primary = self._scale(row, -100, 100, START_SPEED)
        secondary = self._scale(row, -100, 100, START_SPEED) if motor.virtual_ports else None

        def speed() -> float:
            return primary.get() / 100

        def speed2() -> Optional[float]:
            return secondary.get() / 100 if secondary else None

        row = self._row()
        self._hold_button(row, "Power", lambda: motor.start_power(speed(), speed2()), motor.stop)
        self._hold_button(row, "Speed", lambda: motor.start_speed(speed(), speed2()), motor.stop)
        seconds = self._entry(row, "sec", "1")  # next to the only command it is for
        self._button(row, "Timed", lambda: motor.timed(float(seconds.get()), speed(), speed2()))
        self._button(row, "Stop", motor.stop)
        if isinstance(motor, EncodedMotor):
            row = self._row()
            degrees = self._entry(row, "deg", "90")
            self._button(row, "Angled", lambda: motor.angled(float(degrees.get()), speed(), speed2()))
            self._button(row, "Go to", lambda: motor.goto_position(int(degrees.get()), speed=speed()))
            self._button(row, "Reset encoder", motor.preset_encoder)

    def _add_train_motor_row(self, motor: TrainMotor) -> None:
        row = self._row()
        power = self._scale(row, -100, 100, START_SPEED)
        self._hold_button(row, "Power", lambda: motor.power(power.get() / 100), motor.stop)
        self._button(row, "Stop", motor.stop)

    def _add_led_row(self, led: LEDRGB) -> None:
        row = self._row()
        codes = list(COLORS)
        box = ttk.Combobox(row, values=[COLORS[code] for code in codes], state="readonly", width=14)
        box.current(0)
        box.pack(side=tk.LEFT, padx=PAD)
        self._button(row, "Set color", lambda: led.set_color(codes[box.current()]))

    def _add_light_row(self, light: LEDLight) -> None:
        row = self._row()
        brightness = self._scale(row, 0, 100, 100)
        self._button(row, "Set brightness", lambda: light.set_brightness(brightness.get()))


class HubView(ttk.Frame):
    """
    The hub's summary and the panels of its devices, which follow the attach and detach announcements.
    Read-only, it sends nothing: the summary and the button show what the hub tells its driver.
    """

    def __init__(self, master: tk.Misc, frame_log: FrameLog, read_only: bool):
        super().__init__(master)
        self._read_only = read_only
        self._log = frame_log
        self._commands = Commands(frame_log)
        self._hub: Optional[Hub] = None
        self._panels: Dict[int, PortPanel] = {}
        self._properties: Dict[int, str] = {}  # summary property -> its text
        self._hub_seen = False

        bar = ttk.Frame(self)
        bar.pack(fill=tk.X, pady=PAD)
        self._summary = tk.StringVar()
        ttk.Label(bar, textvariable=self._summary).pack(side=tk.LEFT, padx=PAD)
        if not read_only:
            ttk.Button(bar, text="Refresh", command=self._refresh).pack(side=tk.LEFT, padx=PAD)
            ttk.Button(bar, text="STOP ALL (Esc)", command=self._stop_all).pack(side=tk.LEFT, padx=PAD)
            self.bind_all("<Escape>", lambda _event: self._stop_all())
        self._button_state = tk.StringVar()
        ttk.Label(bar, textvariable=self._button_state).pack(side=tk.LEFT, padx=PAD)

        scroll = ttk.Scrollbar(self)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas = tk.Canvas(self, highlightthickness=0, yscrollcommand=scroll.set)
        canvas.pack(fill=tk.BOTH, expand=True)
        scroll.configure(command=canvas.yview)
        self._ports = ttk.Frame(canvas)
        ports_window = canvas.create_window((0, 0), window=self._ports, anchor=tk.NW)
        self._ports.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox(tk.ALL)))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(ports_window, width=event.width))
        for wheel, step in (("<Button-4>", -1), ("<Button-5>", 1)):  # the mouse wheel, as X11 reports it
            self.bind_all(wheel, lambda event, step=step: self._wheel(canvas, event, step), add=True)

    def show(self, hub: Hub) -> None:
        """Follow `hub` instead of the previous one. Call before it starts: it announces its devices just once"""
        self._commands.cancel()  # whatever was started for the previous hub
        self._hub = hub
        self._hub_seen = False
        for panel in self._panels.values():
            panel.destroy()
        self._panels.clear()
        self._properties.clear()
        self._summary.set("Waiting for the hub")
        self._button_state.set("")
        # after the hub's own handlers, so `hub.peripherals` is up to date in ours
        hub.add_message_handler(MsgHubAttachedIO, self._on_attached_io)
        hub.add_message_handler(MsgPortValueSingle, self._on_port_value)
        hub.add_message_handler(MsgHubProperties, self._on_properties)
        if self._read_only:
            hub.add_message_handler(MsgPortInputFmtSingle, self._on_input_format)
            hub.add_message_handler(MsgPortInputFmtCombined, self._on_combined_format)
            hub.add_message_handler(MsgPortValueCombined, self._on_combined_value)

    def _wheel(self, canvas: tk.Canvas, event: tk.Event, step: int) -> None:
        if str(event.widget).startswith(str(self)):  # the frame log scrolls itself
            canvas.yview_scroll(step, tk.UNITS)

    def _on_hub_seen(self) -> None:
        """The first announcement: only now is there a hub to ask, a relay may have been waiting for one"""
        self._summary.set("Connected")
        if not self._read_only:
            self._refresh()
            enable_button = MsgHubProperties(MsgHubProperties.BUTTON, MsgHubProperties.UPD_ENABLE)
            self._commands.run("hub button", lambda: self._hub.request(enable_button))
        self._commands.run("connection watch", self._watch_connection)

    def close(self) -> None:
        """End whatever the window started: nothing of it may reach for the widgets once they are gone"""
        self._commands.cancel()

    def _stop_all(self) -> None:
        for peripheral in self._hub.peripherals.values():
            # a pair stops with its members; a command to it as well would only fight theirs for the ports
            if isinstance(peripheral, (Motor, TrainMotor)) and not peripheral.virtual_ports:
                self._commands.run("0x%02x stop" % peripheral.port, peripheral.stop)

    def _refresh(self) -> None:
        self._commands.run("hub properties", self._request_summary)

    async def _request_summary(self) -> None:
        """The replies fill the summary as they pass"""
        for prop in SUMMARY:
            await self._hub.request(MsgHubProperties(prop, MsgHubProperties.UPD_REQUEST))

    async def _watch_connection(self) -> None:
        await self._hub.connection.disconnected.wait()
        self._summary.set("Disconnected")
        self._log.line("!! hub disconnected")

    def _on_properties(self, msg: MsgHubProperties) -> None:
        if msg.operation != MsgHubProperties.UPSTREAM_UPDATE:
            return
        if msg.property == MsgHubProperties.BUTTON:
            self._button_state.set("button pressed" if usbyte(msg.parameters, 0) else "")
        elif msg.property in SUMMARY:
            self._properties[msg.property] = SUMMARY[msg.property](msg.parameters)
            self._summary.set("   ".join(self._properties[prop] for prop in SUMMARY if prop in self._properties))

    def _on_attached_io(self, msg: MsgHubAttachedIO) -> None:
        if not self._hub_seen:
            self._hub_seen = True
            self._on_hub_seen()
        replaced = self._panels.pop(msg.port, None)
        if replaced:
            replaced.destroy()
        if msg.event == MsgHubAttachedIO.EVENT_DETACHED:
            return
        type_code = ushort(msg.payload, 0)
        type_name = DevTypes(type_code).name if DevTypes.has_value(type_code) else "type 0x%04x" % type_code
        panel = PortPanel(self._ports, self._hub.peripherals[msg.port], type_name, self._commands, self._read_only)
        panel.pack(fill=tk.X, padx=PAD, pady=PAD)
        self._panels[msg.port] = panel

    def _on_input_format(self, msg: MsgPortInputFmtSingle) -> None:
        panel = self._panels.get(msg.port)
        if panel:
            panel.show_input_format("mode %d, updates %s" % (msg.mode, "on" if msg.upd_enabled else "off"))

    def _on_combined_format(self, msg: MsgPortInputFmtCombined) -> None:
        panel = self._panels.get(msg.port)
        if panel:
            combined = self._hub.peripherals[msg.port].combined_mode
            modes = "+".join(str(mode) for mode in combined.modes) if combined else "of unknown format"
            panel.show_input_format("modes %s combined, updates %s" % (modes, "on" if msg.multi_update else "off"))

    def _on_port_value(self, msg: MsgPortValueSingle) -> None:
        panel = self._panels.get(msg.port)
        if panel:
            panel.show_raw(msg.payload)
            if self._read_only:  # nothing subscribed to the values: decode them here
                panel.show_decoded(values_text(self._hub.peripherals[msg.port].decode_port_data(msg)))

    def _on_combined_value(self, msg: MsgPortValueCombined) -> None:
        """Each mode's values, in the modes' order, once every mode has them"""
        panel = self._panels.get(msg.port)
        if not panel:
            return
        panel.show_raw(msg.payload)
        peripheral = self._hub.peripherals[msg.port]
        combined = peripheral.combined_mode
        if combined and combined.is_complete():
            panel.show_decoded(" | ".join(values_text(peripheral.decode_mode_data(mode, combined.mode_data(mode)))
                                          for mode in combined.modes))


class DebugWindow:
    """The top window: the hub view on the left, the frame log on the right"""

    def __init__(self, read_only: bool):
        """:raises tk.TclError: there is no display to show it on"""
        self._root = tk.Tk()
        self._root.title("pylgbst debug" + (" (read-only)" if read_only else ""))
        self._root.geometry("1400x800")
        self._closed = False
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)

        panes = ttk.PanedWindow(self._root, orient=tk.HORIZONTAL)
        panes.pack(fill=tk.BOTH, expand=True)
        self.frame_log = FrameLog(panes)
        self.hub_view = HubView(panes, self.frame_log, read_only)
        panes.add(self.hub_view, weight=1)
        panes.add(self.frame_log, weight=1)

    def _on_close(self) -> None:
        self._closed = True

    async def run(self, until: Optional[asyncio.Future] = None) -> None:
        """Handle the window's events until it is closed, or `until` is done"""
        try:
            while not self._closed and not (until and until.done()):
                self._root.update()
                await asyncio.sleep(UI_TICK)
        finally:
            self.hub_view.close()

    def destroy(self) -> None:
        self._root.destroy()
