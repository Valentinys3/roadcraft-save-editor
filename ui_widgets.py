"""Dark theme helpers, scrollable container, and backup restore dialog."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable

from i18n import DEFAULT_LANG, tr

PALETTE: dict[str, str] = {
    "bg": "#181825",
    "panel": "#1e1e2e",
    "surface": "#262637",
    "border": "#383850",
    "fg": "#e5e7eb",
    "muted": "#9ca3af",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "success": "#22c55e",
    "warning": "#f59e0b",
    "danger": "#ef4444",
}


def apply_dark_theme(root: tk.Tk) -> ttk.Style:
    """Configure a clean dark minimalist ttk theme based on 'clam'."""
    root.configure(bg=PALETTE["bg"])
    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure(".", font=("Segoe UI", 10), background=PALETTE["bg"], foreground=PALETTE["fg"])
    style.configure("TFrame", background=PALETTE["bg"])
    style.configure("Panel.TFrame", background=PALETTE["panel"])
    style.configure(
        "TLabelframe",
        background=PALETTE["bg"],
        foreground=PALETTE["fg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
    )
    style.configure(
        "TLabelframe.Label",
        background=PALETTE["bg"],
        foreground=PALETTE["muted"],
        font=("Segoe UI", 9, "bold"),
    )

    style.configure("TLabel", background=PALETTE["bg"], foreground=PALETTE["fg"])
    style.configure("Muted.TLabel", background=PALETTE["bg"], foreground=PALETTE["muted"], font=("Segoe UI", 9))
    style.configure("PanelMuted.TLabel", background=PALETTE["panel"], foreground=PALETTE["muted"], font=("Segoe UI", 9))
    style.configure("Title.TLabel", background=PALETTE["bg"], foreground=PALETTE["fg"], font=("Segoe UI", 10, "bold"))

    style.configure(
        "TButton",
        background=PALETTE["surface"],
        foreground=PALETTE["fg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        padding=(10, 5),
        relief="flat",
    )
    style.map(
        "TButton",
        background=[("active", PALETTE["border"]), ("pressed", PALETTE["panel"])],
        foreground=[("disabled", PALETTE["muted"])],
    )

    style.configure(
        "Accent.TButton",
        background=PALETTE["accent"],
        foreground="#ffffff",
        bordercolor=PALETTE["accent"],
        darkcolor=PALETTE["accent"],
        lightcolor=PALETTE["accent"],
        padding=(12, 5),
        font=("Segoe UI", 10, "bold"),
    )
    style.map(
        "Accent.TButton",
        background=[("active", PALETTE["accent_hover"]), ("pressed", PALETTE["accent_hover"])],
    )

    style.configure(
        "Danger.TButton",
        background=PALETTE["danger"],
        foreground="#ffffff",
        bordercolor=PALETTE["danger"],
        padding=(10, 5),
    )
    style.map("Danger.TButton", background=[("active", "#dc2626")])

    style.configure(
        "TEntry",
        fieldbackground=PALETTE["surface"],
        foreground=PALETTE["fg"],
        insertcolor=PALETTE["fg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        padding=(6, 4),
    )
    style.configure(
        "TCombobox",
        fieldbackground=PALETTE["surface"],
        background=PALETTE["surface"],
        foreground=PALETTE["fg"],
        arrowcolor=PALETTE["fg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
        padding=(6, 4),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", PALETTE["surface"])],
        foreground=[("readonly", PALETTE["fg"])],
        selectbackground=[("readonly", PALETTE["surface"])],
        selectforeground=[("readonly", PALETTE["fg"])],
    )

    style.configure("TCheckbutton", background=PALETTE["bg"], foreground=PALETTE["fg"])
    style.map(
        "TCheckbutton",
        background=[("active", PALETTE["bg"])],
        foreground=[("active", PALETTE["fg"])],
    )

    style.configure(
        "TNotebook",
        background=PALETTE["bg"],
        bordercolor=PALETTE["border"],
        darkcolor=PALETTE["border"],
        lightcolor=PALETTE["border"],
    )
    style.configure(
        "TNotebook.Tab",
        background=PALETTE["surface"],
        foreground=PALETTE["muted"],
        bordercolor=PALETTE["border"],
        padding=(12, 6),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PALETTE["panel"]), ("active", PALETTE["border"])],
        foreground=[("selected", PALETTE["fg"]), ("active", PALETTE["fg"])],
    )

    style.configure(
        "TScrollbar",
        background=PALETTE["surface"],
        troughcolor=PALETTE["bg"],
        bordercolor=PALETTE["bg"],
        arrowcolor=PALETTE["muted"],
    )
    style.map("TScrollbar", background=[("active", PALETTE["border"])])

    root.option_add("*TCombobox*Listbox.background", PALETTE["surface"])
    root.option_add("*TCombobox*Listbox.foreground", PALETTE["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", PALETTE["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    return style


class ScrollableFrame(ttk.Frame):
    """Vertically scrollable dark container with safe mouse wheel support."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=PALETTE["bg"], highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.inner.bind("<Configure>", self._on_frame_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

    def _on_canvas_configure(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        self.canvas.itemconfig(self._window_id, width=event.width)

    def _on_frame_configure(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_enter(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _on_leave(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        if not self.canvas.winfo_exists():
            return
        top, bottom = self.canvas.yview()
        if top <= 0.0 and bottom >= 1.0:
            return
        step = int(-1 * (event.delta / 120)) if event.delta else 0
        if step:
            self.canvas.yview_scroll(step, "units")


class BackupsDialog(tk.Toplevel):
    """Modal dark-themed dialog for listing and restoring CompleteSave backups."""

    def __init__(
        self,
        parent: tk.Misc,
        backups: list[Path],
        on_restore: Callable[[Path], None],
        lang: str = DEFAULT_LANG,
    ) -> None:
        super().__init__(parent)
        self.title(tr(lang, "backups_title"))
        self.configure(bg=PALETTE["bg"])
        self.transient(parent)
        self.grab_set()
        self.geometry("560x360")
        self.minsize(460, 280)

        root_frame = ttk.Frame(self, padding=12)
        root_frame.pack(fill="both", expand=True)

        if not backups:
            ttk.Label(
                root_frame,
                text=tr(lang, "backups_empty"),
                style="Muted.TLabel",
                justify="center",
            ).pack(expand=True, pady=24)
            ttk.Button(root_frame, text=tr(lang, "btn_close"), command=self.destroy).pack(pady=(0, 6))
            return

        ttk.Label(
            root_frame,
            text=tr(lang, "backups_prompt"),
            style="Title.TLabel",
        ).pack(anchor="w", pady=(0, 8))

        list_frame = ttk.Frame(root_frame)
        list_frame.pack(fill="both", expand=True, pady=(0, 10))

        listbox = tk.Listbox(
            list_frame,
            bg=PALETTE["surface"],
            fg=PALETTE["fg"],
            selectbackground=PALETTE["accent"],
            selectforeground="#ffffff",
            relief="flat",
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            font=("Consolas", 10),
        )
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=scrollbar.set)

        kb_label = tr(lang, "size_kb")
        for backup in backups:
            stat = backup.stat()
            size_kb = max(1, (stat.st_size + 512) // 1024)
            timestamp = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            listbox.insert(tk.END, f"{backup.name}  |  {timestamp}  |  {size_kb} {kb_label}")
        listbox.selection_set(0)

        listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        button_frame = ttk.Frame(root_frame)
        button_frame.pack(fill="x")

        def restore_selected() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            chosen = backups[selection[0]]
            if not messagebox.askyesno(
                tr(lang, "backups_confirm_title"),
                tr(lang, "backups_confirm_msg", name=chosen.name),
                parent=self,
            ):
                return
            self.destroy()
            on_restore(chosen)

        ttk.Button(
            button_frame,
            text=tr(lang, "backups_btn_restore"),
            style="Accent.TButton",
            command=restore_selected,
        ).pack(side="right")
        ttk.Button(button_frame, text=tr(lang, "btn_close"), command=self.destroy).pack(side="right", padx=(0, 8))
