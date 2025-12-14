import json
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser

from PIL import Image, ImageDraw, ImageFont, ImageSequence
import wmi

import driver


CONFIG_PATH = Path("overlay_config.json")
DEFAULT_FONT = "fonts/Morvien-Regular.ttf"
DEFAULT_OVERLAY_COLOR = "#FFFFFF"


def resource_path(rel_path: str) -> str:
    """Return absolute path both for dev and PyInstaller."""
    if hasattr(sys, "_MEIPASS"):
        return str(Path(sys._MEIPASS, rel_path))
    return str(Path(__file__).resolve().parent / rel_path)


@dataclass
class OverlayItem:
    label: str = "CPU"
    sensor_type: str = "Temperature"
    match: str = "cpu"
    sensor_id: str = ""
    format: str = "{value:.0f}°C"
    color: str = DEFAULT_OVERLAY_COLOR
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
            format=data.get("format", "{value:.0f}°C"),
            color=data.get("color", DEFAULT_OVERLAY_COLOR),
            font_size=int(data.get("font_size", 46)),
            pos_x=float(data.get("pos_x", 0.5)),
            pos_y=float(data.get("pos_y", 0.2)),
            show_value=bool(data.get("show_value", True)),
        )

    def to_dict(self) -> Dict:
        return asdict(self)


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
        cfg.items = []
        for item in data.get("items", []):
            cfg.items.append(OverlayItem.from_dict(item))
        if not cfg.items:
            cfg.items = default_overlay_items()
        return cfg

    def to_json(self) -> Dict:
        return {
            "gif_paths": self.gif_paths,
            "recent_gifs": self.recent_gifs[:10],
            "playback_speed": self.playback_speed,
            "rotation": self.rotation,
            "overlay_enabled": self.overlay_enabled,
            "font_path": self.font_path,
            "ohm_path": self.ohm_path,
            "items": [item.to_dict() for item in self.items],
        }


def default_overlay_items() -> List[OverlayItem]:
    return [
        OverlayItem(label="CPU", sensor_type="Temperature", match="cpu package", format="{value:.0f}°C", pos_x=0.15, pos_y=0.20),
        OverlayItem(label="GPU", sensor_type="Temperature", match="gpu", format="{value:.0f}°C", pos_x=0.15, pos_y=0.35),
        OverlayItem(label="CPU Load", sensor_type="Load", match="cpu total", format="{value:.0f}%", pos_x=0.15, pos_y=0.50),
    ]


class HardwareMonitor:
    def __init__(self):
        self._wmi = None
        self._namespace = None
        self._last_refresh = 0.0
        self._cache: Dict[str, Dict] = {}

    def connect(self) -> bool:
        if self._wmi:
            return True
        for ns in ("root\\LibreHardwareMonitor", "root\\OpenHardwareMonitor"):
            try:
                self._wmi = wmi.WMI(namespace=ns)
                self._namespace = ns
                return True
            except Exception:
                continue
        return False

    def refresh(self, force: bool = False) -> Dict[str, Dict]:
        now = time.time()
        if not force and self._cache and now - self._last_refresh < 0.8:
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
        items = []
        for sid, meta in sensors.items():
            items.append((sid, f"{meta['type']} - {meta['name']}"))
        return sorted(items, key=lambda x: x[1])

    def resolve_value(self, item: OverlayItem, snapshot: Dict[str, Dict]) -> Optional[float]:
        if item.sensor_id:
            meta = snapshot.get(item.sensor_id)
            if meta and meta.get("value") is not None:
                return meta["value"]
        match = item.match.lower().strip()
        for sid, meta in snapshot.items():
            if meta.get("type", "").lower() == item.sensor_type.lower() and match in meta.get("name", "").lower():
                return meta.get("value")
        return None


class GifCache:
    def __init__(self, resolution: Tuple[int, int]):
        self.resolution = resolution
        self.cache: Dict[str, Tuple[List[Image.Image], List[float]]] = {}
        self.lock = threading.Lock()

    def load(self, path: str) -> Tuple[List[Image.Image], List[float]]:
        norm = str(Path(path).expanduser().resolve())
        with self.lock:
            if norm in self.cache:
                return self.cache[norm]
        if not os.path.exists(norm):
            raise FileNotFoundError(norm)
        frames: List[Image.Image] = []
        durations: List[float] = []
        with Image.open(norm) as img:
            if getattr(img, "is_animated", False):
                for frame in ImageSequence.Iterator(img):
                    rgba = frame.convert("RGBA").resize(self.resolution, Image.Resampling.LANCZOS)
                    frames.append(rgba.copy())
                    durations.append(max(0.01, frame.info.get("duration", 33) / 1000.0))
            else:
                rgba = img.convert("RGBA").resize(self.resolution, Image.Resampling.LANCZOS)
                frames.append(rgba)
                durations.append(0.033)
        with self.lock:
            self.cache[norm] = (frames, durations)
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

    def render(self, base: Image.Image, items: List[OverlayItem], hw: HardwareMonitor, snapshot: Dict[str, Dict]) -> Image.Image:
        if not items:
            return base
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        for item in items:
            value = hw.resolve_value(item, snapshot)
            text = item.label or ""
            if item.show_value:
                formatted = ""
                if value is not None:
                    try:
                        formatted = item.format.format(value=value)
                    except Exception:
                        formatted = str(value)
                if text and formatted:
                    text = f"{text}: {formatted}"
                elif formatted:
                    text = formatted
            pos = (int(item.pos_x * base.size[0]), int(item.pos_y * base.size[1]))
            draw.text(
                pos,
                text,
                fill=self._color_tuple(item.color),
                font=self._font(item.font_size),
                anchor="mm",
                stroke_width=2,
                stroke_fill=(0, 0, 0, 255),
            )
        composed = base.convert("RGBA")
        composed.alpha_composite(overlay)
        return composed.convert("RGB")


class KrakenRenderThread(threading.Thread):
    def __init__(self, state_provider, status_queue: queue.Queue):
        super().__init__(daemon=True)
        self._state_provider = state_provider
        self._status_queue = status_queue
        self._stop = threading.Event()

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
            snapshot = hw.refresh()

            for path in playlist:
                if self._stop.is_set():
                    break
                try:
                    frames, durations = cache.load(path)
                except Exception as exc:
                    self._push_status(f"Errore GIF {path}: {exc}")
                    continue
                for frame, dur in zip(frames, durations):
                    if self._stop.is_set():
                        break
                    snap = hw.refresh()
                    img = frame
                    if overlay_enabled:
                        img = renderer.render(frame, items, hw, snap)
                    if rotation:
                        img = img.rotate(rotation, expand=False)
                    payload = lcd.imageToFrame(img)
                    lcd.writeFrame(payload)
                    wait = max(0.01, dur / speed)
                    end_time = time.time() + wait
                    while time.time() < end_time:
                        if self._stop.is_set():
                            break
                        time.sleep(0.01)
        self._push_status("Streaming fermato.")


class KrakenGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Kraken Elite Overlay")
        self.geometry("1024x720")
        self.minsize(900, 640)
        self.config_manager = OverlayConfig.from_json(CONFIG_PATH)
        self.state_lock = threading.Lock()
        self.render_thread: Optional[KrakenRenderThread] = None
        self.status_queue: queue.Queue = queue.Queue()

        self.playlist_var = tk.StringVar(value=self.config_manager.gif_paths)
        self.speed_var = tk.DoubleVar(value=self.config_manager.playback_speed)
        self.rotation_var = tk.IntVar(value=self.config_manager.rotation)
        self.overlay_enabled_var = tk.BooleanVar(value=self.config_manager.overlay_enabled)

        self._build_ui()
        self.after(250, self._poll_status)

    def _build_ui(self):
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        frame_playlist = ttk.Frame(notebook, padding=10)
        frame_overlay = ttk.Frame(notebook, padding=10)
        notebook.add(frame_playlist, text="GIF e velocità")
        notebook.add(frame_overlay, text="Overlay")

        # Playlist
        left = ttk.Frame(frame_playlist)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="GIF selezionate").pack(anchor="w")
        self.listbox = tk.Listbox(left, listvariable=self.playlist_var, selectmode=tk.SINGLE)
        self.listbox.pack(fill="both", expand=True, pady=6)
        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Aggiungi GIF", command=self.add_gif).pack(side="left", padx=2)
        ttk.Button(btns, text="Rimuovi", command=self.remove_gif).pack(side="left", padx=2)
        ttk.Button(btns, text="Sposta su", command=lambda: self.reorder(-1)).pack(side="left", padx=2)
        ttk.Button(btns, text="Sposta giù", command=lambda: self.reorder(1)).pack(side="left", padx=2)

        right = ttk.Frame(frame_playlist)
        right.pack(side="right", fill="y", padx=8)
        ttk.Label(right, text="Velocità (0.1x - 3x)").pack(anchor="w")
        ttk.Scale(right, from_=0.1, to=3.0, variable=self.speed_var, orient="horizontal").pack(fill="x")
        ttk.Label(right, text="Rotazione (gradi)").pack(anchor="w", pady=(10, 0))
        ttk.Combobox(right, textvariable=self.rotation_var, values=[0, 90, 180, 270], state="readonly").pack(fill="x")
        ttk.Checkbutton(right, text="Abilita overlay", variable=self.overlay_enabled_var).pack(anchor="w", pady=(10, 0))
        ttk.Button(right, text="Avvia streaming", command=self.start_stream).pack(fill="x", pady=10)
        ttk.Button(right, text="Ferma", command=self.stop_stream).pack(fill="x")
        self.status_label = ttk.Label(right, text="Pronto.", foreground="green")
        self.status_label.pack(anchor="w", pady=(14, 0))

        # Overlay tab
        overlay_top = ttk.Frame(frame_overlay)
        overlay_top.pack(fill="both", expand=True)
        self.overlay_tree = ttk.Treeview(
            overlay_top,
            columns=("label", "type", "match", "format", "pos"),
            show="headings",
            height=10,
        )
        for col, title, width in [
            ("label", "Etichetta", 120),
            ("type", "Tipo", 90),
            ("match", "Filtro", 180),
            ("format", "Formato", 130),
            ("pos", "Posizione", 100),
        ]:
            self.overlay_tree.heading(col, text=title)
            self.overlay_tree.column(col, width=width, anchor="w")
        self.overlay_tree.pack(side="left", fill="both", expand=True, pady=4)
        overlay_scroll = ttk.Scrollbar(overlay_top, orient="vertical", command=self.overlay_tree.yview)
        overlay_scroll.pack(side="left", fill="y")
        self.overlay_tree.configure(yscrollcommand=overlay_scroll.set)
        self.overlay_tree.bind("<<TreeviewSelect>>", self._on_select_overlay)

        editor = ttk.Frame(overlay_top, padding=8)
        editor.pack(side="right", fill="y")
        self.field_label = tk.StringVar(value="CPU")
        self.field_type = tk.StringVar(value="Temperature")
        self.field_match = tk.StringVar(value="cpu")
        self.field_format = tk.StringVar(value="{value:.0f}°C")
        self.field_font_size = tk.IntVar(value=46)
        self.field_color = tk.StringVar(value=DEFAULT_OVERLAY_COLOR)
        self.field_pos_x = tk.DoubleVar(value=0.5)
        self.field_pos_y = tk.DoubleVar(value=0.2)

        ttk.Label(editor, text="Etichetta").grid(row=0, column=0, sticky="w")
        ttk.Entry(editor, textvariable=self.field_label).grid(row=0, column=1, sticky="ew")
        ttk.Label(editor, text="Tipo sensore").grid(row=1, column=0, sticky="w")
        ttk.Combobox(editor, textvariable=self.field_type, values=["Temperature", "Load", "Clock", "Fan", "Data"], state="readonly").grid(row=1, column=1, sticky="ew")
        ttk.Label(editor, text="Filtro nome").grid(row=2, column=0, sticky="w")
        ttk.Entry(editor, textvariable=self.field_match).grid(row=2, column=1, sticky="ew")
        ttk.Label(editor, text="Formato").grid(row=3, column=0, sticky="w")
        ttk.Entry(editor, textvariable=self.field_format).grid(row=3, column=1, sticky="ew")
        ttk.Label(editor, text="Font size").grid(row=4, column=0, sticky="w")
        ttk.Spinbox(editor, from_=12, to=120, textvariable=self.field_font_size).grid(row=4, column=1, sticky="ew")
        ttk.Label(editor, text="Colore (#RRGGBB)").grid(row=5, column=0, sticky="w")
        color_row = ttk.Frame(editor)
        color_row.grid(row=5, column=1, sticky="ew")
        ttk.Entry(color_row, textvariable=self.field_color).pack(side="left", fill="x", expand=True)
        ttk.Button(color_row, text="Scegli", command=self._pick_color).pack(side="left", padx=4)
        ttk.Label(editor, text="Pos X (0-1)").grid(row=6, column=0, sticky="w")
        ttk.Spinbox(editor, from_=0.0, to=1.0, increment=0.01, textvariable=self.field_pos_x).grid(row=6, column=1, sticky="ew")
        ttk.Label(editor, text="Pos Y (0-1)").grid(row=7, column=0, sticky="w")
        ttk.Spinbox(editor, from_=0.0, to=1.0, increment=0.01, textvariable=self.field_pos_y).grid(row=7, column=1, sticky="ew")

        btn_row = ttk.Frame(editor)
        btn_row.grid(row=8, column=0, columnspan=2, pady=8)
        ttk.Button(btn_row, text="Aggiungi / Aggiorna", command=self.add_or_update_overlay).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Rimuovi", command=self.remove_overlay).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Ricarica sensori", command=self.refresh_sensors).pack(side="left", padx=2)

        editor.columnconfigure(1, weight=1)

        action_row = ttk.Frame(frame_overlay)
        action_row.pack(fill="x", pady=4)
        ttk.Button(action_row, text="Avvia OpenHardwareMonitor", command=self.launch_ohm).pack(side="left", padx=2)
        ttk.Button(action_row, text="Salva configurazione", command=self.save_config).pack(side="left", padx=2)

        self._reload_overlay_tree()

    def _pick_color(self):
        color = colorchooser.askcolor(title="Colore testo", initialcolor=self.field_color.get())
        if color and color[1]:
            self.field_color.set(color[1])

    def _on_select_overlay(self, _event=None):
        selection = self.overlay_tree.selection()
        if not selection:
            return
        idx = int(selection[0])
        item = self.config_manager.items[idx]
        self.field_label.set(item.label)
        self.field_type.set(item.sensor_type)
        self.field_match.set(item.match)
        self.field_format.set(item.format)
        self.field_font_size.set(item.font_size)
        self.field_color.set(item.color)
        self.field_pos_x.set(item.pos_x)
        self.field_pos_y.set(item.pos_y)

    def add_or_update_overlay(self):
        selection = self.overlay_tree.selection()
        new_item = OverlayItem(
            label=self.field_label.get().strip(),
            sensor_type=self.field_type.get().strip() or "Temperature",
            match=self.field_match.get().strip(),
            format=self.field_format.get().strip() or "{value}",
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

    def remove_overlay(self):
        selection = self.overlay_tree.selection()
        if not selection:
            return
        idx = int(selection[0])
        if 0 <= idx < len(self.config_manager.items):
            self.config_manager.items.pop(idx)
        self._reload_overlay_tree()
        self.save_config()

    def _reload_overlay_tree(self):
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
        self.save_config()

    def remove_gif(self):
        selection = self.listbox.curselection()
        if not selection:
            return
        idx = int(selection[0])
        if 0 <= idx < len(self.config_manager.gif_paths):
            self.config_manager.gif_paths.pop(idx)
        self.playlist_var.set(self.config_manager.gif_paths)
        self.save_config()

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

    def start_stream(self):
        if self.render_thread and self.render_thread.is_alive():
            messagebox.showinfo("Streaming", "Lo streaming è già attivo.")
            return
        self.render_thread = KrakenRenderThread(self._current_state, self.status_queue)
        self.render_thread.start()
        self.status_label.configure(text="Avvio streaming...", foreground="blue")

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
        names = "\n".join(label for _, label in sensors[:30])
        messagebox.showinfo("Sensori disponibili", f"Rilevati {len(sensors)} sensori.\n\n{names}")

    def save_config(self):
        self.config_manager.playback_speed = float(self.speed_var.get())
        self.config_manager.rotation = int(self.rotation_var.get())
        self.config_manager.overlay_enabled = bool(self.overlay_enabled_var.get())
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
        except queue.Empty:
            pass
        self.after(300, self._poll_status)

    def on_close(self):
        self.stop_stream()
        self.save_config()
        self.destroy()


if __name__ == "__main__":
    app = KrakenGUI()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
