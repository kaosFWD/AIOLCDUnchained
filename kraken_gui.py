
import json
import os
import queue
import subprocess
import sys
import threading
import time
import winreg
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psutil
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser
from PIL import Image, ImageDraw, ImageFont, ImageSequence, ImageTk
import wmi
import pystray
from resolve_friendly import resolve_friendly_sensor_id

import driver


CONFIG_PATH = Path("overlay_config.json")
DEFAULT_FONT = "fonts/Morvien-Regular.ttf"
DEFAULT_OVERLAY_COLOR = "#FFFFFF"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "KrakenEliteGUI"
BG = "#0f1116"
CARD = "#1b1f24"
CONTROL = "#20252d"
TEXT = "#e9eef5"
MUTED = "#9aa3b5"
ACCENT = "#b100b9"
FRIENDLY_SENSORS = [
    "Temperatura Liquido",
    "Temperatura CPU",
    "Temperatura GPU",
    "Carico CPU",
    "Carico GPU",
    "Velocità Clock CPU",
    "Velocità Clock GPU",
    "Personalizzato",
    "Consumo GPU",
    "RAM Utilizzata",
    "GPU Memoria Dedicata",
]


def resource_path(rel_path: str) -> str:
    if hasattr(sys, "_MEIPASS"):
        return str(Path(sys._MEIPASS, rel_path))
    return str(Path(__file__).resolve().parent / rel_path)
@dataclass
class OverlayItem:
    label: str = "CPU"
    sensor_type: str = "Temperature"
    match: str = "cpu"
    sensor_id: str = ""
    format: str = "{value:.0f} C"
    color: str = DEFAULT_OVERLAY_COLOR
    auto_color: bool = False
    font_size: int = 46
    pos_x: float = 0.5
    pos_y: float = 0.2
    show_value: bool = True

    @staticmethod
    def from_dict(data: Dict) -> "OverlayItem":
        return OverlayItem(
            label=data.get("label", "CPU"),
            sensor_type=data.get("sensor_type", "Temperature"),
            match=data.get("match", "cpu"),
            sensor_id=data.get("sensor_id", ""),
            format=data.get("format", "{value:.0f} C"),
            color=data.get("color", DEFAULT_OVERLAY_COLOR),
            auto_color=bool(data.get("auto_color", False)),
            font_size=int(data.get("font_size", 46)),
            pos_x=float(data.get("pos_x", 0.5)),
            pos_y=float(data.get("pos_y", 0.2)),
            show_value=bool(data.get("show_value", True)),
        )

    def to_dict(self) -> Dict:
        return asdict(self)

@dataclass
class Profile:
    name: str
    processes: List[str] = field(default_factory=list)
    gif_paths: List[str] = field(default_factory=list)
    playback_speed: float = 1.0
    rotation: int = 0
    overlay_enabled: bool = True
    items: List[OverlayItem] = field(default_factory=list)

    @staticmethod
    def from_dict(data: Dict) -> "Profile":
        return Profile(
            name=data.get("name", "Profilo"),
            processes=data.get("processes", []),
            gif_paths=data.get("gif_paths", []),
            playback_speed=float(data.get("playback_speed", 1.0)),
            rotation=int(data.get("rotation", 0)),
            overlay_enabled=bool(data.get("overlay_enabled", True)),
            items=[OverlayItem.from_dict(i) for i in data.get("items", [])],
        )

    def to_dict(self) -> Dict:
        return {
            "name": self.name,
            "processes": self.processes,
            "gif_paths": self.gif_paths,
            "playback_speed": self.playback_speed,
            "rotation": self.rotation,
            "overlay_enabled": self.overlay_enabled,
            "items": [i.to_dict() for i in self.items],
        }

@dataclass
class OverlayConfig:
    gif_paths: List[str] = field(default_factory=list)
    recent_gifs: List[str] = field(default_factory=list)
    playback_speed: float = 1.0
    rotation: int = 0
    overlay_enabled: bool = True
    font_path: str = DEFAULT_FONT
    items: List[OverlayItem] = field(default_factory=list)
    ohm_path: str = "OpenHardwareMonitor/OpenHardwareMonitor.exe"
    autostart_stream: bool = True
    autostart_windows: bool = False
    profiles: List[Profile] = field(default_factory=list)
    keep_tray_on_close: bool = True
    start_minimized_to_tray: bool = False
    preset_mode: str = "Dual Infographic + GIF"

    @staticmethod
    def from_json(path: Path) -> "OverlayConfig":
        if not path.exists():
            return OverlayConfig(items=default_overlay_items())
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        cfg = OverlayConfig()
        cfg.gif_paths = data.get("gif_paths") or []
        if "gif_path" in data and data["gif_path"]:
            if data["gif_path"] not in cfg.gif_paths:
                cfg.gif_paths.insert(0, data["gif_path"])
        cfg.recent_gifs = data.get("recent_gifs") or []
        cfg.playback_speed = float(data.get("playback_speed", data.get("display_gif_speed", 1.0)))
        cfg.rotation = int(data.get("overlay_rotation_ui", data.get("gif_rotation_ui", 0)))
        cfg.overlay_enabled = bool(data.get("overlay_enabled", True))
        cfg.font_path = data.get("font_path", DEFAULT_FONT)
        cfg.ohm_path = data.get("ohm_path", "OpenHardwareMonitor/OpenHardwareMonitor.exe")
        cfg.autostart_stream = bool(data.get("autostart_stream", True))
        cfg.autostart_windows = bool(data.get("autostart_windows", False))
        cfg.keep_tray_on_close = bool(data.get("keep_tray_on_close", True))
        cfg.start_minimized_to_tray = bool(data.get("start_minimized_to_tray", False))
        cfg.preset_mode = data.get("preset_mode", "Dual Infographic + GIF")
        cfg.items = [OverlayItem.from_dict(item) for item in data.get("items", [])] or default_overlay_items()
        cfg.profiles = [Profile.from_dict(p) for p in data.get("profiles", [])]
        return cfg

    def to_json(self) -> Dict:
        return {
            "gif_paths": self.gif_paths,
            "recent_gifs": self.recent_gifs[:20],
            "playback_speed": self.playback_speed,
            "rotation": self.rotation,
            "overlay_enabled": self.overlay_enabled,
            "font_path": self.font_path,
            "ohm_path": self.ohm_path,
            "autostart_stream": self.autostart_stream,
            "autostart_windows": self.autostart_windows,
            "keep_tray_on_close": self.keep_tray_on_close,
            "start_minimized_to_tray": self.start_minimized_to_tray,
            "preset_mode": self.preset_mode,
            "items": [item.to_dict() for item in self.items],
            "profiles": [p.to_dict() for p in self.profiles],
        }


def default_overlay_items() -> List[OverlayItem]:
    return [
        OverlayItem(label="CPU", sensor_type="Temperature", match="cpu package", format="{value:.0f} C", pos_x=0.15, pos_y=0.20),
        OverlayItem(label="GPU", sensor_type="Temperature", match="gpu", format="{value:.0f} C", pos_x=0.15, pos_y=0.35),
        OverlayItem(label="CPU Load", sensor_type="Load", match="cpu total", format="{value:.0f}%", pos_x=0.15, pos_y=0.50),
    ]

class HardwareMonitor:
    def __init__(self):
        self._wmi = None
        self._last_refresh = 0.0
        self._cache: Dict[str, Dict] = {}

    def connect(self) -> bool:
        if self._wmi:
            return True
        for ns in ("root\\LibreHardwareMonitor", "root\\OpenHardwareMonitor"):
            try:
                self._wmi = wmi.WMI(namespace=ns)
                return True
            except Exception:
                continue
        return False

    def refresh(self, force: bool = False) -> Dict[str, Dict]:
        now = time.time()
        if not force and self._cache and now - self._last_refresh < 0.6:
            return self._cache
        if not self.connect():
            return {}
        try:
            sensors = self._wmi.Sensor()
        except Exception:
            self._wmi = None
            return {}
        snapshot: Dict[str, Dict] = {}
        for s in sensors:
            value = getattr(s, "Value", None)
            try:
                value = float(value) if value is not None else None
            except (TypeError, ValueError):
                value = None
            sid = getattr(s, "Identifier", None) or ""
            snapshot[sid] = {
                "name": getattr(s, "Name", "unknown"),
                "type": getattr(s, "SensorType", "unknown"),
                "value": value,
            }
        self._cache = snapshot
        self._last_refresh = now
        return snapshot

    def available_sensors(self) -> List[Tuple[str, str]]:
        sensors = self.refresh(force=True)
        items: List[Tuple[str, str]] = []
        for sid, meta in sensors.items():
            label = f"{meta.get('type','unknown')} - {meta.get('name','unknown')}"
            items.append((sid, label))
        return sorted(items, key=lambda x: x[1])

    def resolve_value(self, item: OverlayItem, snapshot: Dict[str, Dict]) -> Optional[float]:
        """Find a sensor value matching the overlay item, preferring explicit id then friendly name."""
        if item.sensor_id == "psutil_ram":
            try:
                return psutil.virtual_memory().percent
            except Exception:
                return None
        if item.sensor_id:
            meta = snapshot.get(item.sensor_id)
            if meta and meta.get("value") is not None:
                value = meta["value"]
                # Convert MB -> GB for known data sensors
                if meta.get("type", "").lower() == "data":
                    if "/ram/data/0" in item.sensor_id:
                        value = value / 1024.0
                    if "/nvidiagpu/0/load/4" in item.sensor_id:
                        value = value / 1024.0
                return value
        # Friendly fallback
        if item.match:
            friendly = item.match.lower()
            for sid, meta in snapshot.items():
                name = meta.get("name", "").lower()
                stype = meta.get("type", "").lower()
                if friendly in name and (not item.sensor_type or stype == item.sensor_type.lower()):
                    if meta.get("value") is not None:
                        return meta["value"]
        match = item.match.lower().strip()
        for _, meta in snapshot.items():
            if meta.get("type", "").lower() == item.sensor_type.lower() and match in meta.get("name", "").lower():
                return meta.get("value")
        return None


class SensorPoller(threading.Thread):
    """Background WMI poller to avoid blocking the UI."""

    def __init__(self, interval: float = 0.5):
        super().__init__(daemon=True)
        self.hw = HardwareMonitor()
        self.interval = interval
        self._stop = threading.Event()
        self.snapshot: Dict[str, Dict] = {}
        self._last_snapshot_ts: float = 0.0

    def run(self):
        while not self._stop.is_set():
            snap = self.hw.refresh(force=True)
            if snap:
                self.snapshot = snap
                self._last_snapshot_ts = time.time()
            time.sleep(self.interval)

    def stop(self):
        self._stop.set()

    def get_snapshot(self, force: bool = False) -> Dict[str, Dict]:
        now = time.time()
        if (
            force
            or not self.snapshot
            or (now - self._last_snapshot_ts) > max(0.5, self.interval * 1.5)
        ):
            snap = self.hw.refresh(force=True)
            if snap:
                self.snapshot = snap
                self._last_snapshot_ts = now
        return dict(self.snapshot)

    def get_cached(self) -> Dict[str, Dict]:
        """Return last snapshot without blocking WMI on the UI thread."""
        return self.get_snapshot(force=False)

class GifCache:
    def __init__(self, resolution: Tuple[int, int]):
        self.resolution = resolution
        self.cache: Dict[Tuple[str, int], Tuple[List[Image.Image], List[float]]] = {}
        self.lock = threading.Lock()

    def load(self, path: str, rotation: int = 0) -> Tuple[List[Image.Image], List[float]]:
        norm = str(Path(path).expanduser().resolve())
        key = (norm, rotation % 360)
        with self.lock:
            if key in self.cache:
                return self.cache[key]
        if not os.path.exists(norm):
            raise FileNotFoundError(norm)
        frames: List[Image.Image] = []
        durations: List[float] = []
        with Image.open(norm) as img:
            iterator = ImageSequence.Iterator(img) if getattr(img, "is_animated", False) else [img]
            for frame in iterator:
                rgba = frame.convert("RGBA").resize(self.resolution, Image.Resampling.LANCZOS)
                if rotation:
                    rgba = rgba.rotate(rotation, expand=False)
                frames.append(rgba.copy())
                durations.append(max(0.01, frame.info.get("duration", 33) / 1000.0))
        with self.lock:
            self.cache[key] = (frames, durations)
        return frames, durations

class OverlayRenderer:
    def __init__(self, font_path: str, resolution: Tuple[int, int]):
        self.font_path = font_path
        self.resolution = resolution
        self._font_cache: Dict[int, ImageFont.FreeTypeFont] = {}

    def _font(self, size: int) -> ImageFont.FreeTypeFont:
        if size not in self._font_cache:
            try:
                path = resource_path(self.font_path)
                self._font_cache[size] = ImageFont.truetype(path, size)
            except Exception:
                self._font_cache[size] = ImageFont.load_default()
        return self._font_cache[size]

    @staticmethod
    def _color_tuple(color: str) -> Tuple[int, int, int, int]:
        color = color.strip() or DEFAULT_OVERLAY_COLOR
        if color.startswith("#"):
            color = color.lstrip("#")
        try:
            r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
            return (r, g, b, 255)
        except Exception:
            return (255, 255, 255, 255)

    @staticmethod
    def _auto_color(sensor_type: str, value: float) -> Tuple[int, int, int, int]:
        if sensor_type.lower() == "temperature":
            return (0, 180, 0, 255) if value < 60 else (255, 165, 0, 255) if value < 80 else (255, 0, 0, 255)
        if sensor_type.lower() == "load":
            return (0, 180, 0, 255) if value < 50 else (255, 165, 0, 255) if value < 80 else (255, 0, 0, 255)
        return (255, 255, 255, 255)

    def render_overlay(self, items: List[OverlayItem], hw: HardwareMonitor, snapshot: Dict[str, Dict], rotation: int = 0) -> Optional[Image.Image]:
        if not items:
            return None
        overlay = Image.new("RGBA", self.resolution, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        for item in items:
            value = hw.resolve_value(item, snapshot)
            text = item.label or ""
            color = self._color_tuple(item.color)
            if item.show_value:
                formatted = ""
                if value is not None:
                    try:
                        formatted = item.format.format(value=value)
                    except Exception:
                        formatted = str(value)
                if item.auto_color and value is not None:
                    color = self._auto_color(item.sensor_type, value)
                if text and formatted:
                    text = f"{text}: {formatted}"
                elif formatted:
                    text = formatted
            pos = (int(item.pos_x * self.resolution[0]), int(item.pos_y * self.resolution[1]))
            draw.text(
                pos,
                text,
                fill=color,
                font=self._font(item.font_size),
                anchor="mm",
                stroke_width=2,
                stroke_fill=(0, 0, 0, 255),
            )
        if rotation:
            return overlay.rotate(rotation, expand=False)
        return overlay
class KrakenRenderThread(threading.Thread):
    def __init__(self, state_provider, status_queue: queue.Queue, sensor_provider=None):
        super().__init__(daemon=True)
        self._state_provider = state_provider
        self._status_queue = status_queue
        self._stop = threading.Event()
        self._last_snapshot: Dict[str, Dict] = {}
        self._sensor_provider = sensor_provider

    def stop(self):
        self._stop.set()

    def _push_status(self, text: str):
        try:
            self._status_queue.put_nowait(text)
        except queue.Full:
            pass

    def run(self):
        try:
            lcd = driver.KrakenLCD()
            lcd.setupStream()
            resolution = (lcd.resolution.width, lcd.resolution.height)
            cache = GifCache(resolution)
            hw = HardwareMonitor()
            renderer = OverlayRenderer(DEFAULT_FONT, resolution)
        except Exception as exc:
            self._push_status(f"Errore collegamento dispositivo: {exc}")
            return

        self._push_status("Kraken collegato.")
        overlay_update_interval = 0.5
        last_overlay_update = 0.0
        overlay_image: Optional[Image.Image] = None
        while not self._stop.is_set():
            state = self._state_provider()
            playlist = state.get("playlist", [])
            if not playlist:
                self._push_status("Nessuna GIF selezionata.")
                time.sleep(0.5)
                continue
            speed = max(0.05, float(state.get("speed", 1.0)))
            rotation = int(state.get("rotation", 0)) % 360
            items: List[OverlayItem] = state.get("overlay_items", [])
            overlay_enabled = bool(state.get("overlay_enabled", True))
            renderer.font_path = state.get("font_path", DEFAULT_FONT)
            snapshot = self._sensor_provider() if self._sensor_provider else hw.refresh()
            if snapshot:
                self._last_snapshot = snapshot
            else:
                snapshot = self._last_snapshot

            for path in playlist:
                if self._stop.is_set():
                    break
                try:
                    frames, durations = cache.load(path, rotation=rotation)
                except Exception as exc:
                    self._push_status(f"Errore GIF {path}: {exc}")
                    continue
                for frame, dur in zip(frames, durations):
                    if self._stop.is_set():
                        break
                    now = time.time()
                    if overlay_enabled and (now - last_overlay_update > overlay_update_interval):
                        snap = self._sensor_provider() if self._sensor_provider else hw.refresh()
                        if snap:
                            self._last_snapshot = snap
                        overlay_image = renderer.render_overlay(items, hw, self._last_snapshot, rotation=rotation)
                        last_overlay_update = now
                    img = frame
                    if overlay_enabled and overlay_image:
                        img = frame.copy()
                        img.alpha_composite(overlay_image)
                    payload = lcd.imageToFrame(img.convert("RGB"))
                    lcd.writeFrame(payload)
                    wait = max(0.01, dur / speed)
                    end_time = time.time() + wait
                    while time.time() < end_time:
                        if self._stop.is_set():
                            break
                        time.sleep(0.01)
        self._push_status("Streaming fermato.")
class ProfileWatcher(threading.Thread):
    def __init__(self, profile_provider, apply_callback, status_queue: queue.Queue):
        super().__init__(daemon=True)
        self.profile_provider = profile_provider
        self.apply_callback = apply_callback
        self.status_queue = status_queue
        self._stop = threading.Event()
        self._active_profile: Optional[str] = None

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.is_set():
            profiles = self.profile_provider()
            running = {p.name.lower() for p in psutil.process_iter(attrs=["name"]) if p.info.get("name")}
            chosen: Optional[Profile] = None
            for profile in profiles:
                if any(proc.lower() in running for proc in profile.processes):
                    chosen = profile
                    break
            if chosen and chosen.name != self._active_profile:
                self.apply_callback(chosen)
                self._active_profile = chosen.name
                try:
                    self.status_queue.put_nowait(f"Profilo attivato: {chosen.name}")
                except queue.Full:
                    pass
            time.sleep(3)


class TrayManager:
    def __init__(self, app: "KrakenGUI"):
        self.app = app
        self.icon = None
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self.icon:
            return
        try:
            image = Image.open(resource_path("icon_app.ico"))
        except Exception:
            image = Image.new("RGB", (64, 64), color="black")

        menu_items = [
            pystray.MenuItem("Mostra finestra", lambda: self._show()),
            pystray.MenuItem("Avvia streaming", lambda: self.app.after(0, self.app.start_stream)),
            pystray.MenuItem("Ferma streaming", lambda: self.app.after(0, self.app.stop_stream)),
            pystray.Menu.SEPARATOR,
        ]
        for profile in self.app.config_manager.profiles:
            menu_items.append(pystray.MenuItem(f"Profilo: {profile.name}", lambda icon=None, item=None, p=profile: self.app.after(0, lambda: self.app._apply_profile(p))))
        menu_items.append(pystray.Menu.SEPARATOR)
        menu_items.append(pystray.MenuItem("Esci", lambda icon=None, item=None: self.app.after(0, self.app.exit_app)))

        self.icon = pystray.Icon("KrakenEliteGUI", image, "Kraken Elite", pystray.Menu(*menu_items))
        self._thread = threading.Thread(target=self.icon.run, daemon=True)
        self._thread.start()

    def stop(self):
        if self.icon:
            try:
                # Hide immediately to avoid lingering tray icon
                self.icon.visible = False
            except Exception:
                pass
            try:
                self.icon.stop()
            finally:
                self.icon = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

    def _show(self):
        self.app.after(0, self.app.deiconify)
class KrakenGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Kraken Elite Overlay")
        self.geometry("1280x860")
        self.minsize(1200, 780)
        self.configure(bg=BG)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self._apply_cam_theme()
        self.config_manager = OverlayConfig.from_json(CONFIG_PATH)
        self.state_lock = threading.Lock()
        self.render_thread: Optional[KrakenRenderThread] = None
        self.profile_watcher: Optional[ProfileWatcher] = None
        self.status_queue: queue.Queue = queue.Queue()
        self.preview_resolution = (640, 640)
        self.preview_cache = GifCache(self.preview_resolution)
        self.preview_renderer = OverlayRenderer(self.config_manager.font_path, self.preview_resolution)
        self.preview_snapshot_cache: Dict[str, Dict] = {}
        self.sensor_poller = SensorPoller(interval=1.0)
        self.sensor_poller.start()
        self._preview_frame_idx = 0
        self._preview_frames: List[Image.Image] = []
        self._preview_durations: List[float] = []
        self._preview_path: str = ""
        self._preview_overlay: Optional[Image.Image] = None
        self._preview_overlay_ts: float = 0.0
        self.log_lines: List[str] = []
        self.log_window: Optional[tk.Toplevel] = None
        self.log_text: Optional[tk.Text] = None

        self.playlist_var = tk.StringVar(value=self.config_manager.gif_paths)
        self.speed_var = tk.DoubleVar(value=self.config_manager.playback_speed)
        self.config_manager.rotation = 90
        self.rotation_var = tk.IntVar(value=90)
        self.overlay_enabled_var = tk.BooleanVar(value=self.config_manager.overlay_enabled)
        self.autostart_var = tk.BooleanVar(value=self.config_manager.autostart_stream)
        self.autostart_win_var = tk.BooleanVar(value=self.config_manager.autostart_windows)
        self.keep_tray_var = tk.BooleanVar(value=self.config_manager.keep_tray_on_close)
        self.start_min_tray_var = tk.BooleanVar(value=self.config_manager.start_minimized_to_tray)
        self.auto_color_var = tk.BooleanVar(value=False)
        self.preset_mode_var = tk.StringVar(value=self.config_manager.preset_mode)
        self.primary_sensor_label = tk.StringVar(value="")
        self.secondary1_sensor_label = tk.StringVar(value="")
        self.secondary2_sensor_label = tk.StringVar(value="")
        self.sensor_info_var = tk.StringVar(value="")

        self.profile_list_var = tk.StringVar(value=[p.name for p in self.config_manager.profiles])
        self.profile_name_var = tk.StringVar(value="")
        self.profile_process_var = tk.StringVar(value="")
        self.sensor_options: List[Tuple[str, str]] = []
        self.sensor_var = tk.StringVar(value=FRIENDLY_SENSORS[0])  # friendly label
        self.sensor_display_var = tk.StringVar(value=FRIENDLY_SENSORS[0])  # shown in combo
        # Legacy editor fields kept for compatibility
        self.field_label = tk.StringVar(value="CPU")
        self.field_type = tk.StringVar(value="Temperature")
        self.field_match = tk.StringVar(value="cpu")
        self.field_format = tk.StringVar(value="{value:.0f} C")
        self.field_font_size = tk.IntVar(value=46)
        self.field_color = tk.StringVar(value=DEFAULT_OVERLAY_COLOR)
        self.field_pos_x = tk.DoubleVar(value=0.5)
        self.field_pos_y = tk.DoubleVar(value=0.2)
        self.tray_icon = None
        self.tray_manager = TrayManager(self)
        self.exiting = False

        self._init_style()
        self._build_ui()
        self.after(300, self._poll_status)
        self.after(500, self._auto_start)
        self._ensure_startup_entry()
        self._start_profile_watcher()
        self._reload_sensors()
        self._update_preview()
        self.after(500, self._preview_tick)
        self.tray_manager.start()
        if self.start_min_tray_var.get():
            self.withdraw()

    def _init_style(self):
        # Kept for compatibility with older calls; actual theme is set in _apply_cam_theme
        self._apply_cam_theme()

    def _apply_cam_theme(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD, relief="flat")
        style.configure("Section.TFrame", background=CARD, relief="flat", padding=10)
        style.configure("TLabelframe", background=CARD, foreground=TEXT, borderwidth=0, padding=10)
        style.configure("TLabelframe.Label", background=CARD, foreground=TEXT, padding=(4, 0))
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Title.TLabel", background=CARD, foreground=TEXT, font=("Segoe UI Semibold", 14))
        style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 10))
        style.configure("Header.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 16))
        style.configure("Badge.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 9))
        style.configure(
            "TButton",
            background=CONTROL,
            foreground=TEXT,
            padding=8,
            relief="flat",
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "TButton",
            background=[("active", "#2b303a"), ("pressed", "#242833")],
            foreground=[("disabled", "#555")],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#fff",
            padding=8,
            relief="flat",
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "Accent.TButton",
            background=[("active", "#c017c6"), ("pressed", "#9c0ca6")],
            foreground=[("disabled", "#777")],
        )
        style.configure(
            "TCombobox",
            fieldbackground=CONTROL,
            background=CONTROL,
            foreground=TEXT,
            bordercolor=CONTROL,
            lightcolor=CONTROL,
            darkcolor=CONTROL,
            arrowcolor=TEXT,
            padding=6,
        )
        style.map("TCombobox", fieldbackground=[("readonly", CONTROL)])
        style.configure("TCheckbutton", background=BG, foreground=TEXT)
        style.configure(
            "Treeview",
            background=CONTROL,
            fieldbackground=CONTROL,
            foreground=TEXT,
            bordercolor=CONTROL,
            rowheight=26,
            padding=4,
        )
        style.map("Treeview", background=[("selected", "#2f3340")])

    def _style_listbox(self, widget: tk.Listbox):
        widget.configure(
            bg=CONTROL,
            fg=TEXT,
            bd=0,
            highlightthickness=0,
            selectbackground="#2f3340",
            selectforeground=TEXT,
            relief="flat",
            font=("Segoe UI", 10),
        )

    def _build_ui(self):
        main = ttk.Frame(self, padding=18, style="TFrame")
        main.pack(fill="both", expand=True)

        header = ttk.Frame(main, style="Card.TFrame", padding=14)
        header.pack(fill="x")
        header_left = ttk.Frame(header, style="Card.TFrame")
        header_left.pack(side="left", fill="x", expand=True)
        ttk.Label(header_left, text="Kraken Elite", style="Header.TLabel").pack(anchor="w")
        ttk.Label(header_left, text="LCD Display", style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        header_right = ttk.Frame(header, style="Card.TFrame")
        header_right.pack(side="right")
        ttk.Label(header_right, text="Layout", style="Badge.TLabel").pack(anchor="w")
        self.preset_combo = ttk.Combobox(
            header_right,
            textvariable=self.preset_mode_var,
            values=["Single Infographic + GIF", "Dual Infographic + GIF", "Triple Infographic + GIF"],
            state="readonly",
            width=22,
        )
        self.preset_combo.pack(pady=2)
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_changed)
        ttk.Button(header_right, text="Ruota il display", style="Accent.TButton", command=lambda: self.rotation_var.set(90)).pack(pady=(4, 0))

        body = ttk.Frame(main, style="TFrame")
        body.pack(fill="both", expand=True, pady=(14, 0))

        # Scrollable left column
        left_container = ttk.Frame(body, style="TFrame")
        left_container.pack(side="left", fill="both", expand=True)
        left_canvas = tk.Canvas(left_container, bg=BG, highlightthickness=0, borderwidth=0)
        left_scroll = ttk.Scrollbar(left_container, orient="vertical", command=left_canvas.yview)
        left_canvas.configure(yscrollcommand=left_scroll.set)
        left_scroll.pack(side="right", fill="y")
        left_canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(left_canvas, style="TFrame")
        left_canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind(
            "<Configure>",
            lambda e: left_canvas.configure(scrollregion=left_canvas.bbox("all")),
        )
        left_canvas.bind_all("<MouseWheel>", lambda e: left_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        right = ttk.Frame(body, style="TFrame")
        right.pack(side="right", fill="both", expand=True, padx=(16, 0))

        # Media card
        media_card = ttk.Frame(left, style="Card.TFrame", padding=14)
        media_card.pack(fill="x")
        ttk.Label(media_card, text="GIF e immagini", style="Title.TLabel").pack(anchor="w")
        btn_row = ttk.Frame(media_card, style="Card.TFrame")
        btn_row.pack(fill="x", pady=(8, 6))
        ttk.Button(btn_row, text="Upload", style="TButton", command=self.add_gif).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="Browse GIFs", style="TButton", command=self.add_gif).pack(side="left")
        ttk.Label(media_card, text="Supports GIF, PNG, JPG. <= 32MiB consigliato.", style="Muted.TLabel").pack(anchor="w", pady=(2, 6))
        ttk.Label(media_card, text="Immagini recenti", style="Badge.TLabel").pack(anchor="w")
        recent_frame = ttk.Frame(media_card, style="Card.TFrame")
        recent_frame.pack(fill="x", pady=(4, 2))
        self.recent_list = tk.Listbox(recent_frame, height=2)
        self.recent_list.pack(side="left", fill="both", expand=True)
        self._style_listbox(self.recent_list)
        ttk.Button(recent_frame, text="Usa", style="TButton", command=self._use_recent).pack(side="left", padx=(8, 0))

        # Playlist
        playlist_card = ttk.Frame(left, style="Card.TFrame", padding=14)
        playlist_card.pack(fill="both", expand=True, pady=(12, 0))
        ttk.Label(playlist_card, text="Playlist GIF", style="Title.TLabel").pack(anchor="w")
        self.listbox = tk.Listbox(playlist_card, listvariable=self.playlist_var, selectmode=tk.SINGLE, height=6)
        self.listbox.pack(fill="both", expand=True, padx=2, pady=(8, 8))
        self._style_listbox(self.listbox)
        row = ttk.Frame(playlist_card, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Rimuovi", style="TButton", command=self.remove_gif).pack(side="left", padx=3)
        ttk.Button(row, text="Su", style="TButton", command=lambda: self.reorder(-1)).pack(side="left", padx=3)
        ttk.Button(row, text="Giù", style="TButton", command=lambda: self.reorder(1)).pack(side="left", padx=3)

        # Letture stile NZXT (nessun editor manuale)
        overlay_card = ttk.Frame(left, style="Card.TFrame", padding=14)
        overlay_card.pack(fill="both", expand=True, pady=(12, 0))
        ttk.Label(overlay_card, text="Letture stile NZXT", style="Title.TLabel").pack(anchor="w")
        ttk.Label(overlay_card, text="Scegli le letture 1/2/3 in base al preset selezionato.", style="Muted.TLabel").pack(anchor="w", pady=(2, 8))
        self.reading_rows = []
        for idx, (label_text, var) in enumerate(
            [
                ("Lettura 1", self.primary_sensor_label),
                ("Lettura 2", self.secondary1_sensor_label),
                ("Lettura 3", self.secondary2_sensor_label),
            ]
        ):
            row = ttk.Frame(overlay_card, style="Card.TFrame")
            row.pack(fill="x", pady=4)
            ttk.Label(row, text=label_text, style="Badge.TLabel").pack(side="left")
            combo = ttk.Combobox(row, textvariable=var, values=FRIENDLY_SENSORS, state="readonly")
            combo.pack(side="left", fill="x", expand=True, padx=(8, 8))
            combo.bind("<<ComboboxSelected>>", self._on_reading_changed)
            self.reading_rows.append(row)
        ttk.Checkbutton(overlay_card, text="Auto colore", variable=self.auto_color_var).pack(anchor="w", pady=(6, 0))
        ttk.Button(overlay_card, text="Aggiorna sensori", style="TButton", command=self.refresh_sensors).pack(anchor="e", pady=(6, 0))
        self.overlay_tree = None

        # Sensors / overlay quick
        sensor_card = ttk.Frame(left, style="Card.TFrame", padding=14)
        sensor_card.pack(fill="x", pady=(12, 0))
        ttk.Label(sensor_card, text="Overlay", style="Title.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 2))
        ttk.Checkbutton(sensor_card, text="Abilita overlay", variable=self.overlay_enabled_var, command=self._update_preview).grid(row=1, column=0, sticky="w", pady=(0, 4))
        ttk.Checkbutton(sensor_card, text="Avvio streaming all'apertura", variable=self.autostart_var, command=self.save_config).grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(sensor_card, text="Mantieni in tray alla chiusura", variable=self.keep_tray_var, command=self.save_config).grid(row=3, column=0, sticky="w")
        ttk.Checkbutton(sensor_card, text="Avvia minimizzato nel tray", variable=self.start_min_tray_var, command=self.save_config).grid(row=4, column=0, sticky="w", pady=(0, 4))
        ttk.Checkbutton(sensor_card, text="Avvio con Windows", variable=self.autostart_win_var, command=self._toggle_startup).grid(row=5, column=0, sticky="w", pady=(0, 6))
        ttk.Button(sensor_card, text="Aggiorna sensori", style="TButton", command=self.refresh_sensors).grid(row=5, column=2, sticky="e")
        sensor_card.columnconfigure(0, weight=1)
        sensor_card.columnconfigure(1, weight=0)
        sensor_card.columnconfigure(2, weight=1)

        # Profiles
        profiles = ttk.Frame(left, style="Card.TFrame", padding=14)
        profiles.pack(fill="x", pady=(12, 0))
        ttk.Label(profiles, text="Profili automatici", style="Title.TLabel").pack(anchor="w")
        ttk.Label(profiles, text="Processi separati da virgola", style="Badge.TLabel").pack(anchor="w", pady=(2, 0))
        self.profile_process_entry = ttk.Entry(profiles, textvariable=self.profile_process_var)
        self.profile_process_entry.pack(fill="x", pady=(4, 6))
        ttk.Label(profiles, text="Nome profilo", style="Badge.TLabel").pack(anchor="w")
        self.profile_name_entry = ttk.Entry(profiles, textvariable=self.profile_name_var)
        self.profile_name_entry.pack(fill="x", pady=(4, 6))
        actions = ttk.Frame(profiles, style="Card.TFrame")
        actions.pack(fill="x", pady=(2, 6))
        ttk.Button(actions, text="Salva profilo", style="Accent.TButton", command=self.save_profile).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Applica", style="TButton", command=self.apply_selected_profile).pack(side="left")
        ttk.Button(actions, text="Copia stato", style="TButton", command=self.copy_to_profile).pack(side="left", padx=(8, 0))
        self.profile_list = tk.Listbox(profiles, listvariable=self.profile_list_var, height=4)
        self.profile_list.pack(fill="x")
        self._style_listbox(self.profile_list)

        # Right side preview and controls
        preview_card = ttk.Frame(right, style="Card.TFrame", padding=14)
        preview_card.pack(fill="both", expand=True)
        header_row = ttk.Frame(preview_card, style="Card.TFrame")
        header_row.pack(fill="x")
        ttk.Label(header_row, text="Anteprima", style="Title.TLabel").pack(side="left")
        ttk.Button(header_row, text="Ruota 90°", style="TButton", command=lambda: self.rotation_var.set(90)).pack(side="right")

        self.preview_label = ttk.Label(preview_card, anchor="center", background=CARD)
        self.preview_label.pack(expand=True, fill="both", padx=4, pady=8)
        self.preview_label.bind("<Button-1>", self._on_preview_click)
        self.preview_label.bind("<B1-Motion>", self._on_preview_click)

        controls = ttk.Frame(preview_card, style="Card.TFrame")
        controls.pack(fill="x", pady=(4, 0))
        ttk.Button(controls, text="Avvia streaming", style="Accent.TButton", command=self.start_stream).pack(side="left", padx=(0, 8))
        ttk.Button(controls, text="Ferma", style="TButton", command=self.stop_stream).pack(side="left")
        ttk.Button(controls, text="OpenHardwareMonitor", style="TButton", command=self.launch_ohm).pack(side="left", padx=(8, 0))
        ttk.Button(controls, text="Log live", style="TButton", command=self._open_log).pack(side="left", padx=(8, 0))
        self.status_label = ttk.Label(controls, text="Pronto.", foreground="#6dd36d", background=CARD)
        self.status_label.pack(side="right", padx=6)

        if not self.primary_sensor_label.get():
            self.primary_sensor_label.set(FRIENDLY_SENSORS[0])
        if not self.secondary1_sensor_label.get():
            self.secondary1_sensor_label.set(FRIENDLY_SENSORS[1])
        if not self.secondary2_sensor_label.get():
            self.secondary2_sensor_label.set(FRIENDLY_SENSORS[2])
        self._refresh_reading_visibility()
        self._reload_overlay_tree()
    def _pick_color(self):
        color = colorchooser.askcolor(title="Colore testo", initialcolor=self.field_color.get())
        if color and color[1]:
            self.field_color.set(color[1])
            self._update_preview()

    def _on_select_overlay(self, _event=None):
        if not self.overlay_tree:
            return
        selection = self.overlay_tree.selection()
        if not selection:
            return

    def add_or_update_overlay(self):
        if not self.overlay_tree:
            return
        selection = self.overlay_tree.selection()
        # Resolve sensor id from friendly selection
        friendly_choice = self.sensor_var.get()
        snap = self.sensor_poller.get_snapshot(force=True)
        sensor_id = resolve_friendly_sensor_id(friendly_choice, snap)
        new_item = OverlayItem(
            label=self.field_label.get().strip(),
            sensor_type=self.field_type.get().strip() or "Temperature",
            match=self.field_match.get().strip(),
            sensor_id=sensor_id,
            format=self.field_format.get().strip() or "{value}",
            auto_color=bool(self.auto_color_var.get()),
            font_size=int(self.field_font_size.get()),
            color=self.field_color.get().strip() or DEFAULT_OVERLAY_COLOR,
            pos_x=float(self.field_pos_x.get()),
            pos_y=float(self.field_pos_y.get()),
        )
        if selection:
            idx = int(selection[0])
            self.config_manager.items[idx] = new_item
        else:
            self.config_manager.items.append(new_item)
        self._reload_overlay_tree()
        self.save_config()
        self._update_preview()

    def remove_overlay(self):
        if not self.overlay_tree:
            return
        selection = self.overlay_tree.selection()
        if not selection:
            return
        idx = int(selection[0])
        if 0 <= idx < len(self.config_manager.items):
            self.config_manager.items.pop(idx)
        self._reload_overlay_tree()
        self.save_config()
        self._update_preview()

    def _reload_overlay_tree(self):
        if not self.overlay_tree:
            return
        self.overlay_tree.delete(*self.overlay_tree.get_children())
        for idx, item in enumerate(self.config_manager.items):
            pos = f"{item.pos_x:.2f},{item.pos_y:.2f}"
            self.overlay_tree.insert("", "end", iid=str(idx), values=(item.label, item.sensor_type, item.match, item.format, pos))

    def add_gif(self):
        paths = filedialog.askopenfilenames(
            title="Seleziona GIF o immagini",
            filetypes=[("GIF/PNG", "*.gif *.png *.jpg *.jpeg"), ("Tutti i file", "*.*")],
        )
        if not paths:
            return
        for p in paths:
            if p not in self.config_manager.gif_paths:
                self.config_manager.gif_paths.append(p)
            if p not in self.config_manager.recent_gifs:
                self.config_manager.recent_gifs.insert(0, p)
        self.playlist_var.set(self.config_manager.gif_paths)
        self._reload_recent()
        self.save_config()
        self._update_preview()

    def _use_recent(self):
        selection = self.recent_list.curselection()
        if not selection:
            return
        idx = int(selection[0])
        path = self.config_manager.recent_gifs[idx]
        if path not in self.config_manager.gif_paths:
            self.config_manager.gif_paths.append(path)
        self.playlist_var.set(self.config_manager.gif_paths)
        self.save_config()
        self._update_preview()

    def remove_gif(self):
        selection = self.listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        if 0 <= idx < len(self.config_manager.gif_paths):
            self.config_manager.gif_paths.pop(idx)
        self.playlist_var.set(self.config_manager.gif_paths)
        self.save_config()
        self._update_preview()

    def reorder(self, direction: int):
        selection = self.listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        new_idx = max(0, min(len(self.config_manager.gif_paths) - 1, idx + direction))
        if new_idx == idx:
            return
        items = self.config_manager.gif_paths
        items[idx], items[new_idx] = items[new_idx], items[idx]
        self.playlist_var.set(items)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(new_idx)
        self.save_config()
        self._update_preview()
    def start_stream(self):
        if self.render_thread and self.render_thread.is_alive():
            return
        # Use cached sensor provider to avoid UI stalls
        self.render_thread = KrakenRenderThread(self._current_state, self.status_queue, sensor_provider=self.sensor_poller.get_cached)
        self.render_thread.start()
        self.status_label.configure(text="Avvio streaming...", foreground="blue")
        self.tray_manager.start()

    def stop_stream(self):
        if self.render_thread:
            thread = self.render_thread
            self.render_thread = None
            thread.stop()
            thread.join(timeout=1.0)
        self.status_label.configure(text="Streaming fermato.", foreground="red")

    def launch_ohm(self):
        exe_path = Path(resource_path(self.config_manager.ohm_path))
        if not exe_path.exists():
            messagebox.showerror("OHM", f"Impossibile trovare {exe_path}")
            return
        try:
            subprocess.Popen([str(exe_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.status_label.configure(text="OpenHardwareMonitor avviato.", foreground="green")
        except Exception as exc:
            messagebox.showerror("OHM", str(exc))

    def refresh_sensors(self):
        hw = HardwareMonitor()
        sensors = hw.available_sensors()
        if not sensors:
            messagebox.showwarning("Sensori", "Nessun sensore trovato. Avvia OpenHardwareMonitor.")
            return
        labels = "\n".join(label for _, label in sensors)
        messagebox.showinfo("Sensori disponibili", f"Rilevati {len(sensors)} sensori.\n\n{labels[:800]}")
        self._reload_sensors()

    def save_config(self):
        self.config_manager.playback_speed = float(self.speed_var.get())
        self.config_manager.rotation = int(self.rotation_var.get())
        self.config_manager.overlay_enabled = bool(self.overlay_enabled_var.get())
        self.config_manager.autostart_stream = bool(self.autostart_var.get())
        self.config_manager.autostart_windows = bool(self.autostart_win_var.get())
        self.config_manager.keep_tray_on_close = bool(self.keep_tray_var.get())
        self.config_manager.start_minimized_to_tray = bool(self.start_min_tray_var.get())
        self.config_manager.preset_mode = self.preset_mode_var.get()
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(self.config_manager.to_json(), fh, indent=2)

    def _current_state(self) -> Dict:
        with self.state_lock:
            return {
                "playlist": list(self.config_manager.gif_paths),
                "speed": float(self.speed_var.get()),
                "rotation": int(self.rotation_var.get()),
                "overlay_items": list(self.config_manager.items),
                "overlay_enabled": bool(self.overlay_enabled_var.get()),
                "font_path": self.config_manager.font_path,
            }

    def _poll_status(self):
        try:
            while True:
                text = self.status_queue.get_nowait()
                self.status_label.configure(text=text, foreground="blue")
                self._append_log(text)
        except queue.Empty:
            pass
        self.after(300, self._poll_status)

    def _append_log(self, text: str):
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {text}"
        self.log_lines.append(line)
        self.log_lines = self.log_lines[-500:]  # keep last 500
        if self.log_text:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

    def _open_log(self):
        if self.log_window and tk.Toplevel.winfo_exists(self.log_window):
            self.log_window.lift()
            return
        self.log_window = tk.Toplevel(self)
        self.log_window.title("Log live")
        self.log_window.geometry("500x300")
        self.log_text = tk.Text(self.log_window, bg=CONTROL, fg=TEXT, state="disabled")
        self.log_text.pack(fill="both", expand=True)
        for line in self.log_lines:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            self.log_text.configure(state="disabled")
        self.log_text.see("end")

    @staticmethod
    def _camify_preview(img: Image.Image) -> Image.Image:
        """Wrap preview in a NZXT-like circular badge."""
        size = min(img.size)
        base = Image.new("RGBA", (size, size), (12, 13, 16, 255))
        draw = ImageDraw.Draw(base)
        draw.ellipse((2, 2, size - 2, size - 2), fill=(18, 19, 24, 255))
        ring_color = (32, 36, 44, 255)
        draw.ellipse((8, 8, size - 8, size - 8), fill=ring_color)
        inner = int(size * 0.88)
        mask = Image.new("L", (inner, inner), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, inner, inner), fill=255)
        inner_img = img.resize((inner, inner), Image.Resampling.LANCZOS)
        offset = ((size - inner) // 2, (size - inner) // 2)
        base.paste(inner_img, offset, mask)
        return base

    def _update_preview(self):
        if not self.config_manager.gif_paths:
            self.preview_label.configure(text="Nessuna GIF selezionata")
            return
        path = self.config_manager.gif_paths[0]
        rotation_stream = int(self.rotation_var.get()) % 360
        rotation_preview = 0  # keep preview upright to match device view
        try:
            if path != self._preview_path or not self._preview_frames:
                frames, durations = self.preview_cache.load(path, rotation=rotation_preview)
                self._preview_frames = frames
                self._preview_durations = durations
                self._preview_path = path
                self._preview_frame_idx = 0
            base = self._preview_frames[self._preview_frame_idx % len(self._preview_frames)].copy()
        except Exception:
            self.preview_label.configure(text="Preview non disponibile")
            return
        if self.overlay_enabled_var.get():
            now = time.time()
            if not self._preview_overlay or (now - self._preview_overlay_ts > 0.5):
                snap = self.sensor_poller.get_cached()
                if snap:
                    self.preview_snapshot_cache = snap
                else:
                    snap = self.preview_snapshot_cache
                self._preview_overlay = self.preview_renderer.render_overlay(self.config_manager.items, self.sensor_poller.hw, snap, rotation=rotation_preview)
                self._preview_overlay_ts = now
            if self._preview_overlay:
                base.alpha_composite(self._preview_overlay)
        img = base.resize((360, 360), Image.Resampling.LANCZOS)
        cam_img = self._camify_preview(img)
        photo = ImageTk.PhotoImage(cam_img)
        self.preview_label.configure(image=photo, text="")
        self.preview_label.image = photo

    def _preview_tick(self):
        self._preview_frame_idx = (self._preview_frame_idx + 1) % max(1, len(self._preview_frames))
        delay = 50
        if self._preview_durations:
            try:
                delay = int(max(30, self._preview_durations[self._preview_frame_idx] * 1000 / max(0.1, float(self.speed_var.get()))))
            except Exception:
                delay = 50
        self._update_preview()
        self.after(delay, self._preview_tick)

    def _auto_start(self):
        if self.autostart_var.get() and self.config_manager.gif_paths:
            self.start_stream()

    def _ensure_startup_entry(self):
        if self.autostart_win_var.get():
            self._set_run_key(True)

    def _toggle_startup(self):
        enabled = self.autostart_win_var.get()
        self._set_run_key(enabled)
        self.save_config()

    def _set_run_key(self, enable: bool):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
                if enable:
                    exe_path = sys.executable if getattr(sys, "frozen", False) else str(Path(__file__).resolve())
                    winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, exe_path)
                else:
                    try:
                        winreg.DeleteValue(key, RUN_VALUE_NAME)
                    except FileNotFoundError:
                        pass
        except Exception:
            messagebox.showwarning("Autostart", "Non è stato possibile aggiornare l'avvio con Windows.")

    def _reload_recent(self):
        self.recent_list.delete(0, "end")
        for path in self.config_manager.recent_gifs[:15]:
            self.recent_list.insert("end", path)

    def _reload_sensors(self):
        # Friendly list is fixed; keep snapshot cached
        snap = self.sensor_poller.get_snapshot()
        self.sensor_options = [(sid, meta.get("name", "")) for sid, meta in snap.items() if meta.get("value") is not None]
        # Keep current selection or default to first friendly
        if not self.sensor_display_var.get():
            self.sensor_display_var.set(FRIENDLY_SENSORS[0])
        return self.sensor_options

    def _on_sensor_selected(self, _event=None):
        display = self.sensor_display_var.get()
        # Friendly selection
        self.sensor_var.set(display)
        if display:
            self.primary_sensor_label.set(display)
        self._refresh_sensor_info()
        # Apply layout immediately to mimic CAM behavior
        self.apply_preset_layout()

    def _on_reading_changed(self, _event=None):
        # Any change in reading combos re-applies the preset layout
        self.apply_preset_layout()

    def _refresh_reading_visibility(self):
        mode = self.preset_mode_var.get()
        # Show only rows that make sense for the preset
        for i, row in enumerate(self.reading_rows):
            if mode == "Single Infographic + GIF" and i > 0:
                row.pack_forget()
            elif mode == "Dual Infographic + GIF" and i > 1:
                row.pack_forget()
            else:
                if not row.winfo_ismapped():
                    row.pack(fill="x", pady=4)

    def _refresh_sensor_info(self):
        choice = self.sensor_display_var.get()
        snap = self.sensor_poller.get_snapshot()
        sid = resolve_friendly_sensor_id(choice, snap)
        if sid and sid in snap:
            meta = snap[sid]
            val = meta.get("value")
            stype = meta.get("type", "").lower()
            if stype == "load":
                suffix = "%"
            elif stype == "clock":
                suffix = " MHz"
            elif stype == "temperature":
                suffix = "°C"
            elif stype == "data":
                suffix = " MB"
            else:
                suffix = ""
            if isinstance(val, (int, float)):
                text_val = f"{val:.0f}{suffix}"
            else:
                text_val = "-"
            self.sensor_info_var.set(f"{meta.get('name','')} ({meta.get('type','')}) • {text_val}")
        else:
            self.sensor_info_var.set("Sensore non rilevato. Avvia OpenHardwareMonitor.")

    def _on_preview_click(self, event):
        # Allow dragging overlay items directly on preview
        if not self.config_manager.items:
            return
        if not self.preview_label.image:
            return
        idx = 0
        if self.overlay_tree:
            selection = self.overlay_tree.selection()
            if selection:
                idx = int(selection[0])
        if idx >= len(self.config_manager.items):
            return
        # Compute normalized position based on preview size (320x320)
        size = 320
        x = max(0.0, min(1.0, event.x / size))
        y = max(0.0, min(1.0, event.y / size))
        item = self.config_manager.items[idx]
        item.pos_x = x
        item.pos_y = y
        # Reflect in UI fields
        self.field_pos_x.set(x)
        self.field_pos_y.set(y)
        self._reload_overlay_tree()
        self.overlay_tree.selection_set(str(idx))
        self.save_config()
        self._update_preview()

    def _start_profile_watcher(self):
        if self.profile_watcher and self.profile_watcher.is_alive():
            return
        self.profile_watcher = ProfileWatcher(self._get_profiles, self._apply_profile, self.status_queue)
        self.profile_watcher.start()

    def _get_profiles(self) -> List[Profile]:
        return list(self.config_manager.profiles)

    def _apply_profile(self, profile: Profile):
        with self.state_lock:
            self.config_manager.gif_paths = list(profile.gif_paths) or self.config_manager.gif_paths
            self.config_manager.playback_speed = profile.playback_speed
            self.config_manager.rotation = profile.rotation
            self.config_manager.overlay_enabled = profile.overlay_enabled
            if profile.items:
                self.config_manager.items = [OverlayItem.from_dict(i.to_dict()) for i in profile.items]
        self.playlist_var.set(self.config_manager.gif_paths)
        self.speed_var.set(self.config_manager.playback_speed)
        self.rotation_var.set(self.config_manager.rotation)
        self.overlay_enabled_var.set(self.config_manager.overlay_enabled)
        self._reload_overlay_tree()
        self._update_preview()
        self.save_config()
        self.tray_manager.start()  # refresh menu with latest profiles

    def apply_selected_profile(self):
        sel = self.profile_list.curselection()
        if not sel:
            return
        profile = self.config_manager.profiles[int(sel[0])]
        self._apply_profile(profile)

    def copy_to_profile(self):
        name = self.profile_name_var.get().strip() or "Profilo"
        processes = [p.strip() for p in self.profile_process_var.get().split(",") if p.strip()]
        profile = Profile(
            name=name,
            processes=processes,
            gif_paths=list(self.config_manager.gif_paths),
            playback_speed=float(self.speed_var.get()),
            rotation=int(self.rotation_var.get()),
            overlay_enabled=bool(self.overlay_enabled_var.get()),
            items=[OverlayItem.from_dict(i.to_dict()) for i in self.config_manager.items],
        )
        self.config_manager.profiles.append(profile)
        self.profile_list_var.set([p.name for p in self.config_manager.profiles])
        self.save_config()

    def apply_preset_layout(self):
        mode = self.preset_mode_var.get()
        snap = self.sensor_poller.get_snapshot()
        def sensor_id_from(display: str) -> str:
            sid = resolve_friendly_sensor_id(display, snap)
            if sid:
                return sid
            if display and display.endswith(")"):
                return display.split("(")[-1].rstrip(")")
            return ""
        def meta_from(display: str):
            mapping = {
                "Temperatura CPU": ("Temperature", "{value:.0f}°C", "CPU"),
                "Temperatura GPU": ("Temperature", "{value:.0f}°C", "GPU"),
                "Temperatura Liquido": ("Temperature", "{value:.0f}°C", "Liquid"),
                "Carico CPU": ("Load", "{value:.0f}%", "CPU Load"),
                "Carico GPU": ("Load", "{value:.0f}%", "GPU Load"),
                "Utilizzo RAM": ("Load", "{value:.0f}%", "RAM"),
                "Velocità Clock CPU": ("Clock", "{value:.0f} MHz", "CPU Clock"),
                "Velocità Clock GPU": ("Clock", "{value:.0f} MHz", "GPU Clock"),
                "Consumo GPU": ("Power", "{value:.0f} W", "GPU Power"),
                "RAM Utilizzata": ("Data", "{value:.1f} GB", "RAM Used"),
                "GPU Memoria Dedicata": ("Data", "{value:.1f}", "GPU VRAM"),
                "Personalizzato": ("Temperature", "{value}", "Custom"),
            }
            return mapping.get(display, ("Temperature", "{value}", display or "Sensor"))

        primary_display = self.primary_sensor_label.get() or FRIENDLY_SENSORS[0]
        sec1_display = self.secondary1_sensor_label.get() or primary_display
        sec2_display = self.secondary2_sensor_label.get() or sec1_display

        primary_id = sensor_id_from(primary_display)
        sec1_id = sensor_id_from(sec1_display) or primary_id
        sec2_id = sensor_id_from(sec2_display) or sec1_id
        primary_type, primary_fmt, primary_lbl = meta_from(primary_display)
        sec1_type, sec1_fmt, sec1_lbl = meta_from(sec1_display)
        sec2_type, sec2_fmt, sec2_lbl = meta_from(sec2_display)

        items: List[OverlayItem] = []
        if mode == "Single Infographic + GIF":
            items.append(OverlayItem(label=primary_lbl, sensor_type=primary_type, sensor_id=primary_id, format=primary_fmt, font_size=70, pos_x=0.5, pos_y=0.55, auto_color=True))
        elif mode == "Dual Infographic + GIF":
            items.append(OverlayItem(label=primary_lbl, sensor_type=primary_type, sensor_id=primary_id, format=primary_fmt, font_size=60, pos_x=0.38, pos_y=0.58, auto_color=True))
            items.append(OverlayItem(label=sec1_lbl, sensor_type=sec1_type, sensor_id=sec1_id, format=sec1_fmt, font_size=60, pos_x=0.62, pos_y=0.58, auto_color=True))
        else:
            items.append(OverlayItem(label=primary_lbl, sensor_type=primary_type, sensor_id=primary_id, format=primary_fmt, font_size=52, pos_x=0.32, pos_y=0.62, auto_color=True))
            items.append(OverlayItem(label=sec1_lbl, sensor_type=sec1_type, sensor_id=sec1_id, format=sec1_fmt, font_size=52, pos_x=0.68, pos_y=0.62, auto_color=True))
            items.append(OverlayItem(label=sec2_lbl, sensor_type=sec2_type, sensor_id=sec2_id, format=sec2_fmt, font_size=44, pos_x=0.5, pos_y=0.30, auto_color=True))
        self.config_manager.items = items
        self._refresh_reading_visibility()
        self._reload_overlay_tree()
        self._update_preview()
        self.save_config()

    def _on_preset_changed(self, _event=None):
        self.apply_preset_layout()

    def save_profile(self):
        name = self.profile_name_var.get().strip()
        if not name:
            messagebox.showwarning("Profilo", "Inserisci un nome profilo.")
            return
        processes = [p.strip() for p in self.profile_process_var.get().split(",") if p.strip()]
        existing = next((p for p in self.config_manager.profiles if p.name == name), None)
        if existing:
            existing.processes = processes
            existing.gif_paths = list(self.config_manager.gif_paths)
            existing.playback_speed = float(self.speed_var.get())
            existing.rotation = int(self.rotation_var.get())
            existing.overlay_enabled = bool(self.overlay_enabled_var.get())
            existing.items = [OverlayItem.from_dict(i.to_dict()) for i in self.config_manager.items]
        else:
            self.config_manager.profiles.append(
                Profile(
                    name=name,
                    processes=processes,
                    gif_paths=list(self.config_manager.gif_paths),
                    playback_speed=float(self.speed_var.get()),
                    rotation=int(self.rotation_var.get()),
                    overlay_enabled=bool(self.overlay_enabled_var.get()),
                    items=[OverlayItem.from_dict(i.to_dict()) for i in self.config_manager.items],
                )
            )
        self.profile_list_var.set([p.name for p in self.config_manager.profiles])
        self.save_config()

    def on_close(self):
        if self.exiting:
            return
        if self.keep_tray_var.get():
            self.withdraw()
            self.tray_manager.start()
            return
        self.exit_app()

    def exit_app(self):
        if self.exiting:
            return
        self.exiting = True
        try:
            self.tray_manager.stop()
        except Exception:
            pass
        self.stop_stream()
        if self.profile_watcher:
            self.profile_watcher.stop()
            try:
                self.profile_watcher.join(timeout=1.0)
            except Exception:
                pass
        if self.sensor_poller:
            self.sensor_poller.stop()
            try:
                self.sensor_poller.join(timeout=1.0)
            except Exception:
                pass
        self.save_config()
        # Forcefully terminate to avoid lingering tray threads
        threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
        try:
            self.destroy()
        finally:
            os._exit(0)


if __name__ == "__main__":
    app = KrakenGUI()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
