"""
main_window.py
Ana uygulama penceresi — Aşama 3
"""

import logging
import os
import subprocess
import threading
import platform
import customtkinter as ctk
from tkinter import Canvas, filedialog, messagebox, Menu

from src.core.drive_detector import (
    detect_emuelec_drives,
    get_system_roms,
    format_size,
)
from src.core.rom_manager import add_roms, delete_games, build_file_dialog_filter
from src.core.gamelist import write_game_entry, read_gamelist, GamelistError
from src.core.scraper import IGDBScraper, ScraperError
from src.core import config
from src.ui.toast import ToastManager
from src.ui.wheel import wheel_units
from src.ui.dialogs import OverwriteDialog
from src.ui.settings_window import SettingsWindow

log = logging.getLogger(__name__)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

SYSTEM_LABELS = {
    "atari2600": "Atari 2600", "atari7800": "Atari 7800", "c64": "Commodore 64",
    "dreamcast": "Dreamcast", "fba": "FBA", "fds": "Famicom Disk",
    "gamegear": "Game Gear", "gb": "Game Boy", "gba": "Game Boy Advance",
    "gbc": "Game Boy Color", "genesis": "Genesis", "mame": "MAME",
    "mastersystem": "Master System", "megadrive": "Mega Drive", "n64": "Nintendo 64",
    "nds": "Nintendo DS", "neogeo": "Neo Geo", "nes": "NES",
    "ngp": "Neo Geo Pocket", "ngpc": "Neo Geo Pocket Color", "pce": "PC Engine",
    "pcengine": "PC Engine", "psp": "PSP", "psx": "PlayStation",
    "saturn": "Saturn", "scummvm": "ScummVM", "sega32x": "Sega 32X",
    "segacd": "Sega CD", "snes": "SNES", "supergrafx": "SuperGrafx",
    "tg16": "TurboGrafx-16", "vectrex": "Vectrex", "virtualboy": "Virtual Boy",
    "wonderswan": "WonderSwan", "wonderswancolor": "WonderSwan Color",
    "x68000": "X68000", "zxspectrum": "ZX Spectrum",
}



def system_label(system_name: str) -> str:
    """Klasör adından görünen ad (SNES, snes, Snes → "SNES")."""
    return SYSTEM_LABELS.get(system_name.lower(), system_name.upper())


IS_MAC = platform.system() == "Darwin"
ROW_HEIGHT = 36
FONT_SIZE = 13

COLOR_ROW_EVEN     = "#383838"
COLOR_ROW_ODD      = "#2e2e2e"
COLOR_ROW_SELECTED = "#1f538d"
COLOR_ROW_HOVER    = "#444444"
COLOR_TEXT         = "#e0e0e0"
COLOR_TEXT_DIM     = "#888888"
COLOR_EMPTY_TEXT   = "#666666"
COLOR_BG           = "#1a1a1a"
COLOR_HAS_META     = "#2a5c2a"


class VirtualListbox(ctk.CTkFrame):
    def __init__(self, master, on_selection_change=None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._items = []
        self._selected = set()
        self._last_clicked = None
        self._hover_idx = None
        self._row_height = ROW_HEIGHT
        self._on_selection_change = on_selection_change
        self._on_context_menu = None   # (roms, x_root, y_root) -> None
        self._has_metadata = set()

        self._canvas = Canvas(self, bg=COLOR_BG, bd=0, highlightthickness=0, relief="flat",
                             yscrollincrement=ROW_HEIGHT)  # 1 "unit" = 1 satır
        self._canvas.grid(row=0, column=0, sticky="nsew")

        self._scrollbar = ctk.CTkScrollbar(self, command=self._yview_and_redraw)
        self._scrollbar.grid(row=0, column=1, sticky="ns")
        self._canvas.configure(yscrollcommand=self._scrollbar.set)

        self._canvas.bind("<Configure>", self._on_resize)
        # Fare tekerleği: macOS/Windows <MouseWheel>, Linux (X11) Button-4/5
        self._canvas.bind("<MouseWheel>", self._on_mousewheel)
        self._canvas.bind("<Button-4>", self._on_mousewheel)
        self._canvas.bind("<Button-5>", self._on_mousewheel)
        self._canvas.bind("<Button-1>", self._on_click)
        self._canvas.bind("<Button-2>", self._on_right_click)   # macOS sağ tık
        self._canvas.bind("<Button-3>", self._on_right_click)   # Windows/Linux sağ tık
        self._canvas.bind("<Motion>", self._on_hover)
        self._canvas.bind("<Leave>", self._on_leave)

    def _yview_and_redraw(self, *args):
        self._canvas.yview(*args)
        self._redraw()

    def set_items(self, items):
        self._items = items
        self._selected = set()
        self._last_clicked = None
        self._hover_idx = None
        self._has_metadata = set()
        self._canvas.yview_moveto(0)
        self._redraw()
        if self._on_selection_change:
            self._on_selection_change([])

    def get_view_state(self):
        """Kaydırma konumu ve seçili ROM yolları (liste yenilenince geri yüklemek için)."""
        return {
            "yview": self._canvas.yview()[0],
            "selected_paths": [r["path"] for r in self.get_selected_items()],
        }

    def restore_view_state(self, state):
        paths = set(state.get("selected_paths", []))
        self._selected = {i for i, r in enumerate(self._items) if r["path"] in paths}
        self._canvas.update_idletasks()
        self._redraw()  # scrollregion önce ayarlanmalı
        self._canvas.yview_moveto(state.get("yview", 0))
        self._redraw()
        if self._on_selection_change:
            self._on_selection_change(self.get_selected_items())

    def set_metadata_indices(self, indices: set):
        self._has_metadata = indices
        self._redraw()

    def clear(self):
        self._items = []
        self._selected = set()
        self._last_clicked = None
        self._hover_idx = None
        self._has_metadata = set()
        self._canvas.delete("all")
        self._canvas.configure(scrollregion=(0, 0, 0, 0))
        if self._on_selection_change:
            self._on_selection_change([])

    def show_message(self, text):
        self._canvas.delete("all")
        self._canvas.update_idletasks()
        w = self._canvas.winfo_width() or 600
        h = self._canvas.winfo_height() or 400
        self._canvas.create_text(w // 2, h // 2, text=text,
            fill=COLOR_EMPTY_TEXT, font=("Helvetica", 14), anchor="center")

    def get_selected_items(self):
        return [self._items[i] for i in sorted(self._selected) if i < len(self._items)]

    def select_all(self):
        self._selected = set(range(len(self._items)))
        self._redraw()
        if self._on_selection_change:
            self._on_selection_change(self.get_selected_items())

    def deselect_all(self):
        self._selected = set()
        self._redraw()
        if self._on_selection_change:
            self._on_selection_change([])

    def is_under_cursor(self, x_root, y_root):
        try:
            x = self._canvas.winfo_rootx()
            y = self._canvas.winfo_rooty()
            w = self._canvas.winfo_width()
            h = self._canvas.winfo_height()
            return x <= x_root <= x + w and y <= y_root <= y + h
        except Exception:
            return False

    def _on_mousewheel(self, event):
        units = wheel_units(event)
        if units:
            self._canvas.yview_scroll(units, "units")
            self._redraw()
        return "break"   # olayın 'all' bağlamalarına (CTkScrollableFrame) gitmesini engelle

    def _on_click(self, event):
        if not self._items:
            return
        idx = self._canvas_y_to_index(event.y)
        if idx is None or idx >= len(self._items):
            return

        multi = (event.state & 0x8) if IS_MAC else (event.state & 0x4)
        shift = event.state & 0x1

        if shift and self._last_clicked is not None:
            lo, hi = sorted([self._last_clicked, idx])
            if not multi:
                self._selected = set()
            for i in range(lo, hi + 1):
                self._selected.add(i)
        elif multi:
            if idx in self._selected:
                self._selected.discard(idx)
            else:
                self._selected.add(idx)
        else:
            self._selected = {idx}

        self._last_clicked = idx
        self._redraw()
        if self._on_selection_change:
            self._on_selection_change(self.get_selected_items())

    def _on_hover(self, event):
        idx = self._canvas_y_to_index(event.y)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_right_click(self, event):
        """Sağ tık — ilgili ROM'u seç ve context menu göster."""
        if not self._items:
            return
        idx = self._canvas_y_to_index(event.y)
        if idx is None or idx >= len(self._items):
            return

        # Sağ tıklanan ROM seçili değilse seçimi sıfırla
        if idx not in self._selected:
            self._selected = {idx}
            self._last_clicked = idx
            self._redraw()
            if self._on_selection_change:
                self._on_selection_change(self.get_selected_items())

        if self._on_context_menu:
            self._on_context_menu(
                self.get_selected_items(),
                event.x_root,
                event.y_root,
            )

    def _on_leave(self, event):
        self._hover_idx = None
        self._redraw()

    def _on_resize(self, event):
        self._redraw()

    def _canvas_y_to_index(self, canvas_y):
        abs_y = self._canvas.canvasy(canvas_y)
        idx = int(abs_y // self._row_height)
        return idx if 0 <= idx < len(self._items) else None

    def _redraw(self):
        self._canvas.delete("all")
        if not self._items:
            return

        w = self._canvas.winfo_width() or 800
        h = self._canvas.winfo_height() or 600
        total_h = len(self._items) * self._row_height
        self._canvas.configure(scrollregion=(0, 0, w, total_h))

        scroll_top = self._canvas.canvasy(0)
        scroll_bot = self._canvas.canvasy(h)
        first = max(0, int(scroll_top // self._row_height))
        last  = min(len(self._items), int(scroll_bot // self._row_height) + 2)

        for i in range(first, last):
            rom = self._items[i]
            y0 = i * self._row_height
            y1 = y0 + self._row_height

            if i in self._selected:
                bg = COLOR_ROW_SELECTED
            elif i == self._hover_idx:
                bg = COLOR_ROW_HOVER
            elif i in self._has_metadata:
                bg = COLOR_HAS_META
            elif i % 2 == 0:
                bg = COLOR_ROW_EVEN
            else:
                bg = COLOR_ROW_ODD

            self._canvas.create_rectangle(0, y0, w, y1, fill=bg, outline="")
            self._canvas.create_text(12, y0 + self._row_height // 2,
                text=os.path.splitext(rom["name"])[0],
                anchor="w", fill=COLOR_TEXT, font=("Helvetica", FONT_SIZE))
            self._canvas.create_text(w - 12, y0 + self._row_height // 2,
                text=format_size(rom["size"]),
                anchor="e", fill=COLOR_TEXT_DIM, font=("Helvetica", 11))


class MainWindow(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("EmuELEC ROM Manager")
        self.geometry("1100x720")
        self.minsize(900, 600)

        self.current_drive = None
        self.current_system = None
        self.all_roms = []
        self.filtered_roms = []
        self.emuelec_drives = []
        self._loading_system = None
        self._selected_roms = []
        self._gamelist_cache = {}
        self._pending_view_state = None

        self._build_ui()
        self.toast = ToastManager(self)
        self._scan_drives()

    def report_callback_exception(self, exc, val, tb):
        """Arayüz callback'lerindeki yakalanmamış hataları loglar ve kullanıcıya gösterir."""
        log.error("Arayüz hatası", exc_info=(exc, val, tb))
        try:
            self.toast.error(f"Beklenmeyen hata: {val}")
        except Exception:
            pass

    # ─── UI BUILDER ──────────────────────────────────────────────────────────

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_topbar()
        self._build_left_panel()
        self._build_right_panel()
        self._build_toolbar()
        self._build_statusbar()

    def _build_topbar(self):
        topbar = ctk.CTkFrame(self, height=56, corner_radius=0, fg_color=("gray85", "gray20"))
        topbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        topbar.grid_propagate(False)
        topbar.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            topbar, text="🎮 EmuELEC ROM Manager",
            font=ctk.CTkFont(size=16, weight="bold")
        ).grid(row=0, column=0, padx=16, pady=14, sticky="w")

        drive_frame = ctk.CTkFrame(topbar, fg_color="transparent")
        drive_frame.grid(row=0, column=1, padx=16, pady=10, sticky="e")

        ctk.CTkLabel(drive_frame, text="Cihaz:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 8))

        self.drive_var = ctk.StringVar(value="Taranıyor...")
        self.drive_menu = ctk.CTkOptionMenu(
            drive_frame, variable=self.drive_var,
            values=["Taranıyor..."], command=self._on_drive_selected,
            width=220, font=ctk.CTkFont(size=13),
        )
        self.drive_menu.pack(side="left")

        self.refresh_btn = ctk.CTkButton(
            drive_frame, text="↻  Yenile", width=90,
            command=self._scan_drives, font=ctk.CTkFont(size=13),
        )
        self.refresh_btn.pack(side="left", padx=(10, 0))

        ctk.CTkButton(
            drive_frame, text="⚙", width=36, height=36,
            font=ctk.CTkFont(size=16),
            fg_color="transparent", border_width=1,
            command=self._open_settings,
        ).pack(side="left", padx=(10, 0))

    def _build_left_panel(self):
        self.left_panel = ctk.CTkFrame(self, width=200, corner_radius=0, fg_color=("gray90", "gray17"))
        self.left_panel.grid(row=1, column=0, sticky="nsew")
        self.left_panel.grid_propagate(False)
        self.left_panel.grid_columnconfigure(0, weight=1)
        self.left_panel.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            self.left_panel, text="SİSTEMLER",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray50", "gray60")
        ).grid(row=0, column=0, padx=16, pady=(16, 8), sticky="w")

        self.systems_scroll = ctk.CTkScrollableFrame(
            self.left_panel, fg_color="transparent", corner_radius=0
        )
        self.systems_scroll.grid(row=1, column=0, sticky="nsew")
        self.systems_scroll.grid_columnconfigure(0, weight=1)
        self.system_buttons = {}
        # Sistem listesinin kaydırması CTkScrollableFrame'in kendi tekerlek desteğiyle yapılır.

    def _build_right_panel(self):
        self.right_panel = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.right_panel.grid(row=1, column=1, sticky="nsew")
        self.right_panel.grid_columnconfigure(0, weight=1)
        self.right_panel.grid_rowconfigure(1, weight=1)

        topbar = ctk.CTkFrame(self.right_panel, height=48, fg_color=("gray88", "gray18"), corner_radius=0)
        topbar.grid(row=0, column=0, sticky="ew")
        topbar.grid_propagate(False)
        topbar.grid_columnconfigure(0, weight=1)

        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", self._on_search_changed)

        ctk.CTkEntry(
            topbar, placeholder_text="🔍  ROM ara...",
            textvariable=self.search_var,
            height=34, font=ctk.CTkFont(size=13),
            border_width=0, fg_color=("gray80", "gray25"),
        ).grid(row=0, column=0, padx=12, pady=7, sticky="ew")

        self.select_all_btn = ctk.CTkButton(
            topbar, text="Tümü", width=60, height=30,
            font=ctk.CTkFont(size=12),
            fg_color="transparent", border_width=1,
            command=self._on_select_all,
        )
        self.select_all_btn.grid(row=0, column=1, padx=(0, 8), pady=9)

        self.progress_bar = ctk.CTkProgressBar(self.right_panel, mode="indeterminate", height=4, corner_radius=0)
        self.progress_bar.grid(row=0, column=0, sticky="sew")
        self.progress_bar.grid_remove()

        self.rom_list = VirtualListbox(
            self.right_panel,
            on_selection_change=self._on_selection_changed,
        )
        self.rom_list.grid(row=1, column=0, sticky="nsew")
        self.rom_list.show_message("← Soldan bir sistem seçin")
        self.rom_list._on_context_menu = self._show_context_menu

    def _build_toolbar(self):
        toolbar = ctk.CTkFrame(self, height=52, corner_radius=0, fg_color=("gray83", "gray18"))
        toolbar.grid(row=2, column=1, sticky="ew")
        toolbar.grid_propagate(False)

        self.add_btn = ctk.CTkButton(
            toolbar, text="＋  ROM Ekle",
            width=130, height=36, font=ctk.CTkFont(size=13),
            command=self._on_add_roms, state="disabled",
        )
        self.add_btn.pack(side="left", padx=12, pady=8)

        self.delete_btn = ctk.CTkButton(
            toolbar, text="🗑  Seçilileri Sil",
            width=150, height=36, font=ctk.CTkFont(size=13),
            fg_color="#8b1a1a", hover_color="#a02020",
            command=self._on_delete_roms, state="disabled",
        )
        self.delete_btn.pack(side="left", padx=(0, 8), pady=8)

        self.scrape_btn = ctk.CTkButton(
            toolbar, text="🔍  Scrape",
            width=110, height=36, font=ctk.CTkFont(size=13),
            fg_color="#1a4a7a", hover_color="#1a5a9a",
            command=self._on_scrape_selected, state="disabled",
        )
        self.scrape_btn.pack(side="left", padx=(0, 12), pady=8)

        self.selection_label = ctk.CTkLabel(
            toolbar, text="",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
        )
        self.selection_label.pack(side="left", padx=4)

    def _build_statusbar(self):
        statusbar = ctk.CTkFrame(self, height=30, corner_radius=0, fg_color=("gray80", "gray15"))
        statusbar.grid(row=3, column=0, columnspan=2, sticky="ew")
        statusbar.grid_propagate(False)

        self.status_label = ctk.CTkLabel(
            statusbar, text="Hazır",
            font=ctk.CTkFont(size=11), text_color=("gray40", "gray60"),
        )
        self.status_label.pack(side="left", padx=12, pady=6)

        self.rom_count_label = ctk.CTkLabel(
            statusbar, text="",
            font=ctk.CTkFont(size=11), text_color=("gray40", "gray60"),
        )
        self.rom_count_label.pack(side="right", padx=12, pady=6)

    # ─── CONTEXT MENU ────────────────────────────────────────────────────────

    CONTEXT_MENU_ITEMS = [
        {"label": "🔍  Scrape",             "action": "scrape",    "multi": True},
        {"label": "✏️  Metadata Düzenle",    "action": "edit_meta", "multi": False},
        {"separator": True},
        {"label": "📂  Dosya Konumunu Aç",  "action": "reveal",    "multi": False},
        {"separator": True},
        {"label": "🗑  Oyunu Sil",          "action": "delete",    "multi": True, "destructive": True},
    ]

    def _show_context_menu(self, roms, x_root, y_root):
        if not roms:
            return

        is_multi = len(roms) > 1
        menu = Menu(self, tearoff=0)

        for item in self.CONTEXT_MENU_ITEMS:
            if item.get("separator"):
                menu.add_separator()
                continue
            if is_multi and not item.get("multi", True):
                continue

            action = item["action"]
            label  = item["label"]
            cmd = lambda a=action, r=roms: self._on_context_action(a, r)
            kwargs = {"label": label, "command": cmd}
            if item.get("destructive"):
                kwargs["foreground"] = "red"
            menu.add_command(**kwargs)

        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()

    def _on_context_action(self, action: str, roms: list):
        if action == "scrape":
            self._start_scrape(roms)

        elif action == "delete":
            self._selected_roms = roms
            self._on_delete_roms()

        elif action == "reveal":
            if roms:
                self._reveal_in_finder(roms[0]["path"])

        elif action == "edit_meta":
            if roms:
                self._open_metadata_editor(roms[0])

    def _reveal_in_finder(self, path: str):
        try:
            if platform.system() == "Darwin":
                subprocess.run(["open", "-R", path])
            elif platform.system() == "Windows":
                subprocess.run(["explorer", "/select,", path])
            else:
                subprocess.run(["xdg-open", os.path.dirname(path)])
        except Exception as e:
            self.toast.error(f"Dosya konumu açılamadı: {e}")

    def _open_metadata_editor(self, rom: dict):
        from src.ui.metadata_editor import MetadataEditor
        system_path = os.path.join(
            self.current_drive["emuelec"]["games_path"],
            self.current_system
        )
        MetadataEditor(
            self, rom, system_path,
            on_save=self._reload_current_system
        )

    # ─── SETTINGS ────────────────────────────────────────────────────────────

    def _open_settings(self):
        SettingsWindow(self)

    # ─── DRIVE SCAN ──────────────────────────────────────────────────────────

    def _scan_drives(self):
        self._set_status("Sürücüler taranıyor...")
        self.refresh_btn.configure(state="disabled")
        self.drive_menu.configure(values=["Taranıyor..."])
        self.drive_var.set("Taranıyor...")
        threading.Thread(target=self._scan_drives_thread, daemon=True).start()

    def _scan_drives_thread(self):
        drives = detect_emuelec_drives()
        self.after(0, lambda: self._on_scan_complete(drives))

    def _on_scan_complete(self, drives):
        self.emuelec_drives = drives
        self.refresh_btn.configure(state="normal")

        if not drives:
            self.drive_menu.configure(values=["EmuELEC cihazı bulunamadı"])
            self.drive_var.set("EmuELEC cihazı bulunamadı")
            self._set_status("Hiçbir EmuELEC cihazı bulunamadı.")
            self.toast.warning("SD kart takılı değil veya EmuELEC cihazı bulunamadı.")
            return

        labels = [self._drive_display_name(d) for d in drives]
        self.drive_menu.configure(values=labels)
        self.drive_var.set(labels[0])
        self._on_drive_selected(labels[0])

        label = drives[0].get("label") or "SD Kart"
        count = len(drives[0]["emuelec"]["systems"])
        self.toast.success(f"{label} bağlandı — {count} sistem bulundu")

    def _drive_display_name(self, drive):
        label = drive.get("label") or "SD Kart"
        size = format_size(drive["total"])
        count = len(drive["emuelec"]["systems"])
        return f"{label} — {count} sistem ({size})"

    # ─── EVENT HANDLERS ───────────────────────────────────────────────────────

    def _on_drive_selected(self, display_name):
        try:
            idx = list(self.drive_menu.cget("values")).index(display_name)
        except ValueError:
            return
        if idx >= len(self.emuelec_drives):
            return

        self.current_drive = self.emuelec_drives[idx]
        self.current_system = None
        self.all_roms = []
        self.filtered_roms = []
        self._loading_system = None
        self._selected_roms = []
        self._gamelist_cache = {}

        self._populate_systems(self.current_drive["emuelec"]["systems"])
        self.rom_list.clear()
        self.rom_list.show_message("← Soldan bir sistem seçin")
        self._hide_progress()
        self.rom_count_label.configure(text="")
        self._update_toolbar()
        self._set_status(f"Cihaz: {self.current_drive.get('label', 'SD Kart')} — {self.current_drive['mountpoint']}")

    def _reload_current_system(self):
        """
        İşlem sonrası listeyi yeniler; arama, seçim ve kaydırma konumu korunur.
        """
        if not self.current_system:
            return
        self._on_system_selected(self.current_system, keep_state=True)

    def _on_system_selected(self, system_name, keep_state=False):
        if keep_state and system_name == self.current_system:
            self._pending_view_state = {
                "search": self.search_var.get(),
                **self.rom_list.get_view_state(),
            }
        else:
            self._pending_view_state = None

        for name, btn in self.system_buttons.items():
            btn.configure(fg_color=("gray70", "gray35") if name == system_name else "transparent")

        self.current_system = system_name
        self._loading_system = system_name
        self.all_roms = []
        self.filtered_roms = []
        self._selected_roms = []
        if self._pending_view_state is None:
            self.search_var.set("")

        self.rom_list.clear()
        self.rom_list.show_message(f"{system_label(system_name)} yükleniyor...")
        self._show_progress()
        self.rom_count_label.configure(text="")
        self._update_toolbar()
        self._set_status(f"Yükleniyor: {system_label(system_name)}...")

        games_path = self.current_drive["emuelec"]["games_path"]
        threading.Thread(
            target=self._load_roms_thread,
            args=(system_name, games_path),
            daemon=True
        ).start()

    def _load_roms_thread(self, system_name, games_path):
        roms = get_system_roms(games_path, system_name)
        system_path = os.path.join(games_path, system_name)
        gamelist_error = None
        try:
            gamelist = read_gamelist(system_path)
        except GamelistError as e:
            gamelist = None
            gamelist_error = str(e)
        self.after(0, lambda: self._on_roms_loaded(system_name, roms, gamelist, gamelist_error))

    def _on_roms_loaded(self, system_name, roms, gamelist, gamelist_error=None):
        if self._loading_system != system_name:
            return
        self._hide_progress()
        self.all_roms = roms

        system_path = os.path.join(
            self.current_drive["emuelec"]["games_path"], system_name
        )
        if gamelist is not None:
            self._gamelist_cache[system_path] = gamelist
        else:
            self._gamelist_cache.pop(system_path, None)
        self._apply_filter()

        if self._pending_view_state is not None:
            self.rom_list.restore_view_state(self._pending_view_state)
            self._pending_view_state = None

        label_text = system_label(system_name)
        if gamelist_error:
            self._set_status(f"{label_text} — {len(roms)} ROM  ·  gamelist.xml okunamadı")
            self.toast.error("gamelist.xml bozuk görünüyor. Metadata değişiklikleri bu sistemde yapılmayacak.")
            return
        meta_count = sum(1 for r in roms if gamelist.has(r["path"]))
        self._set_status(f"{label_text} — {len(roms)} ROM  ·  {meta_count} metadata")

    def _on_search_changed(self, *args):
        self._apply_filter()

    def _apply_filter(self):
        term = self.search_var.get().lower().strip()
        self.filtered_roms = [r for r in self.all_roms if term in r["name"].lower()] if term else self.all_roms[:]
        self._populate_rom_list(self.filtered_roms)

    def _on_selection_changed(self, selected_items):
        self._selected_roms = selected_items
        self._update_toolbar()

    def _on_select_all(self):
        if len(self._selected_roms) == len(self.filtered_roms) and self.filtered_roms:
            self.rom_list.deselect_all()
        else:
            self.rom_list.select_all()

    # ─── ROM EKLE ────────────────────────────────────────────────────────────

    def _on_add_roms(self):
        if not self.current_system:
            return

        file_types = build_file_dialog_filter(self.current_system)
        paths = filedialog.askopenfilenames(
            title=f"ROM Ekle — {system_label(self.current_system)}",
            filetypes=file_types,
        )
        if not paths:
            return

        system_name = self.current_system
        dest = os.path.join(
            self.current_drive["emuelec"]["games_path"],
            system_name
        )

        self._set_status(f"{len(paths)} ROM kopyalanıyor...")
        self.add_btn.configure(state="disabled")
        self._show_progress()

        def conflict_callback(filename, remaining):
            result_holder = [None]
            event = threading.Event()
            def show_dialog():
                dlg = OverwriteDialog(self, filename, remaining)
                result_holder[0] = dlg.result
                event.set()
            self.after(0, show_dialog)
            event.wait()
            return result_holder[0]

        threading.Thread(
            target=self._add_roms_thread,
            args=(list(paths), dest, system_name, conflict_callback),
            daemon=True
        ).start()

    def _add_roms_thread(self, paths, dest, system_name, conflict_callback):
        results = add_roms(paths, dest, conflict_callback=conflict_callback)
        for f in results["failed"]:
            log.warning("Kopyalama başarısız: %s — %s", f["file"], f["error"])
        self.after(0, lambda: self._on_add_complete(results, dest, system_name))

    def _on_add_complete(self, results, dest, system_name):
        self._hide_progress()
        self.add_btn.configure(state="normal")

        ok   = len(results["success"])
        skip = len(results["skipped"])
        fail = len(results["failed"])
        cancelled = results.get("cancelled", False)

        parts = []
        if ok:        parts.append(f"{ok} eklendi")
        if skip:      parts.append(f"{skip} atlandı")
        if fail:      parts.append(f"{fail} başarısız")
        if cancelled: parts.append("iptal edildi")
        self._set_status(" · ".join(parts) if parts else "İşlem tamamlandı")

        if cancelled:
            self.toast.info("Kopyalama iptal edildi")
        elif fail == 0 and ok > 0:
            msg = f"{ok} ROM eklendi"
            if skip: msg += f"  ({skip} atlandı)"
            self.toast.success(msg)
        elif ok == 0 and fail == 0:
            self.toast.info(f"{skip} ROM zaten mevcut, atlandı")
        elif fail > 0 and ok == 0:
            self.toast.error(f"{fail} ROM eklenemedi")
        else:
            self.toast.warning(f"{ok} eklendi · {fail} başarısız")

        self._reload_current_system()

        # Otomatik scrape
        if ok > 0 and config.get("auto_scrape", True):
            cfg = config.load()
            if cfg.get("igdb_client_id") and cfg.get("igdb_client_secret"):
                added_files = results["success"]
                roms_to_scrape = [
                    {"name": f, "path": os.path.join(dest, f)}
                    for f in added_files
                ]
                self.after(500, lambda: self._start_scrape(
                    roms_to_scrape, silent=True, system_name=system_name, system_path=dest))
            else:
                self.toast.info("Otomatik scrape için Ayarlar'dan IGDB bilgilerini girin.")

    # ─── ROM SİL ─────────────────────────────────────────────────────────────

    def _on_delete_roms(self):
        if not self._selected_roms:
            return

        count = len(self._selected_roms)
        names = "\n".join(f"  • {os.path.splitext(r['name'])[0]}" for r in self._selected_roms[:8])
        if count > 8:
            names += f"\n  ... ve {count - 8} oyun daha"

        confirm = messagebox.askyesno(
            "Oyun Sil",
            f"{count} oyun kalıcı olarak silinecek:\n\n{names}\n\n"
            f"ROM dosyası, kapak resimleri, videolar ve\n"
            f"gamelist.xml kaydı birlikte silinecek.\n\n"
            f"Devam edilsin mi?",
            icon="warning",
        )
        if not confirm:
            return

        system_path = os.path.join(
            self.current_drive["emuelec"]["games_path"],
            self.current_system
        )

        self._set_status(f"{count} oyun siliniyor...")
        self.delete_btn.configure(state="disabled")
        self._show_progress()

        threading.Thread(
            target=self._delete_roms_thread,
            args=(self._selected_roms, system_path),
            daemon=True
        ).start()

    def _delete_roms_thread(self, roms, system_path):
        results = delete_games(roms, system_path)
        for f in results["failed"]:
            log.warning("Silme sorunu: %s — %s", f["file"], f["error"])
        self.after(0, lambda: self._on_delete_complete(results))

    def _on_delete_complete(self, results):
        self._hide_progress()

        ok   = len(results["success"])
        fail = len(results["failed"])

        parts = []
        if ok:   parts.append(f"{ok} silindi")
        if fail: parts.append(f"{fail} silinemedi")
        self._set_status(" · ".join(parts) if parts else "İşlem tamamlandı")

        if fail == 0:
            self.toast.success(f"{ok} oyun silindi")
        elif ok == 0:
            self.toast.error(f"{fail} oyun silinemedi")
        else:
            self.toast.warning(f"{ok} silindi · {fail} silinemedi")

        self._reload_current_system()

    # ─── SCRAPE ──────────────────────────────────────────────────────────────

    def _on_scrape_selected(self):
        if not self._selected_roms:
            return

        cfg = config.load()
        if not cfg.get("igdb_client_id") or not cfg.get("igdb_client_secret"):
            self.toast.warning("IGDB bilgileri eksik. Ayarlar'dan girin.")
            self._open_settings()
            return

        self._start_scrape(self._selected_roms)

    def _start_scrape(self, roms: list, silent: bool = False,
                      system_name: str = None, system_path: str = None):
        if not roms:
            return

        # Sistem işlem başlarken sabitlenir; kullanıcı başka sisteme geçse bile
        # metadata doğru sistemin gamelist.xml'ine yazılır.
        if system_name is None:
            system_name = self.current_system
        if system_path is None:
            system_path = os.path.join(
                self.current_drive["emuelec"]["games_path"],
                system_name
            )

        cfg = config.load()

        self._set_status(f"{len(roms)} ROM için metadata çekiliyor...")
        self._show_progress()

        threading.Thread(
            target=self._scrape_thread,
            args=(roms, system_path, system_name, cfg, silent),
            daemon=True
        ).start()

    def _scrape_thread(self, roms, system_path, system_name, cfg, silent):
        scraper = IGDBScraper(
            client_id=cfg["igdb_client_id"],
            client_secret=cfg["igdb_client_secret"],
        )

        results = {"success": [], "not_found": [], "failed": []}

        for rom in roms:
            rom_path = rom["path"]
            filename = rom["name"]

            try:
                result = scraper.scrape_rom(rom_path, system_name)
                metadata = result.to_gamelist_dict()

                # Kapak resmini indir
                image_rel_path = None
                cover_id = result.cover_image_id
                if cover_id:
                    stem = os.path.splitext(filename)[0]
                    img_filename = f"{stem}.jpg"
                    img_dest = os.path.join(system_path, "images", img_filename)
                    if scraper.download_image(cover_id, img_dest):
                        image_rel_path = f"./images/{img_filename}"

                write_game_entry(system_path, rom_path, metadata, image_rel_path)
                results["success"].append(filename)

            except GamelistError as e:
                results["failed"].append({"file": filename, "error": str(e)})
            except ScraperError as e:
                err_str = str(e)
                if "bulunamadı" in err_str.lower():
                    results["not_found"].append(filename)
                else:
                    results["failed"].append({"file": filename, "error": err_str})
            except Exception as e:
                log.exception("Scrape sırasında beklenmeyen hata: %s", rom_path)
                results["failed"].append({"file": filename, "error": str(e)})

        for f in results["failed"]:
            log.warning("Scrape başarısız: %s — %s", f["file"], f["error"])
        self.after(0, lambda: self._on_scrape_complete(results, silent))

    def _on_scrape_complete(self, results, silent):
        self._hide_progress()

        ok        = len(results["success"])
        not_found = len(results["not_found"])
        fail      = len(results["failed"])

        parts = []
        if ok:        parts.append(f"{ok} metadata çekildi")
        if not_found: parts.append(f"{not_found} bulunamadı")
        if fail:      parts.append(f"{fail} hata")
        self._set_status(" · ".join(parts) if parts else "Scrape tamamlandı")

        if not silent or fail > 0:
            if ok > 0 and fail == 0:
                self.toast.success(f"{ok} ROM için metadata çekildi")
            elif ok > 0 and fail > 0:
                self.toast.warning(f"{ok} başarılı · {fail} hatalı")
            elif ok == 0 and not_found > 0:
                self.toast.info("Hiçbir ROM veritabanında bulunamadı")
            if fail > 0:
                self.toast.error(f"Hata: {results['failed'][0]['error']}")

        self._reload_current_system()

    # ─── POPULATE ────────────────────────────────────────────────────────────

    def _populate_systems(self, systems):
        for widget in self.systems_scroll.winfo_children():
            widget.destroy()
        self.system_buttons = {}

        for i, system in enumerate(systems):
            label = system_label(system)
            btn = ctk.CTkButton(
                self.systems_scroll, text=label, anchor="w",
                height=36, corner_radius=6, fg_color="transparent",
                hover_color=("gray75", "gray30"), text_color=("gray10", "gray90"),
                font=ctk.CTkFont(size=13),
                command=lambda s=system: self._on_system_selected(s),
            )
            btn.grid(row=i, column=0, padx=8, pady=2, sticky="ew")
            self.system_buttons[system] = btn

    def _populate_rom_list(self, roms):
        self.rom_list.clear()

        if not roms:
            if self.current_system and not self.all_roms:
                msg = "Bu sistemde henüz ROM yok"
            elif self.current_system and self.all_roms:
                msg = f'"{self.search_var.get()}" için sonuç bulunamadı'
            else:
                msg = "← Soldan bir sistem seçin"
            self.rom_list.show_message(msg)
            self.rom_count_label.configure(text="")
            return

        label_text = system_label(self.current_system) if self.current_system else ""
        self.rom_count_label.configure(text=f"{label_text} — {len(roms)} ROM")
        self.rom_list.set_items(roms)

        system_path = os.path.join(
            self.current_drive["emuelec"]["games_path"],
            self.current_system
        ) if self.current_drive and self.current_system else None

        if system_path and system_path in self._gamelist_cache:
            gamelist = self._gamelist_cache[system_path]
            meta_indices = {
                i for i, r in enumerate(roms)
                if gamelist.has(r["path"])
            }
            self.rom_list.set_metadata_indices(meta_indices)

    # ─── TOOLBAR ─────────────────────────────────────────────────────────────

    def _update_toolbar(self):
        has_system    = self.current_system is not None
        has_selection = len(self._selected_roms) > 0

        self.add_btn.configure(state="normal" if has_system else "disabled")
        self.delete_btn.configure(state="normal" if has_selection else "disabled")
        self.scrape_btn.configure(state="normal" if has_selection else "disabled")

        if has_selection:
            self.selection_label.configure(text=f"{len(self._selected_roms)} oyun seçili")
        else:
            self.selection_label.configure(text="")

    # ─── PROGRESS ────────────────────────────────────────────────────────────

    def _show_progress(self):
        self.progress_bar.grid()
        self.progress_bar.start()

    def _hide_progress(self):
        self.progress_bar.stop()
        self.progress_bar.grid_remove()

    def _set_status(self, text):
        self.status_label.configure(text=text)
