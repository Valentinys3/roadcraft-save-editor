"""Raw JSON editor tab for RoadCraft CompleteSave (SSF1) Editor."""

from __future__ import annotations

import json
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from i18n import DEFAULT_LANG, tr
from ui_widgets import PALETTE


class RawJsonTab(ttk.Frame):
    """Dark monospace JSON editor with search, formatting, validation, and tab sync."""

    def __init__(
        self,
        parent: tk.Misc,
        on_apply: Callable[[dict[str, Any]], None],
        on_status: Callable[[str], None],
        lang: str = DEFAULT_LANG,
    ) -> None:
        super().__init__(parent, padding=10)
        self._on_apply = on_apply
        self._on_status = on_status
        self._lang = lang
        self._is_dirty = False
        self._loading = False
        self._search_term = tk.StringVar()
        self._search_pos = 0

        # Toolbar
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 8))

        self._lbl_search = ttk.Label(toolbar, text=tr(self._lang, "raw_search"))
        self._lbl_search.pack(side="left", padx=(0, 6))
        self._search_entry = ttk.Entry(toolbar, textvariable=self._search_term)
        self._search_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._search_entry.bind("<Return>", lambda _e: self.find_next())

        self._btn_find = ttk.Button(toolbar, text=tr(self._lang, "raw_find"), command=self.find_next)
        self._btn_find.pack(side="left", padx=(0, 6))
        self._btn_format = ttk.Button(toolbar, text=tr(self._lang, "raw_format"), command=self.format_json)
        self._btn_format.pack(side="left", padx=(0, 6))
        self._btn_validate = ttk.Button(toolbar, text=tr(self._lang, "raw_validate"), command=self.validate_json)
        self._btn_validate.pack(side="left", padx=(0, 6))
        self._btn_apply = ttk.Button(
            toolbar,
            text=tr(self._lang, "raw_apply"),
            style="Accent.TButton",
            command=self.apply_to_tabs,
        )
        self._btn_apply.pack(side="left")

        # Text widget with vertical + horizontal scrollbars via grid
        text_frame = ttk.Frame(self)
        text_frame.pack(fill="both", expand=True)
        text_frame.rowconfigure(0, weight=1)
        text_frame.columnconfigure(0, weight=1)

        self._text = tk.Text(
            text_frame,
            font=("Consolas", 10),
            wrap="none",
            undo=True,
            bg=PALETTE["surface"],
            fg=PALETTE["fg"],
            insertbackground=PALETTE["fg"],
            insertwidth=2,
            selectbackground=PALETTE["accent"],
            selectforeground="#ffffff",
            relief="flat",
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["accent"],
        )
        v_scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self._text.yview)
        h_scroll = ttk.Scrollbar(text_frame, orient="horizontal", command=self._text.xview)
        self._text.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self._text.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")

        self._text.tag_configure("search_hit", background="#f59e0b", foreground="#111827")
        self._text.bind("<<Modified>>", self._on_modified)

    def set_language(self, lang: str) -> None:
        self._lang = lang
        self._lbl_search.configure(text=tr(lang, "raw_search"))
        self._btn_find.configure(text=tr(lang, "raw_find"))
        self._btn_format.configure(text=tr(lang, "raw_format"))
        self._btn_validate.configure(text=tr(lang, "raw_validate"))
        self._btn_apply.configure(text=tr(lang, "raw_apply"))

    @property
    def is_dirty(self) -> bool:
        return self._is_dirty

    def set_object(self, obj: dict[str, Any]) -> None:
        text = json.dumps(obj, ensure_ascii=False, indent=2)
        self._loading = True
        try:
            self._text.delete("1.0", "end")
            self._text.insert("1.0", text)
            self._text.edit_reset()
            self._text.edit_modified(False)
            self._is_dirty = False
            self._search_pos = 0
        finally:
            self._loading = False

    def get_raw_text(self) -> str:
        return self._text.get("1.0", "end-1c")

    def parse_current_json(self) -> dict[str, Any]:
        text = self.get_raw_text()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(
                tr(self._lang, "raw_err_syntax", line=exc.lineno, col=exc.colno, msg=exc.msg)
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError(tr(self._lang, "raw_err_root"))
        if not isinstance(parsed.get("SslValue"), dict):
            raise ValueError(tr(self._lang, "raw_err_sslvalue"))
        return parsed

    def focus_search(self) -> None:
        self._search_entry.focus_set()
        self._search_entry.selection_range(0, "end")

    def find_next(self) -> None:
        term = self._search_term.get()
        if not term:
            return

        text = self.get_raw_text()
        lower_text = text.lower()
        lower_term = term.lower()

        start_pos = min(self._search_pos, len(lower_text))
        pos = lower_text.find(lower_term, start_pos)
        wrapped = False
        if pos == -1 and start_pos > 0:
            pos = lower_text.find(lower_term, 0)
            wrapped = True

        if pos == -1:
            self._text.tag_remove("search_hit", "1.0", "end")
            self._on_status(tr(self._lang, "raw_search_not_found", term=term))
            return

        self._search_pos = pos + len(term)
        start_idx = f"1.0+{pos}c"
        end_idx = f"1.0+{pos + len(term)}c"
        self._text.tag_remove("search_hit", "1.0", "end")
        self._text.tag_add("search_hit", start_idx, end_idx)
        self._text.mark_set("insert", start_idx)
        self._text.see(start_idx)
        suffix = tr(self._lang, "raw_search_wrapped") if wrapped else ""
        self._on_status(tr(self._lang, "raw_search_found", term=term, suffix=suffix))

    def format_json(self) -> None:
        try:
            parsed = self.parse_current_json()
        except ValueError as exc:
            messagebox.showerror(tr(self._lang, "raw_err_format_title"), str(exc))
            return

        formatted = json.dumps(parsed, ensure_ascii=False, indent=2)
        self._loading = True
        try:
            self._text.delete("1.0", "end")
            self._text.insert("1.0", formatted)
            self._text.edit_modified(False)
            self._is_dirty = True
        finally:
            self._loading = False
        self._on_status(tr(self._lang, "raw_formatted"))

    def validate_json(self) -> None:
        try:
            self.parse_current_json()
        except ValueError as exc:
            messagebox.showerror(tr(self._lang, "raw_err_validate_title"), str(exc))
            return
        messagebox.showinfo(tr(self._lang, "raw_valid_title"), tr(self._lang, "raw_valid_msg"))

    def apply_to_tabs(self) -> None:
        try:
            parsed = self.parse_current_json()
        except ValueError as exc:
            messagebox.showerror(tr(self._lang, "raw_err_apply_title"), str(exc))
            return

        self._is_dirty = False
        self._text.edit_modified(False)
        self._on_apply(parsed)
        self._on_status(tr(self._lang, "raw_applied"))

    def _on_modified(self, _event: tk.Event | None = None) -> None:  # type: ignore[type-arg]
        if self._text.edit_modified():
            if not self._loading:
                self._is_dirty = True
            self._text.edit_modified(False)
