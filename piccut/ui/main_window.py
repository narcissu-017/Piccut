from __future__ import annotations

from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk
try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

from piccut.core.background import BackgroundMode, DetectionScheme, remove_background
from piccut.core.segment import find_regions
from piccut.i18n.loader import load_messages
from piccut.models import SliceRegion
from piccut.settings import SettingsStore


FORMAT_EXTENSIONS = {"PNG": ".png", "JPG": ".jpg", "BMP": ".bmp", "WEBP": ".webp"}
PIL_SAVE_FORMATS = {"PNG": "PNG", "JPG": "JPEG", "BMP": "BMP", "WEBP": "WEBP"}
BACKGROUND_LABELS: dict[str, BackgroundMode] = {
    "background_none": "none",
    "background_auto": "auto",
    "background_white": "white",
    "background_black": "black",
    "background_corner": "corner",
}
PROCESS_LEVELS = {
    "process_normal": "normal",
    "process_enhanced": "enhanced",
    "process_aggressive": "aggressive",
}
THEMES = {
    "light": {"root": "#eef2f7", "card": "#ffffff", "alt": "#f8fafc", "border": "#d0d5dd", "text": "#1f2937", "muted": "#667085", "accent": "#2563eb", "accent_active": "#1d4ed8"},
    "dark": {"root": "#0f172a", "card": "#111827", "alt": "#0b1220", "border": "#334155", "text": "#e5eefb", "muted": "#94a3b8", "accent": "#38bdf8", "accent_active": "#0ea5e9"},
}
HANDLE_CURSORS = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow", "w": "sb_h_double_arrow", "nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw"}
ZOOM_LEVELS = (0.1, 0.125, 0.16, 0.2, 0.25, 0.33, 0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0)


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.resource_dir = self.resolve_resource_dir()
        self.runtime_dir = self.resolve_runtime_dir()
        self.messages = load_messages("zh_cn")
        self.settings = SettingsStore(self.runtime_dir / "piccut_settings.json")
        self.theme_name = tk.StringVar(value=self.settings.get("theme", "dark"))
        self.palette = THEMES[self.theme_name.get()]
        self.output_dir = tk.StringVar(value=str(self.runtime_dir / "output"))
        self.prefix_var = tk.StringVar(value="ab")
        self.format_var = tk.StringVar(value="PNG")
        self.tolerance_var = tk.IntVar(value=80)
        self.background_var = tk.StringVar(value=self.text("background_auto"))
        self.detection_scheme_var = tk.StringVar(value=self.text("scheme_classic"))
        self.process_level_var = tk.StringVar(value=self.text("process_enhanced"))
        self.status_var = tk.StringVar(value=self.text("status_idle"))
        self.region_var = tk.StringVar(value=self.text("empty_preview"))
        self.theme_label_var = tk.StringVar(value=self.text("theme_dark") if self.theme_name.get() == "dark" else self.text("theme_light"))
        self.original_image: Image.Image | None = None
        self.image_path: Path | None = None
        self.display_image: ImageTk.PhotoImage | None = None
        self.source_checker_ref: ImageTk.PhotoImage | None = None
        self.preview_image_ref: ImageTk.PhotoImage | None = None
        self.magnifier_ref: ImageTk.PhotoImage | None = None
        self.current_preview_region_image: Image.Image | None = None
        self.thumbnail_refs: list[ImageTk.PhotoImage] = []
        self.thumb_widgets: list[tk.Widget] = []
        self.thumb_window_id: int | None = None
        self.thumb_cards: list[tk.Frame] = []
        self.region_image_cache: dict[tuple[tuple[int, int, int, int], str, str, int, str], Image.Image] = {}
        self.scaled_region_boxes: list[tuple[int, int, int, int]] = []
        self.regions: list[SliceRegion] = []
        self.selected_region_index: int | None = None
        self.current_zoom = 1.0
        self.render_size = (1, 1)
        self.drag_mode: str | None = None
        self.last_drag_point: tuple[int, int] | None = None
        self.preview_refresh_job: str | None = None
        self.settings_save_job: str | None = None
        self.magnifier_job: str | None = None
        self.canvas_redraw_job: str | None = None
        self.quality_redraw_job: str | None = None
        self.drop_handler = None
        self.dirty = False
        self.undo_stack: list[list[tuple[int, int, int, int]]] = []
        self.prefix_entry: tk.Entry | None = None
        self.canvas_padding = 96
        self.magnifier_size = 220
        self.source_checker_tile = 18
        self.last_magnifier_point: tuple[int, int] | None = None
        self.last_canvas_size: tuple[int, int] = (0, 0)
        self.pending_zoom_view: tuple[float, float, int, int] | None = None
        self.magnifier_empty_state: str | None = None
        self.magnifier_image_id: int | None = None
        self.magnifier_h_line_id: int | None = None
        self.magnifier_v_line_id: int | None = None
        self.magnifier_text_id: int | None = None
        self.current_canvas_cursor = "arrow"
        self.root.title(self.text("app_title"))
        self.root.configure(bg=self.palette["root"])
        self.set_initial_geometry()
        self.root.minsize(min(self.root.winfo_screenwidth(), 1440), 860)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.ensure_app_icon()
        self.configure_style()
        self.build_layout()
        self.update_scheme_controls()
        self.bind_events()
        self.root.after(50, self.enable_drop_support)

    def text(self, key: str, **kwargs: object) -> str:
        raw = self.messages[key]
        return raw.format(**kwargs) if kwargs else raw

    def resolve_resource_dir(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        return Path(__file__).resolve().parents[2]

    def resolve_runtime_dir(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parents[2]

    def set_initial_geometry(self) -> None:
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        min_width = min(sw, max(1440, int(sw * 0.46)))
        default_width = min(sw, max(1520, int(sw * 0.6316)))
        saved_width = int(self.settings.get("window_width", default_width))
        width = min(int(sw * 0.92), max(min_width, saved_width))
        height = min(int(sh * 0.9), int(self.settings.get("window_height", 1240)))
        self.root.geometry(f"{width}x{height}+{(sw - width) // 2}+{(sh - height) // 2}")

    def ensure_app_icon(self) -> None:
        source = self.resource_dir / "icon.png"
        if not source.exists():
            return
        image = Image.open(source).convert("RGBA")
        if image.size != (512, 512):
            image = ImageOps.contain(image, (512, 512), method=Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
            canvas.paste(image, ((512 - image.size[0]) // 2, (512 - image.size[1]) // 2), image)
            image = canvas
        self.icon_photo = ImageTk.PhotoImage(image)
        self.root.iconphoto(True, self.icon_photo)

    def configure_style(self) -> None:
        self.palette = THEMES[self.theme_name.get()]
        self.root.configure(bg=self.palette["root"])
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10), foreground=self.palette["text"])
        style.configure("TFrame", background=self.palette["root"])
        style.configure("Card.TFrame", background=self.palette["card"])
        style.configure("TLabel", background=self.palette["card"], foreground=self.palette["text"])
        style.configure("Title.TLabel", background=self.palette["card"], foreground=self.palette["text"], font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("Muted.TLabel", background=self.palette["card"], foreground=self.palette["muted"])
        style.configure("TEntry", fieldbackground=self.palette["alt"], bordercolor=self.palette["border"], foreground=self.palette["text"], padding=6, lightcolor=self.palette["border"], darkcolor=self.palette["border"])
        style.configure("TCombobox", fieldbackground=self.palette["alt"], background=self.palette["alt"], foreground=self.palette["text"], arrowcolor=self.palette["text"], padding=6, arrowsize=18, bordercolor=self.palette["border"], lightcolor=self.palette["border"], darkcolor=self.palette["border"])
        style.map("TCombobox", fieldbackground=[("readonly", self.palette["alt"])], foreground=[("readonly", self.palette["text"])])
        style.configure("TButton", padding=(12, 8), borderwidth=1, relief="solid", background=self.palette["alt"], foreground=self.palette["text"], bordercolor=self.palette["border"], lightcolor=self.palette["border"], darkcolor=self.palette["border"])
        style.map("TButton", background=[("active", self.palette["border"])], bordercolor=[("active", self.palette["accent"])])
        style.configure("Accent.TButton", background=self.palette["accent"], foreground="#ffffff", borderwidth=1, relief="solid", padding=(14, 8), bordercolor=self.palette["accent_active"], lightcolor=self.palette["accent_active"], darkcolor=self.palette["accent_active"])
        style.map("Accent.TButton", background=[("active", self.palette["accent_active"]), ("pressed", self.palette["accent_active"])])

    def build_layout(self) -> None:
        root_frame = ttk.Frame(self.root, padding=18)
        root_frame.pack(fill="both", expand=True)
        root_frame.columnconfigure(0, weight=3)
        root_frame.columnconfigure(1, weight=2)
        root_frame.rowconfigure(1, weight=1)
        toolbar = ttk.Frame(root_frame, style="Card.TFrame", padding=14)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 14))
        top = [
            (self.text("load_image"), self.open_image_dialog, "TButton"),
            (self.text("batch_process"), self.batch_process_folder, "TButton"),
            (self.text("auto_split"), self.auto_split, "Accent.TButton"),
            (self.text("add_region"), self.add_region, "TButton"),
            (self.text("delete_region"), self.delete_region, "TButton"),
        ]
        for idx, (label, command, style) in enumerate(top):
            ttk.Button(toolbar, text=label, command=command, style=style).grid(row=0, column=idx, padx=(0, 8))
        ttk.Label(toolbar, text=self.text("file_prefix")).grid(row=0, column=5, padx=(4, 6))
        self.prefix_entry = tk.Entry(
            toolbar,
            textvariable=self.prefix_var,
            width=12,
            bg=self.palette["alt"],
            fg=self.palette["text"],
            insertbackground=self.palette["text"],
            relief="solid",
            bd=1,
            highlightthickness=1,
            highlightbackground=self.palette["border"],
            highlightcolor=self.palette["accent"],
        )
        self.prefix_entry.grid(row=0, column=6, padx=(0, 14), ipady=5)
        ttk.Label(toolbar, text=self.text("save_format")).grid(row=0, column=7, padx=(0, 6))
        ttk.Combobox(toolbar, textvariable=self.format_var, values=list(FORMAT_EXTENSIONS), width=11, state="readonly").grid(row=0, column=8, padx=(0, 14))
        ttk.Label(toolbar, text=self.text("theme_mode")).grid(row=0, column=9, padx=(0, 6))
        ttk.Combobox(toolbar, textvariable=self.theme_label_var, values=[self.text("theme_dark"), self.text("theme_light")], width=11, state="readonly").grid(row=0, column=10)

        options = ttk.Frame(toolbar, style="Card.TFrame")
        options.grid(row=1, column=0, columnspan=11, sticky="ew", pady=(14, 0))
        options.columnconfigure(3, weight=1)
        options.columnconfigure(8, weight=3)
        self.background_label = ttk.Label(options, text=self.text("background_mode"))
        self.background_label.grid(row=0, column=0, sticky="w")
        self.background_combo = ttk.Combobox(options, textvariable=self.background_var, values=[self.text(key) for key in BACKGROUND_LABELS], state="readonly", width=20)
        self.background_combo.grid(row=0, column=1, sticky="w", padx=(8, 18))
        self.tolerance_label = ttk.Label(options, text=self.text("tolerance"))
        self.tolerance_label.grid(row=0, column=2, sticky="w")
        self.tolerance_scale = ttk.Scale(options, variable=self.tolerance_var, from_=0, to=120, orient="horizontal", command=lambda _v: self.schedule_preview_refresh())
        self.tolerance_scale.grid(row=0, column=3, sticky="ew", padx=(8, 8))
        self.tolerance_value_label = ttk.Label(options, textvariable=self.tolerance_var, width=4)
        self.tolerance_value_label.grid(row=0, column=4, sticky="w", padx=(0, 18))
        self.process_label = ttk.Label(options, text=self.text("process_level"))
        self.process_label.grid(row=0, column=5, sticky="w")
        self.process_combo = ttk.Combobox(options, textvariable=self.process_level_var, values=[self.text(key) for key in PROCESS_LEVELS], state="readonly", width=8)
        self.process_combo.grid(row=0, column=6, sticky="w", padx=(8, 18))
        self.output_label = ttk.Label(options, text=self.text("output_dir"))
        self.output_label.grid(row=0, column=7, sticky="w")
        ttk.Entry(options, textvariable=self.output_dir, width=42).grid(row=0, column=8, sticky="ew", padx=(8, 8))
        ttk.Button(options, text=self.text("choose_output"), command=self.choose_output_dir).grid(row=0, column=9, sticky="w", padx=(0, 8))
        ttk.Button(options, text=self.text("export_all"), command=self.export_regions, style="Accent.TButton").grid(row=0, column=10, sticky="e")

        source = ttk.Frame(root_frame, style="Card.TFrame", padding=14)
        source.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        source.columnconfigure(0, weight=1)
        source.rowconfigure(2, weight=1)
        ttk.Label(source, text=self.text("source_title"), style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(source, text=self.text("hint_drag_long"), style="Muted.TLabel", wraplength=880, justify="left").grid(row=1, column=0, sticky="ew", pady=(6, 10))
        canvas_wrap = ttk.Frame(source, style="Card.TFrame")
        canvas_wrap.grid(row=2, column=0, sticky="nsew")
        canvas_wrap.columnconfigure(0, weight=1)
        canvas_wrap.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(canvas_wrap, bg=self.palette["alt"], highlightthickness=1, highlightbackground=self.palette["border"])
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas_h_scroll = ttk.Scrollbar(canvas_wrap, orient="horizontal", command=self.canvas.xview)
        self.canvas_h_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas_v_scroll = ttk.Scrollbar(canvas_wrap, orient="vertical", command=self.canvas.yview)
        self.canvas_v_scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(xscrollcommand=self.canvas_h_scroll.set, yscrollcommand=self.canvas_v_scroll.set)

        preview = ttk.Frame(root_frame, style="Card.TFrame", padding=14)
        preview.grid(row=1, column=1, sticky="nsew")
        preview.columnconfigure(0, weight=1)
        preview.rowconfigure(5, weight=1)
        ttk.Label(preview, text=self.text("preview_title"), style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(preview, textvariable=self.region_var, style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(6, 10))
        self.preview_canvas = tk.Canvas(preview, bg=self.palette["alt"], height=250, highlightthickness=1, highlightbackground=self.palette["border"])
        self.preview_canvas.grid(row=2, column=0, sticky="ew")
        ttk.Label(preview, text=self.text("magnifier_title"), style="Title.TLabel").grid(row=3, column=0, sticky="w", pady=(12, 6))
        magnifier_wrap = ttk.Frame(preview, style="Card.TFrame")
        magnifier_wrap.grid(row=4, column=0, sticky="ew")
        magnifier_wrap.columnconfigure(0, weight=1)
        self.magnifier_canvas = tk.Canvas(
            magnifier_wrap,
            bg=self.palette["alt"],
            width=self.magnifier_size,
            height=self.magnifier_size,
            highlightthickness=1,
            highlightbackground=self.palette["border"],
        )
        self.magnifier_canvas.grid(row=0, column=0)
        thumb_wrap = ttk.Frame(preview, style="Card.TFrame")
        thumb_wrap.grid(row=5, column=0, sticky="nsew", pady=(12, 0))
        thumb_wrap.columnconfigure(0, weight=1)
        thumb_wrap.rowconfigure(0, weight=1)
        self.thumb_canvas = tk.Canvas(thumb_wrap, bg=self.palette["card"], highlightthickness=0)
        self.thumb_canvas.grid(row=0, column=0, sticky="nsew")
        thumb_scroll = ttk.Scrollbar(thumb_wrap, orient="vertical", command=self.thumb_canvas.yview)
        thumb_scroll.grid(row=0, column=1, sticky="ns")
        self.thumb_canvas.configure(yscrollcommand=thumb_scroll.set)
        self.thumb_scroll = thumb_scroll
        self.thumb_inner = ttk.Frame(self.thumb_canvas, style="Card.TFrame")
        self.thumb_window_id = self.thumb_canvas.create_window((0, 0), window=self.thumb_inner, anchor="nw")
        self.thumb_inner.bind("<Configure>", lambda _e: self.thumb_canvas.configure(scrollregion=self.thumb_canvas.bbox("all")))

        status = ttk.Frame(self.root, style="Card.TFrame", padding=(18, 10))
        status.pack(fill="x", side="bottom")
        ttk.Label(status, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")

    def bind_events(self) -> None:
        self.root.bind("<Configure>", self.on_root_resize)
        self.root.bind("<<ComboboxSelected>>", self.on_combobox_changed)
        self.root.bind("<Control-z>", self.on_undo)
        for seq, handler in [("<Button-1>", self.on_canvas_down), ("<B1-Motion>", self.on_canvas_drag), ("<ButtonRelease-1>", self.on_canvas_up), ("<Motion>", self.on_canvas_motion), ("<MouseWheel>", self.on_canvas_wheel), ("<Configure>", self.on_canvas_configure)]:
            self.canvas.bind(seq, handler)
        self.thumb_canvas.bind("<MouseWheel>", self.on_thumb_wheel)
        self.thumb_inner.bind("<MouseWheel>", self.on_thumb_wheel)
        self.thumb_canvas.bind("<Configure>", self.on_thumb_canvas_configure)
        self.preview_canvas.bind("<Motion>", self.on_preview_motion)

    def enable_drop_support(self) -> None:
        try:
            if DND_FILES is None:
                raise RuntimeError("tkinterdnd2 unavailable")
            self.register_drop_targets(self.root)
            self.status_var.set(self.text("status_drop_ready"))
        except Exception:
            self.drop_handler = None
            self.status_var.set(self.text("status_drop_unavailable"))

    def register_drop_targets(self, widget: tk.Misc) -> None:
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_drop_event)
        except Exception:
            pass
        for child in widget.winfo_children():
            self.register_drop_targets(child)

    def on_drop_event(self, event) -> str:
        try:
            raw_items = self.root.tk.splitlist(event.data)
            files = [Path(item) for item in raw_items if item]
            self.defer_dropped_files(files)
        except Exception:
            self.status_var.set(self.text("status_drop_unavailable"))
        return "break"

    def on_root_resize(self, event: tk.Event) -> None:
        if event.widget != self.root:
            return
        if self.settings_save_job:
            self.root.after_cancel(self.settings_save_job)
        self.settings_save_job = self.root.after(300, self.save_window_size)

    def on_canvas_configure(self, event: tk.Event) -> None:
        if event.widget != self.canvas:
            return
        size = (int(event.width), int(event.height))
        if size == self.last_canvas_size:
            return
        self.last_canvas_size = size
        self.schedule_canvas_redraw()

    def schedule_canvas_redraw(
        self,
        reset_view: bool = False,
        pending_zoom_view: tuple[float, float, int, int] | None = None,
    ) -> None:
        if self.canvas_redraw_job:
            self.root.after_cancel(self.canvas_redraw_job)
        if pending_zoom_view is not None:
            self.pending_zoom_view = pending_zoom_view
        self.canvas_redraw_job = self.root.after(24, lambda r=reset_view: self._apply_canvas_redraw(r))

    def _apply_canvas_redraw(self, reset_view: bool) -> None:
        self.canvas_redraw_job = None
        pending_zoom_view = self.pending_zoom_view
        self.pending_zoom_view = None
        self.draw_image(reset_view=reset_view)
        if pending_zoom_view is None:
            return
        rx, ry, event_x, event_y = pending_zoom_view
        self.canvas.xview_moveto(max(0.0, min(1.0, rx - event_x / max(1, self.render_size[0]))))
        self.canvas.yview_moveto(max(0.0, min(1.0, ry - event_y / max(1, self.render_size[1]))))
        self.update_magnifier((event_x, event_y) if self.is_pointer_on_image(event_x, event_y) else None)

    def save_window_size(self) -> None:
        self.settings.set("window_width", self.root.winfo_width())
        self.settings.set("window_height", self.root.winfo_height())
        self.settings.save()

    def on_combobox_changed(self, _event: tk.Event) -> None:
        new_theme = "dark" if self.theme_label_var.get() == self.text("theme_dark") else "light"
        if new_theme != self.theme_name.get():
            self.theme_name.set(new_theme)
            self.settings.set("theme", new_theme)
            self.settings.save()
            self.configure_style()
            self.canvas.configure(bg=self.palette["alt"], highlightbackground=self.palette["border"])
            self.preview_canvas.configure(bg=self.palette["alt"], highlightbackground=self.palette["border"])
            self.magnifier_canvas.configure(bg=self.palette["alt"], highlightbackground=self.palette["border"])
            self.thumb_canvas.configure(bg=self.palette["card"])
            if self.prefix_entry is not None:
                self.prefix_entry.configure(
                    bg=self.palette["alt"],
                    fg=self.palette["text"],
                    insertbackground=self.palette["text"],
                    highlightbackground=self.palette["border"],
                    highlightcolor=self.palette["accent"],
                )
            self.draw_image()
            self.refresh_preview()
        else:
            self.schedule_preview_refresh()
        self.update_scheme_controls()

    def update_scheme_controls(self) -> None:
        widgets = [
            self.tolerance_label,
            self.tolerance_scale,
            self.tolerance_value_label,
            self.process_label,
            self.process_combo,
        ]
        for widget in widgets:
            try:
                widget.grid()
            except Exception:
                continue

    def get_background_mode(self) -> BackgroundMode:
        current = self.background_var.get()
        for key, mode in BACKGROUND_LABELS.items():
            if self.text(key) == current:
                return mode
        return "auto"

    def get_detection_scheme(self) -> DetectionScheme:
        return "classic"

    def get_process_level(self) -> str:
        current = self.process_level_var.get()
        for key, mode in PROCESS_LEVELS.items():
            if self.text(key) == current:
                return mode
        return "enhanced"

    def push_undo_state(self) -> None:
        snapshot = [region.bbox for region in self.regions]
        self.undo_stack.append(snapshot)
        if len(self.undo_stack) > 50:
            self.undo_stack = self.undo_stack[-50:]

    def confirm_discard_if_needed(self) -> bool:
        return True if not self.dirty else messagebox.askyesno(self.text("confirm_title"), self.text("confirm_discard"))

    def open_image_dialog(self) -> None:
        if not self.confirm_discard_if_needed():
            return
        path = filedialog.askopenfilename(filetypes=[(self.text("open_filetypes"), "*.png *.jpg *.jpeg *.bmp *.webp"), ("All Files", "*.*")])
        if path:
            self.load_image(Path(path))

    def load_working_image(self, path: Path) -> Image.Image:
        image = Image.open(str(path))
        if "transparency" in image.info:
            return image.convert("RGBA")
        if "A" in image.getbands():
            alpha = image.getchannel("A")
            alpha_min, alpha_max = alpha.getextrema()
            if alpha_min < 255 or alpha_max < 255:
                return image.convert("RGBA")
        return image.convert("RGB")

    def load_image(self, path: Path) -> None:
        self.original_image = self.load_working_image(path)
        self.image_path = path
        self.output_dir.set(str(self.runtime_dir / "output" / path.stem))
        self.region_image_cache.clear()
        self.regions, self.selected_region_index, self.dirty = [], None, False
        self.undo_stack.clear()
        self.status_var.set(self.text("status_loaded", filename=path.name))
        self.root.update_idletasks()
        self.current_zoom = self.compute_fit_zoom()
        self.draw_image(reset_view=True)
        self.refresh_preview()
        self.update_magnifier(None)

    def compute_fit_zoom(self) -> float:
        if self.original_image is None:
            return 1.0
        canvas_w = max(200, self.canvas.winfo_width() - (self.canvas_padding * 2))
        canvas_h = max(200, self.canvas.winfo_height() - (self.canvas_padding * 2))
        img_w, img_h = self.original_image.size
        return min(canvas_w / max(1, img_w), canvas_h / max(1, img_h), 1.0)

    def choose_output_dir(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.output_dir.get())
        if folder:
            self.output_dir.set(folder)

    def auto_split(self) -> None:
        if self.original_image is None:
            self.status_var.set(self.text("status_need_image"))
            return
        self.push_undo_state()
        self.regions = find_regions(self.original_image, self.get_background_mode(), self.tolerance_var.get(), scheme=self.get_detection_scheme())
        self.selected_region_index = 0 if self.regions else None
        self.reindex_regions()
        self.mark_dirty()
        self.draw_regions()
        self.refresh_preview()
        self.update_thumb_selection()
        self.status_var.set(self.text("status_split", count=len(self.regions)))

    def add_region(self) -> None:
        if self.original_image is None:
            self.status_var.set(self.text("status_need_image"))
            return
        self.push_undo_state()
        w, h = self.original_image.size
        bw, bh = max(64, w // 8), max(64, h // 6)
        x1, y1 = max(0, (w - bw) // 2), max(0, (h - bh) // 2)
        self.regions.append(SliceRegion(len(self.regions) + 1, (x1, y1, x1 + bw, y1 + bh)))
        self.selected_region_index = len(self.regions) - 1
        self.mark_dirty()
        self.draw_regions()
        self.refresh_preview()

    def delete_region(self) -> None:
        if self.selected_region_index is None or not self.regions:
            self.status_var.set(self.text("status_select_region"))
            return
        self.push_undo_state()
        del self.regions[self.selected_region_index]
        self.selected_region_index = min(self.selected_region_index, len(self.regions) - 1) if self.regions else None
        self.reindex_regions()
        self.mark_dirty()
        self.draw_regions()
        self.refresh_preview()

    def export_regions(self) -> None:
        if self.original_image is None:
            self.status_var.set(self.text("status_need_image"))
            return
        if not self.regions:
            messagebox.showinfo(self.text("message_error"), self.text("message_no_regions"))
            return
        default_output = self.runtime_dir / "output" / (self.image_path.stem if self.image_path is not None else "")
        output_path = Path(self.output_dir.get().strip() or str(default_output))
        output_path.mkdir(parents=True, exist_ok=True)
        self.export_region_list(self.regions, output_path)
        self.dirty = False
        self.status_var.set(self.text("status_exported", count=len(self.regions), folder=str(output_path)))
        messagebox.showinfo(self.text("message_export_done"), self.text("status_exported", count=len(self.regions), folder=str(output_path)))

    def export_region_list(self, regions: list[SliceRegion], output_path: Path) -> None:
        prefix = self.prefix_var.get().strip() or "slice"
        fmt, ext, save_fmt = self.format_var.get().upper(), FORMAT_EXTENSIONS.get(self.format_var.get().upper(), ".png"), PIL_SAVE_FORMATS.get(self.format_var.get().upper(), "PNG")
        for index, region in enumerate(regions, start=1):
            crop = self.build_region_image(region)
            target = output_path / f"{prefix}{index}{ext}"
            image_to_save: Image.Image = crop
            if fmt == "JPG":
                bg = Image.new("RGB", crop.size, (255, 255, 255))
                bg.paste(crop, mask=crop.getchannel("A"))
                image_to_save = bg
            elif fmt == "BMP":
                image_to_save = crop.convert("RGB")
            image_to_save.save(target, format=save_fmt)

    def build_region_image(self, region: SliceRegion) -> Image.Image:
        assert self.original_image is not None
        cache_key = (
            region.bbox,
            self.get_background_mode(),
            self.get_detection_scheme(),
            self.tolerance_var.get(),
            self.get_process_level(),
        )
        cached = self.region_image_cache.get(cache_key)
        if cached is not None:
            return cached

        result = remove_background(
            self.original_image.crop(region.bbox),
            cache_key[1],
            cache_key[3],
            cache_key[4],
            cache_key[2],
        )
        self.region_image_cache[cache_key] = result
        return result

    def render_checker_image(self, image: Image.Image, size: tuple[int, int], tile: int = 10) -> Image.Image:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", size, (0, 0, 0, 0))
        checker = Image.new("RGBA", size, (0, 0, 0, 0))
        light = (199, 210, 224, 255) if self.theme_name.get() == "light" else (58, 69, 87, 255)
        dark = (145, 158, 179, 255) if self.theme_name.get() == "light" else (30, 41, 59, 255)
        draw = Image.new("RGBA", (tile * 2, tile * 2), light)
        for y in range(2):
            for x in range(2):
                color = light if (x + y) % 2 == 0 else dark
                block = Image.new("RGBA", (tile, tile), color)
                draw.paste(block, (x * tile, y * tile))
        for y in range(0, size[1], tile * 2):
            for x in range(0, size[0], tile * 2):
                checker.paste(draw, (x, y))
        contained = ImageOps.contain(rgba, size, method=Image.Resampling.LANCZOS)
        background.alpha_composite(checker)
        pos = ((size[0] - contained.size[0]) // 2, (size[1] - contained.size[1]) // 2)
        background.alpha_composite(contained, dest=pos)
        return background.convert("RGBA")

    def update_magnifier_from_image(self, image: Image.Image | None, image_x: int | None, image_y: int | None, empty_text: str | None = None) -> None:
        center = self.magnifier_size // 2
        if self.magnifier_image_id is None:
            self.magnifier_image_id = self.magnifier_canvas.create_image(center, center, state="hidden")
            self.magnifier_v_line_id = self.magnifier_canvas.create_line(center, 0, center, self.magnifier_size, fill=self.palette["accent"], state="hidden")
            self.magnifier_h_line_id = self.magnifier_canvas.create_line(0, center, self.magnifier_size, center, fill=self.palette["accent"], state="hidden")
            self.magnifier_text_id = self.magnifier_canvas.create_text(
                center,
                center,
                fill=self.palette["muted"],
                width=self.magnifier_size - 24,
                justify="center",
            )
        if image is None or image_x is None or image_y is None:
            empty_label = empty_text or self.text("magnifier_empty")
            if self.magnifier_empty_state == empty_label:
                return
            self.magnifier_empty_state = empty_label
            self.magnifier_canvas.itemconfigure(self.magnifier_image_id, state="hidden")
            self.magnifier_canvas.itemconfigure(self.magnifier_v_line_id, state="hidden")
            self.magnifier_canvas.itemconfigure(self.magnifier_h_line_id, state="hidden")
            self.magnifier_canvas.itemconfigure(self.magnifier_text_id, text=empty_label, fill=self.palette["muted"], state="normal")
            return

        left = max(0, image_x - 18)
        top = max(0, image_y - 18)
        right = min(image.size[0], image_x + 18)
        bottom = min(image.size[1], image_y + 18)
        if right <= left or bottom <= top:
            self.update_magnifier_from_image(None, None, None, empty_text)
            return

        self.magnifier_empty_state = None
        crop = image.crop((left, top, right, bottom))
        self.magnifier_ref = ImageTk.PhotoImage(crop.resize((self.magnifier_size, self.magnifier_size), Image.Resampling.NEAREST))
        self.magnifier_canvas.itemconfigure(self.magnifier_text_id, state="hidden")
        self.magnifier_canvas.itemconfigure(self.magnifier_image_id, image=self.magnifier_ref, state="normal")
        self.magnifier_canvas.itemconfigure(self.magnifier_v_line_id, fill=self.palette["accent"], state="normal")
        self.magnifier_canvas.itemconfigure(self.magnifier_h_line_id, fill=self.palette["accent"], state="normal")

    def batch_process_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=str(self.runtime_dir))
        if not folder:
            return
        source_dir = Path(folder)
        files = sorted([path for path in source_dir.iterdir() if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}])
        if not files:
            messagebox.showinfo(self.text("message_error"), self.text("batch_no_images"))
            return
        output_root = Path(self.output_dir.get().strip() or str(self.runtime_dir / "output"))
        output_root.mkdir(parents=True, exist_ok=True)
        processed = 0
        for file_path in files:
            image = self.load_working_image(file_path)
            regions = find_regions(image, self.get_background_mode(), self.tolerance_var.get(), scheme=self.get_detection_scheme())
            if not regions:
                continue
            previous_image = self.original_image
            self.original_image = image
            target_dir = output_root / file_path.stem
            target_dir.mkdir(parents=True, exist_ok=True)
            self.export_region_list(regions, target_dir)
            self.original_image = previous_image
            processed += 1
        self.status_var.set(self.text("batch_done", count=processed, folder=str(output_root)))
        messagebox.showinfo(self.text("message_export_done"), self.text("batch_done", count=processed, folder=str(output_root)))

    def draw_image(self, reset_view: bool = False) -> None:
        self.canvas.delete("all")
        self.scaled_region_boxes = []
        self.last_magnifier_point = None
        if self.original_image is None:
            return
        w = max(1, int(self.original_image.size[0] * self.current_zoom))
        h = max(1, int(self.original_image.size[1] * self.current_zoom))
        pad = self.canvas_padding
        has_transparency = "A" in self.original_image.getbands() and self.original_image.getchannel("A").getextrema()[0] < 255
        rendered = self.render_source_display_image((w, h), has_transparency)
        self.display_image = ImageTk.PhotoImage(rendered)
        self.render_size = (w, h)
        self.draw_source_frame(pad, w, h, has_transparency)
        self.canvas.create_image(pad, pad, image=self.display_image, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, w + pad * 2, h + pad * 2))
        self.draw_regions()
        if reset_view:
            total_w = max(1, w + pad * 2)
            total_h = max(1, h + pad * 2)
            left = pad / total_w
            top = pad / total_h
            self.canvas.xview_moveto(max(0.0, left))
            self.canvas.yview_moveto(max(0.0, top))

    def render_source_display_image(self, size: tuple[int, int], has_transparency: bool) -> Image.Image:
        if self.current_zoom >= 1.0:
            resample = Image.Resampling.NEAREST
        else:
            resample = Image.Resampling.BILINEAR
        rendered = self.original_image.resize(size, resample)
        if not has_transparency:
            return rendered.convert("RGB")
        checker = self.build_rgb_checkerboard(size)
        background = Image.new("RGBA", size, (0, 0, 0, 0))
        background.paste(checker.convert("RGBA"), (0, 0))
        background.alpha_composite(rendered.convert("RGBA"))
        return background.convert("RGB")

    def build_rgb_checkerboard(self, size: tuple[int, int]) -> Image.Image:
        width, height = size
        light = (213, 221, 232) if self.theme_name.get() == "light" else (55, 65, 81)
        dark = (184, 196, 215) if self.theme_name.get() == "light" else (31, 41, 55)
        tile = self.source_checker_tile
        pattern = Image.new("RGB", (tile * 2, tile * 2), light)
        block = Image.new("RGB", (tile, tile), dark)
        pattern.paste(block, (tile, 0))
        pattern.paste(block, (0, tile))
        checker = Image.new("RGB", (width, height), light)
        for y in range(0, height, tile * 2):
            for x in range(0, width, tile * 2):
                checker.paste(pattern, (x, y))
        return checker

    def draw_source_frame(self, pad: int, width: int, height: int, has_transparency: bool) -> None:
        shadow = "#cbd5e1" if self.theme_name.get() == "light" else "#020617"
        border = "#94a3b8" if self.theme_name.get() == "light" else "#334155"
        matte = "#eef2f7" if self.theme_name.get() == "light" else "#1e293b"
        if not has_transparency:
            self.canvas.create_rectangle(pad - 8, pad - 8, pad + width + 8, pad + height + 8, fill=matte, outline="", tags="source_frame")
        self.canvas.create_rectangle(pad - 3, pad - 3, pad + width + 3, pad + height + 3, outline=shadow, width=1, tags="source_frame")
        self.canvas.create_rectangle(pad - 1, pad - 1, pad + width + 1, pad + height + 1, outline=border, width=1, tags="source_frame")

    def draw_regions(self) -> None:
        self.canvas.delete("region")
        self.scaled_region_boxes = []
        for index, region in enumerate(self.regions):
            x1, y1, x2, y2 = self.scale_bbox_to_canvas(region.bbox)
            self.scaled_region_boxes.append((x1, y1, x2, y2))
            selected = index == self.selected_region_index
            color = self.palette["accent"] if selected else self.palette["muted"]
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=3 if selected else 2, tags="region")
            self.canvas.create_rectangle(x1 + 2, y1 + 2, x1 + 28, y1 + 22, fill=color, outline=color, tags="region")
            self.canvas.create_text(x1 + 15, y1 + 12, text=str(region.region_id), fill="#ffffff", font=("Microsoft YaHei UI", 9, "bold"), tags="region")
            if selected:
                for hx, hy, _handle in self.iter_handle_points((x1, y1, x2, y2)):
                    self.canvas.create_rectangle(hx - 5, hy - 5, hx + 5, hy + 5, fill=self.palette["card"], outline=self.palette["accent"], tags="region")

    def scale_bbox_to_canvas(self, bbox: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x1, y1, x2, y2 = bbox
        pad = self.canvas_padding
        return (
            int(x1 * self.current_zoom) + pad,
            int(y1 * self.current_zoom) + pad,
            int(x2 * self.current_zoom) + pad,
            int(y2 * self.current_zoom) + pad,
        )

    def canvas_to_image(self, x: int, y: int) -> tuple[int, int]:
        pad = self.canvas_padding
        return (
            max(0, int(round((self.canvas.canvasx(x) - pad) / self.current_zoom))),
            max(0, int(round((self.canvas.canvasy(y) - pad) / self.current_zoom))),
        )

    def canvas_to_image_delta(self, dx: int, dy: int) -> tuple[int, int]:
        return (int(round(dx / self.current_zoom)), int(round(dy / self.current_zoom)))

    def is_pointer_on_image(self, x: int, y: int) -> bool:
        if self.original_image is None:
            return False
        cx = self.canvas.canvasx(x)
        cy = self.canvas.canvasy(y)
        pad = self.canvas_padding
        return pad <= cx < (self.render_size[0] + pad) and pad <= cy < (self.render_size[1] + pad)

    def iter_handle_points(self, bbox: tuple[int, int, int, int]) -> list[tuple[int, int, str]]:
        x1, y1, x2, y2 = bbox
        mx, my = (x1 + x2) // 2, (y1 + y2) // 2
        return [(x1, y1, "nw"), (mx, y1, "n"), (x2, y1, "ne"), (x2, my, "e"), (x2, y2, "se"), (mx, y2, "s"), (x1, y2, "sw"), (x1, my, "w")]

    def find_clicked_region(self, x: int, y: int) -> int | None:
        cx, cy = self.canvas.canvasx(x), self.canvas.canvasy(y)
        for index in range(len(self.scaled_region_boxes) - 1, -1, -1):
            x1, y1, x2, y2 = self.scaled_region_boxes[index]
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                return index
        return None

    def find_clicked_handle(self, x: int, y: int) -> str | None:
        if self.selected_region_index is None:
            return None
        cx, cy = int(self.canvas.canvasx(x)), int(self.canvas.canvasy(y))
        bbox = self.scaled_region_boxes[self.selected_region_index] if self.selected_region_index < len(self.scaled_region_boxes) else self.scale_bbox_to_canvas(self.regions[self.selected_region_index].bbox)
        for hx, hy, handle in self.iter_handle_points(bbox):
            if abs(cx - hx) <= 8 and abs(cy - hy) <= 8:
                return handle
        return None

    def on_canvas_down(self, event: tk.Event) -> None:
        if self.original_image is None:
            return
        handle = self.find_clicked_handle(event.x, event.y)
        if handle and self.selected_region_index is not None:
            self.push_undo_state()
            self.drag_mode, self.last_drag_point = handle, (event.x, event.y)
            return
        index = self.find_clicked_region(event.x, event.y)
        if index is not None:
            if self.selected_region_index != index:
                self.selected_region_index = index
                self.draw_regions()
                self.update_thumb_selection()
                self.refresh_preview(selected_only=True)
            self.push_undo_state()
            self.selected_region_index, self.drag_mode, self.last_drag_point = index, "move", (event.x, event.y)
            return
        self.drag_mode = "pan"
        self.canvas.scan_mark(event.x, event.y)

    def on_canvas_drag(self, event: tk.Event) -> None:
        if self.original_image is None:
            return
        if self.drag_mode == "pan":
            self.canvas.scan_dragto(event.x, event.y, gain=1)
            return
        if self.selected_region_index is None or self.drag_mode is None or self.last_drag_point is None:
            return
        dx, dy = event.x - self.last_drag_point[0], event.y - self.last_drag_point[1]
        img_dx, img_dy = self.canvas_to_image_delta(dx, dy)
        region = self.regions[self.selected_region_index]
        region.move(img_dx, img_dy, self.original_image.size) if self.drag_mode == "move" else region.resize(self.drag_mode, img_dx, img_dy, self.original_image.size)
        self.last_drag_point = (event.x, event.y)
        self.mark_dirty()
        self.draw_regions()
        self.schedule_magnifier_update(event if self.is_pointer_on_image(event.x, event.y) else None)
        if self.selected_region_index is not None:
            region = self.regions[self.selected_region_index]
            self.region_var.set(self.text("region_info", index=region.region_id, width=region.width, height=region.height))

    def on_canvas_up(self, event: tk.Event) -> None:
        if self.drag_mode and self.drag_mode != "pan":
            self.refresh_preview()
        self.drag_mode, self.last_drag_point = None, None
        self.on_canvas_motion(event)

    def on_canvas_motion(self, event: tk.Event) -> None:
        if self.original_image is None:
            self.set_canvas_cursor("arrow")
            return
        on_image = self.is_pointer_on_image(event.x, event.y)
        self.update_magnifier((int(event.x), int(event.y)) if on_image else None)
        if not on_image:
            self.set_canvas_cursor("arrow")
            return
        handle = self.find_clicked_handle(event.x, event.y)
        if handle:
            self.set_canvas_cursor(HANDLE_CURSORS[handle])
            return
        self.set_canvas_cursor("fleur" if self.find_clicked_region(event.x, event.y) is not None else "hand2")

    def on_canvas_wheel(self, event: tk.Event) -> None:
        if self.original_image is None:
            return
        raw_steps = int(event.delta / 120) if event.delta else 0
        steps = raw_steps if raw_steps != 0 else (1 if event.delta > 0 else -1)
        event_x, event_y = int(event.x), int(event.y)
        old_zoom = self.current_zoom
        self.current_zoom = self.get_next_zoom_level(self.current_zoom, steps)
        if abs(self.current_zoom - old_zoom) < 1e-6:
            return
        px, py = self.canvas.canvasx(event_x), self.canvas.canvasy(event_y)
        rx, ry = px / max(1, self.render_size[0]), py / max(1, self.render_size[1])
        self.draw_image()
        self.canvas.xview_moveto(max(0.0, min(1.0, rx - event_x / max(1, self.render_size[0]))))
        self.canvas.yview_moveto(max(0.0, min(1.0, ry - event_y / max(1, self.render_size[1]))))
        self.status_var.set(self.text("status_zoom", zoom=f"{self.current_zoom:.2f}x"))

    def get_next_zoom_level(self, current_zoom: float, steps: int) -> float:
        current_index = min(range(len(ZOOM_LEVELS)), key=lambda idx: abs(ZOOM_LEVELS[idx] - current_zoom))
        target_index = max(0, min(len(ZOOM_LEVELS) - 1, current_index + steps))
        return ZOOM_LEVELS[target_index]

    def schedule_magnifier_update(self, event: tk.Event | tuple[int, int] | None) -> None:
        if self.magnifier_job:
            self.root.after_cancel(self.magnifier_job)
        if event is None:
            payload = None
        elif isinstance(event, tuple):
            payload = event
        else:
            payload = (int(event.x), int(event.y))
        self.magnifier_job = self.root.after(33, lambda p=payload: self._apply_magnifier_update(p))

    def _apply_magnifier_update(self, payload: tuple[int, int] | None) -> None:
        self.magnifier_job = None
        self.update_magnifier(payload)

    def set_canvas_cursor(self, cursor: str) -> None:
        if cursor == self.current_canvas_cursor:
            return
        self.current_canvas_cursor = cursor
        self.canvas.configure(cursor=cursor)

    def schedule_preview_refresh(self, selected_only: bool = False) -> None:
        if self.preview_refresh_job:
            self.root.after_cancel(self.preview_refresh_job)
        self.preview_refresh_job = self.root.after(90, lambda: self.refresh_preview(selected_only=selected_only))

    def on_thumb_wheel(self, event: tk.Event) -> None:
        delta = -1 if event.delta > 0 else 1
        self.thumb_canvas.yview_scroll(delta, "units")

    def on_thumb_canvas_configure(self, event: tk.Event) -> None:
        if self.thumb_window_id is not None:
            self.thumb_canvas.itemconfigure(self.thumb_window_id, width=max(100, event.width - 4))
            if self.regions:
                self.schedule_preview_refresh()

    def on_preview_motion(self, event: tk.Event) -> None:
        if self.current_preview_region_image is None:
            self.update_magnifier_from_image(None, None, None, self.text("magnifier_empty"))
            return

        canvas_w = max(1, self.preview_canvas.winfo_width())
        canvas_h = max(1, self.preview_canvas.winfo_height())
        max_w = max(1, canvas_w - 20)
        max_h = max(1, canvas_h - 20)
        shown = ImageOps.contain(self.current_preview_region_image, (max_w, max_h), method=Image.Resampling.LANCZOS)
        offset_x = (canvas_w - shown.size[0]) // 2
        offset_y = (canvas_h - shown.size[1]) // 2
        if not (offset_x <= event.x < offset_x + shown.size[0] and offset_y <= event.y < offset_y + shown.size[1]):
            self.update_magnifier_from_image(None, None, None, self.text("magnifier_preview_empty"))
            return

        rel_x = (event.x - offset_x) / max(1, shown.size[0])
        rel_y = (event.y - offset_y) / max(1, shown.size[1])
        image_x = min(self.current_preview_region_image.size[0] - 1, max(0, int(rel_x * self.current_preview_region_image.size[0])))
        image_y = min(self.current_preview_region_image.size[1] - 1, max(0, int(rel_y * self.current_preview_region_image.size[1])))
        self.update_magnifier_from_image(self.current_preview_region_image, image_x, image_y, self.text("magnifier_preview_empty"))

    def on_undo(self, _event: tk.Event | None = None) -> None:
        if not self.undo_stack:
            self.status_var.set(self.text("status_undo_empty"))
            return
        snapshot = self.undo_stack.pop()
        self.region_image_cache.clear()
        self.regions = [SliceRegion(index + 1, bbox) for index, bbox in enumerate(snapshot)]
        self.selected_region_index = min(self.selected_region_index or 0, len(self.regions) - 1) if self.regions else None
        self.draw_regions()
        self.refresh_preview()
        self.status_var.set(self.text("status_undo"))

    def update_thumb_selection(self) -> None:
        for idx, card in enumerate(self.thumb_cards):
            selected = idx == self.selected_region_index
            border_color = self.palette["accent"] if selected else self.palette["border"]
            bg_color = self.palette["alt"] if selected else self.palette["card"]
            try:
                card.configure(bg=border_color)
                for child in card.winfo_children():
                    child.configure(bg=bg_color)
                    for inner in child.winfo_children():
                        if isinstance(inner, tk.Label):
                            inner.configure(bg=bg_color)
            except Exception:
                continue

    def refresh_preview(self, selected_only: bool = False) -> None:
        self.preview_refresh_job = None
        self.preview_canvas.delete("all")
        if not selected_only:
            for widget in self.thumb_widgets:
                widget.destroy()
            self.thumb_widgets.clear()
            self.thumb_cards.clear()
            self.thumbnail_refs.clear()
        if self.original_image is None:
            self.region_var.set(self.text("empty_preview"))
            self.update_magnifier(None)
            return
        if not self.regions:
            self.region_var.set(self.text("status_no_regions"))
            return
        if self.selected_region_index is None:
            self.selected_region_index = 0
        current = self.regions[self.selected_region_index]
        preview = self.build_region_image(current)
        self.current_preview_region_image = preview
        preview_size = (max(240, self.preview_canvas.winfo_width()) - 20, max(180, self.preview_canvas.winfo_height()) - 20)
        view = self.render_checker_image(preview, preview_size, tile=12)
        self.preview_image_ref = ImageTk.PhotoImage(view)
        self.preview_canvas.create_image(max(120, self.preview_canvas.winfo_width() // 2), max(90, self.preview_canvas.winfo_height() // 2), image=self.preview_image_ref)
        self.region_var.set(self.text("region_info", index=current.region_id, width=current.width, height=current.height))
        if selected_only:
            return
        columns = max(2, self.thumb_canvas.winfo_width() // 132)
        for idx, region in enumerate(self.regions):
            thumb_image = self.render_checker_image(self.build_region_image(region), (88, 88), tile=8)
            thumb_ref = ImageTk.PhotoImage(thumb_image)
            self.thumbnail_refs.append(thumb_ref)
            selected = idx == self.selected_region_index
            border_color = self.palette["accent"] if selected else self.palette["border"]
            bg_color = self.palette["alt"] if selected else self.palette["card"]
            card = tk.Frame(self.thumb_inner, bg=border_color, bd=0, highlightthickness=0)
            row = idx // columns
            col = idx % columns
            card.grid(row=row, column=col, sticky="nw", padx=(0, 8), pady=(0, 8))
            inner = tk.Frame(card, bg=bg_color, padx=6, pady=6)
            inner.pack(fill="both", expand=True, padx=1, pady=1)
            image_label = tk.Label(inner, image=thumb_ref, bg=bg_color, width=88, height=88, bd=0)
            image_label.grid(row=0, column=0, sticky="n")
            title = tk.Label(inner, text=f"{region.region_id}", bg=bg_color, fg=self.palette["text"], font=("Microsoft YaHei UI", 9, "bold"), anchor="w")
            desc = tk.Label(inner, text=f"{region.width} x {region.height}", bg=bg_color, fg=self.palette["muted"], font=("Microsoft YaHei UI", 8), anchor="w")
            title.grid(row=1, column=0, sticky="w", pady=(4, 0))
            desc.grid(row=2, column=0, sticky="w")
            for widget in (card, inner, image_label, title, desc):
                widget.bind("<Button-1>", lambda _e, index=idx: self.select_region(index))
            self.thumb_widgets.append(card)
            self.thumb_cards.append(card)
        self.thumb_canvas.update_idletasks()
        self.thumb_canvas.configure(scrollregion=self.thumb_canvas.bbox("all"))

    def update_magnifier(self, event: tk.Event | tuple[int, int] | None) -> None:
        if self.original_image is None or event is None:
            self.last_magnifier_point = None
            self.update_magnifier_from_image(None, None, None, self.text("magnifier_empty"))
            return
        if isinstance(event, tuple):
            x, y = event
        else:
            x, y = int(event.x), int(event.y)
        img_x, img_y = self.canvas_to_image(x, y)
        current_point = (img_x, img_y)
        if current_point == self.last_magnifier_point:
            return
        self.last_magnifier_point = current_point
        self.update_magnifier_from_image(self.original_image, img_x, img_y, self.text("magnifier_empty"))

    def select_region(self, index: int) -> None:
        self.selected_region_index = index
        self.draw_regions()
        self.update_thumb_selection()
        self.refresh_preview(selected_only=True)

    def mark_dirty(self) -> None:
        self.dirty = True
        self.region_image_cache.clear()

    def reindex_regions(self) -> None:
        for index, region in enumerate(self.regions, start=1):
            region.region_id = index

    def handle_dropped_files(self, files: list[Path]) -> None:
        candidates = [path for path in files if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}]
        if not candidates:
            return
        if not self.confirm_discard_if_needed():
            return
        self.load_image(candidates[0])
        if len(candidates) > 1:
            self.status_var.set(self.text("status_drop_first_only", filename=candidates[0].name, count=len(candidates)))

    def defer_dropped_files(self, files: list[Path]) -> None:
        self.root.after(0, lambda: self.handle_dropped_files(files))

    def on_close(self) -> None:
        if not self.confirm_discard_if_needed():
            return
        self.save_window_size()
        self.root.destroy()
