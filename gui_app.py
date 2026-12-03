"""Main Tkinter window for RoadCraft CompleteSave (SSF1) Editor."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from i18n import DEFAULT_LANG, tr
from ssf1 import (
    DEFAULT_EXE_NAME,
    SSF1Error,
    SSF1Meta,
    SaveSlotInfo,
    create_backup,
    find_steam_save_slots,
    format_map_label,
    format_resource_label,
    get_all_known_map_ids,
    is_game_running,
    list_backups,
    load_labels,
    load_save_file,
    pack_ssf1,
    pack_ssf1_raw,
    restore_backup,
    unpack_ssf1,
    write_atomic,
)
from ui_raw_tab import RawJsonTab
from ui_widgets import BackupsDialog, PALETTE, ScrollableFrame, apply_dark_theme


class RoadCraftSaveEditorApp(tk.Tk):
    """Desktop GUI editor for RoadCraft CompleteSave (SSF1) files."""

    def __init__(
        self,
        app_dir: Path,
        steam_root: Path | None = None,
        labels_fallback_path: Path | None = None,
        lang: str = DEFAULT_LANG,
    ) -> None:
        super().__init__()
        self.app_dir = app_dir
        self.steam_root = steam_root
        self.labels_path = app_dir / "labels.json"
        self.labels_fallback_path = labels_fallback_path
        self.backup_root = app_dir / "backups"
        self.lang = lang if lang in ("en", "ru") else DEFAULT_LANG
        self.labels = self._load_active_labels()

        self.slots: list[SaveSlotInfo] = []
        self.current_path: Path | None = None
        self.save_obj: dict[str, Any] | None = None
        self.meta: SSF1Meta = SSF1Meta()

        self.company_var = tk.StringVar()
        self.money_var = tk.StringVar()
        self.xp_var = tk.StringVar()
        self.bulk_coins_var = tk.StringVar(value="150")
        self.coin_vars: dict[str, tk.StringVar] = {}

        self.res_map_var = tk.StringVar()
        self.res_map_ids: list[str] = []
        self.current_res_map: str | None = None
        self.show_all_res_var = tk.BooleanVar(value=False)
        self.bulk_res_var = tk.StringVar(value="99")
        self.res_vars: dict[int, tk.StringVar] = {}

        self.slot_var = tk.StringVar()
        self.status_var = tk.StringVar(value=self._t("status_initial"))
        self.game_status_var = tk.StringVar(value=self._t("game_checking"))
        self._poll_job: str | None = None
        self._suppress_slot_event = False
        self._last_game_running: bool | None = None

        self.title(self._t("window_title"))
        self.geometry("1100x760")
        self.minsize(880, 600)
        apply_dark_theme(self)

        self._build_ui()
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.refresh_slots(auto_load=True)
        self._poll_game_process()

    def _t(self, key: str, **kwargs: object) -> str:
        return tr(self.lang, key, **kwargs)

    def _load_active_labels(self) -> dict[str, Any]:
        if self.labels_path.is_file():
            return load_labels(self.labels_path)
        if self.labels_fallback_path is not None and self.labels_fallback_path.is_file():
            return load_labels(self.labels_fallback_path)
        return load_labels(self.labels_path)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        # Top toolbar
        top_bar = ttk.Frame(outer)
        top_bar.pack(fill=tk.X, pady=(0, 8))

        self.lbl_slot = ttk.Label(top_bar, text=self._t("slot_label"), style="Title.TLabel")
        self.lbl_slot.pack(side=tk.LEFT, padx=(0, 8))

        self.slot_combo = ttk.Combobox(
            top_bar,
            textvariable=self.slot_var,
            state="readonly",
            width=50,
        )
        self.slot_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.slot_combo.bind("<<ComboboxSelected>>", self._on_slot_selected)

        self.btn_refresh = ttk.Button(
            top_bar, text=self._t("btn_refresh"), command=lambda: self.refresh_slots(auto_load=False)
        )
        self.btn_refresh.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_open = ttk.Button(top_bar, text=self._t("btn_open_file"), command=self.open_manual_file)
        self.btn_open.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_backups = ttk.Button(top_bar, text=self._t("btn_backups"), command=self.open_backups_dialog)
        self.btn_backups.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_lang = ttk.Button(
            top_bar,
            text="RU" if self.lang == "en" else "EN",
            width=4,
            command=self.toggle_language,
        )
        self.btn_lang.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_save = ttk.Button(
            top_bar,
            text=self._t("btn_save"),
            style="Accent.TButton",
            command=self.save_current_file,
        )
        self.btn_save.pack(side=tk.LEFT)

        # Status & game-running banner
        info_bar = ttk.Frame(outer, style="Panel.TFrame", padding=(10, 6))
        info_bar.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(info_bar, textvariable=self.status_var, style="PanelMuted.TLabel").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        self.game_badge = tk.Label(
            info_bar,
            textvariable=self.game_status_var,
            bg=PALETTE["panel"],
            fg=PALETTE["muted"],
            font=("Segoe UI", 9, "bold"),
        )
        self.game_badge.pack(side=tk.RIGHT, padx=(10, 0))

        # Main notebook
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self.tab_profile = ttk.Frame(self.notebook, padding=10)
        self.tab_resources = ttk.Frame(self.notebook, padding=10)
        self.tab_raw = RawJsonTab(
            self.notebook,
            on_apply=self._apply_raw_object,
            on_status=self._set_status,
            lang=self.lang,
        )

        self.notebook.add(self.tab_profile, text=self._t("tab_profile"))
        self.notebook.add(self.tab_resources, text=self._t("tab_resources"))
        self.notebook.add(self.tab_raw, text=self._t("tab_raw"))

        self._build_profile_tab()
        self._build_resources_tab()

    def _build_profile_tab(self) -> None:
        self.prof_box = ttk.LabelFrame(self.tab_profile, text=self._t("profile_group"), padding=10)
        self.prof_box.pack(fill=tk.X, pady=(0, 10))

        self.prof_box.columnconfigure(1, weight=2)
        self.prof_box.columnconfigure(3, weight=1)
        self.prof_box.columnconfigure(5, weight=1)

        self.lbl_company = ttk.Label(self.prof_box, text=self._t("company_label"))
        self.lbl_company.grid(row=0, column=0, sticky=tk.W, padx=(0, 6))
        ttk.Entry(self.prof_box, textvariable=self.company_var, width=26).grid(
            row=0, column=1, sticky=tk.EW, padx=(0, 16)
        )

        self.lbl_money = ttk.Label(self.prof_box, text=self._t("money_label"))
        self.lbl_money.grid(row=0, column=2, sticky=tk.W, padx=(0, 6))
        ttk.Entry(self.prof_box, textvariable=self.money_var, width=14).grid(
            row=0, column=3, sticky=tk.EW, padx=(0, 16)
        )

        self.lbl_xp = ttk.Label(self.prof_box, text=self._t("xp_label"))
        self.lbl_xp.grid(row=0, column=4, sticky=tk.W, padx=(0, 6))
        ttk.Entry(self.prof_box, textvariable=self.xp_var, width=14).grid(row=0, column=5, sticky=tk.EW)

        # Coins toolbar
        coins_bar = ttk.Frame(self.tab_profile)
        coins_bar.pack(fill=tk.X, pady=(0, 8))

        self.lbl_coins_hdr = ttk.Label(coins_bar, text=self._t("coins_header"), style="Title.TLabel")
        self.lbl_coins_hdr.pack(side=tk.LEFT)

        self.btn_add_map = ttk.Button(
            coins_bar, text=self._t("btn_add_map"), command=self._add_missing_coin_map
        )
        self.btn_add_map.pack(side=tk.RIGHT)

        self.btn_only_zero = ttk.Button(
            coins_bar, text=self._t("btn_only_zero"), command=lambda: self._bulk_set_coins(only_zero=True)
        )
        self.btn_only_zero.pack(side=tk.RIGHT, padx=(0, 6))

        self.btn_all_maps = ttk.Button(
            coins_bar, text=self._t("btn_all_maps"), command=lambda: self._bulk_set_coins(only_zero=False)
        )
        self.btn_all_maps.pack(side=tk.RIGHT, padx=(0, 6))

        ttk.Entry(coins_bar, textvariable=self.bulk_coins_var, width=8).pack(side=tk.RIGHT, padx=(4, 6))

        self.lbl_coins_val = ttk.Label(coins_bar, text=self._t("value_label"), style="Muted.TLabel")
        self.lbl_coins_val.pack(side=tk.RIGHT)

        self.coins_scroll = ScrollableFrame(self.tab_profile)
        self.coins_scroll.pack(fill=tk.BOTH, expand=True)

    def _build_resources_tab(self) -> None:
        res_bar = ttk.Frame(self.tab_resources)
        res_bar.pack(fill=tk.X, pady=(0, 8))

        self.lbl_res_map = ttk.Label(res_bar, text=self._t("res_map_label"), style="Title.TLabel")
        self.lbl_res_map.pack(side=tk.LEFT, padx=(0, 8))

        self.res_map_combo = ttk.Combobox(
            res_bar,
            textvariable=self.res_map_var,
            state="readonly",
            width=44,
        )
        self.res_map_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        self.res_map_combo.bind("<<ComboboxSelected>>", self._on_res_map_selected)

        self.chk_all_res = ttk.Checkbutton(
            res_bar,
            text=self._t("chk_show_all_slots"),
            variable=self.show_all_res_var,
            command=self._rebuild_resource_rows,
        )
        self.chk_all_res.pack(side=tk.LEFT, padx=(0, 10))

        self.lbl_res_val = ttk.Label(res_bar, text=self._t("value_label"), style="Muted.TLabel")
        self.lbl_res_val.pack(side=tk.LEFT, padx=(0, 4))

        ttk.Entry(res_bar, textvariable=self.bulk_res_var, width=6).pack(side=tk.LEFT, padx=(0, 6))

        self.btn_fill_primary = ttk.Button(
            res_bar, text=self._t("btn_fill_primary"), command=self._bulk_fill_primary_resources
        )
        self.btn_fill_primary.pack(side=tk.LEFT)

        self.res_scroll = ScrollableFrame(self.tab_resources)
        self.res_scroll.pack(fill=tk.BOTH, expand=True)

        self.lbl_res_hint = ttk.Label(self.tab_resources, text=self._t("res_hint"), style="Muted.TLabel")
        self.lbl_res_hint.pack(anchor=tk.W, pady=(8, 0))

    def toggle_language(self) -> None:
        """Switch UI language live between EN and RU while preserving unsaved form edits."""
        if self.save_obj is not None:
            try:
                self._apply_gui_tabs_to_obj()
            except ValueError:
                pass

        self.lang = "ru" if self.lang == "en" else "en"
        self.title(self._t("window_title"))
        self.lbl_slot.configure(text=self._t("slot_label"))
        self.btn_refresh.configure(text=self._t("btn_refresh"))
        self.btn_open.configure(text=self._t("btn_open_file"))
        self.btn_backups.configure(text=self._t("btn_backups"))
        self.btn_lang.configure(text="RU" if self.lang == "en" else "EN")
        self.btn_save.configure(text=self._t("btn_save"))

        self.notebook.tab(self.tab_profile, text=self._t("tab_profile"))
        self.notebook.tab(self.tab_resources, text=self._t("tab_resources"))
        self.notebook.tab(self.tab_raw, text=self._t("tab_raw"))

        self.prof_box.configure(text=self._t("profile_group"))
        self.lbl_company.configure(text=self._t("company_label"))
        self.lbl_money.configure(text=self._t("money_label"))
        self.lbl_xp.configure(text=self._t("xp_label"))
        self.lbl_coins_hdr.configure(text=self._t("coins_header"))
        self.lbl_coins_val.configure(text=self._t("value_label"))
        self.btn_all_maps.configure(text=self._t("btn_all_maps"))
        self.btn_only_zero.configure(text=self._t("btn_only_zero"))
        self.btn_add_map.configure(text=self._t("btn_add_map"))

        self.lbl_res_map.configure(text=self._t("res_map_label"))
        self.chk_all_res.configure(text=self._t("chk_show_all_slots"))
        self.lbl_res_val.configure(text=self._t("value_label"))
        self.btn_fill_primary.configure(text=self._t("btn_fill_primary"))
        self.lbl_res_hint.configure(text=self._t("res_hint"))

        self.tab_raw.set_language(self.lang)
        self._update_slot_combo_labels()
        self._update_game_badge()

        if self.save_obj is not None:
            keep_res_map = self.current_res_map
            self._rebuild_coins_rows()
            self._rebuild_resource_map_selector(prefer_map=keep_res_map)
            self._update_loaded_status()
        else:
            self._set_status(self._t("status_no_slots" if not self.slots else "status_initial"))

    def _bind_shortcuts(self) -> None:
        self.bind("<Control-s>", lambda _e: self.save_current_file())
        self.bind("<Control-S>", lambda _e: self.save_current_file())
        self.bind("<Control-f>", self._shortcut_find)
        self.bind("<Control-F>", self._shortcut_find)

    def _shortcut_find(self, _event: tk.Event[Any] | None = None) -> None:
        self.notebook.select(self.tab_raw)
        self.tab_raw.focus_search()

    # ------------------------------------------------------------------
    # Process Monitoring & Status
    # ------------------------------------------------------------------
    def _set_status(self, message: str) -> None:
        self.status_var.set(message)

    def _update_game_badge(self) -> None:
        if self._last_game_running is None:
            self.game_status_var.set(self._t("game_checking"))
            self.game_badge.configure(fg=PALETTE["muted"])
        elif self._last_game_running:
            self.game_status_var.set(self._t("game_running", exe=DEFAULT_EXE_NAME))
            self.game_badge.configure(fg=PALETTE["warning"])
        else:
            self.game_status_var.set(self._t("game_closed"))
            self.game_badge.configure(fg=PALETTE["success"])

    def _poll_game_process(self) -> None:
        self._last_game_running = is_game_running(DEFAULT_EXE_NAME)
        self._update_game_badge()
        self._poll_job = self.after(3000, self._poll_game_process)

    def _on_close(self) -> None:
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:
                pass
        self.destroy()

    # ------------------------------------------------------------------
    # Loading Slots & Files
    # ------------------------------------------------------------------
    def _update_slot_combo_labels(self) -> None:
        values = [s.format_display_label(self.lang) for s in self.slots]
        self._suppress_slot_event = True
        try:
            self.slot_combo["values"] = values
            if self.current_path is not None:
                for idx, slot in enumerate(self.slots):
                    if slot.path == self.current_path:
                        self.slot_combo.current(idx)
                        break
        finally:
            self._suppress_slot_event = False

    def refresh_slots(self, auto_load: bool = False) -> None:
        self.labels = self._load_active_labels()
        self.slots = find_steam_save_slots(self.steam_root)
        self._update_slot_combo_labels()

        self._suppress_slot_event = True
        try:
            if self.current_path is None and auto_load and self.slots:
                newest_idx = max(range(len(self.slots)), key=lambda i: self.slots[i].mtime)
                self.slot_combo.current(newest_idx)
                self.load_file(self.slots[newest_idx].path)
            elif not self.slots:
                self.slot_var.set("")
                self._set_status(self._t("status_no_slots"))
        finally:
            self._suppress_slot_event = False

    def _on_slot_selected(self, _event: tk.Event[Any] | None = None) -> None:
        if self._suppress_slot_event:
            return
        idx = self.slot_combo.current()
        if 0 <= idx < len(self.slots):
            self.load_file(self.slots[idx].path)

    def open_manual_file(self) -> None:
        chosen = filedialog.askopenfilename(
            title=self._t("file_dialog_title"),
            filetypes=[
                (self._t("file_dialog_filter_save"), "CompleteSave* *.bak *"),
                (self._t("file_dialog_filter_all"), "*.*"),
            ],
        )
        if chosen:
            self.load_file(Path(chosen))

    def load_file(self, path: Path) -> None:
        try:
            parsed, meta = load_save_file(path)
        except (SSF1Error, OSError) as exc:
            messagebox.showerror(
                self._t("err_load_title"),
                self._t("err_load_msg", path=path, err=exc),
            )
            return

        if not isinstance(parsed.get("SslValue"), dict):
            messagebox.showerror(
                self._t("err_no_sslvalue_title"),
                self._t("err_no_sslvalue_msg"),
            )
            return

        self.current_path = path
        self.save_obj = parsed
        self.meta = meta
        self._populate_all_tabs()
        self._update_loaded_status()

    def _update_loaded_status(self) -> None:
        if self.current_path is None:
            return
        self._set_status(
            self._t(
                "status_loaded",
                path=self.current_path,
                raw=self.meta.raw_size,
                comp=self.meta.compressed_size,
                chunks=self.meta.chunk_count,
                md5=self.meta.md5_hex[:12],
            )
        )

    def _sv(self) -> dict[str, Any]:
        assert self.save_obj is not None
        sv = self.save_obj.get("SslValue")
        if not isinstance(sv, dict):
            raise SSF1Error("Missing SslValue object.")
        return sv

    def _populate_all_tabs(self) -> None:
        if self.save_obj is None:
            return
        sv = self._sv()
        self.company_var.set(str(sv.get("companyName") or ""))
        self.money_var.set(str(sv.get("money", 0)))
        self.xp_var.set(str(sv.get("xp", 0)))

        self._rebuild_coins_rows()
        self._rebuild_resource_map_selector()
        self.tab_raw.set_object(self.save_obj)

    # ------------------------------------------------------------------
    # Tab 1: Profile & Recovery Coins
    # ------------------------------------------------------------------
    def _rebuild_coins_rows(self) -> None:
        for child in self.coins_scroll.inner.winfo_children():
            child.destroy()
        self.coin_vars.clear()

        if self.save_obj is None:
            return

        sv = self._sv()
        coins = sv.get("recoveryCoins")
        last_level = str(sv.get("lastLoadedLevel") or "")
        if not isinstance(coins, dict) or not coins:
            ttk.Label(
                self.coins_scroll.inner,
                text=self._t("no_coins_msg"),
                style="Muted.TLabel",
            ).pack(anchor=tk.W, pady=12, padx=6)
            return

        known_order = get_all_known_map_ids(self.save_obj)
        ordered_keys = [k for k in known_order if k in coins] + [
            k for k in coins.keys() if k not in known_order
        ]

        inner = self.coins_scroll.inner
        inner.columnconfigure(0, weight=1)

        for row_idx, map_id in enumerate(ordered_keys):
            val = coins.get(map_id, 0)
            var = tk.StringVar(value=str(val))
            self.coin_vars[map_id] = var

            label_text = format_map_label(map_id, self.labels, lang=self.lang)
            if map_id == last_level:
                label_text += f"  {self._t('last_played_tag')}"

            row_frame = ttk.Frame(inner, style="Panel.TFrame", padding=(10, 6))
            row_frame.grid(row=row_idx, column=0, sticky=tk.EW, pady=3, padx=2)
            row_frame.columnconfigure(0, weight=1)

            lbl_fg = PALETTE["warning"] if val == 0 else PALETTE["fg"]
            tk.Label(
                row_frame,
                text=label_text,
                bg=PALETTE["panel"],
                fg=lbl_fg,
                anchor=tk.W,
                font=("Segoe UI", 10, "bold" if map_id == last_level else "normal"),
            ).grid(row=0, column=0, sticky=tk.EW, padx=(0, 10))

            ttk.Entry(row_frame, textvariable=var, width=10, justify=tk.RIGHT).grid(
                row=0, column=1, padx=(0, 6)
            )
            ttk.Button(
                row_frame,
                text="+50",
                width=5,
                command=lambda v=var: self._increment_var(v, 50),
            ).grid(row=0, column=2)

    def _increment_var(self, var: tk.StringVar, delta: int) -> None:
        try:
            cur = int(var.get().strip() or "0")
        except ValueError:
            cur = 0
        var.set(str(max(0, cur + delta)))

    def _bulk_set_coins(self, only_zero: bool) -> None:
        if not self.coin_vars:
            return
        try:
            target = int(self.bulk_coins_var.get().strip())
            if target < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(self._t("err_invalid_number_title"), self._t("err_invalid_coins"))
            return

        changed = 0
        for var in self.coin_vars.values():
            try:
                cur = int(var.get().strip() or "0")
            except ValueError:
                cur = 0
            if not only_zero or cur == 0:
                var.set(str(target))
                changed += 1
        self._set_status(self._t("status_coins_updated", count=changed))

    def _add_missing_coin_map(self) -> None:
        if self.save_obj is None:
            return
        sv = self._sv()
        coins = sv.get("recoveryCoins")
        if not isinstance(coins, dict):
            coins = {}
            sv["recoveryCoins"] = coins

        missing = [m for m in get_all_known_map_ids(self.save_obj) if m not in coins]
        if not missing:
            messagebox.showinfo(self._t("all_maps_present_title"), self._t("all_maps_present_msg"))
            return

        try:
            self._apply_profile_and_coins_to_obj()
        except ValueError:
            pass

        dlg = tk.Toplevel(self)
        dlg.title(self._t("add_map_title"))
        dlg.configure(bg=PALETTE["bg"])
        dlg.transient(self)
        dlg.grab_set()
        dlg.geometry("540x330")

        ttk.Label(dlg, text=self._t("add_map_prompt"), padding=(12, 10)).pack(anchor=tk.W)
        lb = tk.Listbox(
            dlg,
            bg=PALETTE["surface"],
            fg=PALETTE["fg"],
            selectbackground=PALETTE["accent"],
            selectforeground="#ffffff",
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            font=("Segoe UI", 10),
        )
        lb.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 10))
        for m in missing:
            lb.insert(tk.END, format_map_label(m, self.labels, lang=self.lang))
        lb.selection_set(0)

        def confirm() -> None:
            sel = lb.curselection()
            if not sel:
                return
            map_id = missing[sel[0]]
            coins[map_id] = 100
            self._rebuild_coins_rows()
            self._set_status(self._t("status_map_added", map_id=map_id))
            dlg.destroy()

        btn_row = ttk.Frame(dlg, padding=(12, 0, 12, 12))
        btn_row.pack(fill=tk.X)
        ttk.Button(btn_row, text=self._t("btn_add"), style="Accent.TButton", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(btn_row, text=self._t("btn_cancel"), command=dlg.destroy).pack(side=tk.RIGHT, padx=(0, 8))

    # ------------------------------------------------------------------
    # Tab 2: Warehouse Resources (fobsResources)
    # ------------------------------------------------------------------
    def _rebuild_resource_map_selector(self, prefer_map: str | None = None) -> None:
        self.res_map_ids = []
        self.current_res_map = None
        if self.save_obj is None:
            self.res_map_combo["values"] = []
            self.res_map_var.set("")
            self._rebuild_resource_rows()
            return

        sv = self._sv()
        fobs = sv.get("fobsResources")
        if not isinstance(fobs, dict) or not fobs:
            self.res_map_combo["values"] = []
            self.res_map_var.set("")
            self._rebuild_resource_rows()
            return

        known_order = get_all_known_map_ids(self.save_obj)
        self.res_map_ids = [k for k in known_order if k in fobs] + [
            k for k in fobs.keys() if k not in known_order
        ]

        display_items: list[str] = []
        has_tag = f"  {self._t('res_has_items')}"
        for map_id in self.res_map_ids:
            entry = fobs.get(map_id)
            arr = entry.get("resources", []) if isinstance(entry, dict) else []
            has_any = isinstance(arr, list) and any(isinstance(x, (int, float)) and x > 0 for x in arr)
            suffix = has_tag if has_any else ""
            display_items.append(format_map_label(map_id, self.labels, lang=self.lang) + suffix)

        self.res_map_combo["values"] = display_items
        target_map = prefer_map if prefer_map in self.res_map_ids else str(sv.get("lastLoadedLevel") or "")
        default_idx = self.res_map_ids.index(target_map) if target_map in self.res_map_ids else 0
        self.res_map_combo.current(default_idx)
        self.current_res_map = self.res_map_ids[default_idx]
        self._rebuild_resource_rows()

    def _on_res_map_selected(self, _event: tk.Event[Any] | None = None) -> None:
        try:
            self._apply_current_resource_map_to_obj()
        except ValueError as exc:
            messagebox.showerror(self._t("err_res_num_title"), str(exc))
            return

        idx = self.res_map_combo.current()
        if 0 <= idx < len(self.res_map_ids):
            self.current_res_map = self.res_map_ids[idx]
            self._rebuild_resource_rows()

    def _rebuild_resource_rows(self) -> None:
        for child in self.res_scroll.inner.winfo_children():
            child.destroy()
        self.res_vars.clear()

        if self.save_obj is None or self.current_res_map is None:
            ttk.Label(
                self.res_scroll.inner,
                text=self._t("no_fobs_msg"),
                style="Muted.TLabel",
            ).pack(anchor=tk.W, pady=12, padx=6)
            return

        sv = self._sv()
        fobs = sv.get("fobsResources", {})
        entry = fobs.get(self.current_res_map) if isinstance(fobs, dict) else None
        arr = entry.get("resources") if isinstance(entry, dict) else None
        if not isinstance(arr, list):
            ttk.Label(
                self.res_scroll.inner,
                text=self._t("no_res_array_msg"),
                style="Muted.TLabel",
            ).pack(anchor=tk.W, pady=12, padx=6)
            return

        primary = set(int(i) for i in self.labels.get("primary_resource_indices", [4, 5, 6, 7, 8]))
        show_all = self.show_all_res_var.get()
        indices = [
            i
            for i in range(len(arr))
            if show_all or (i in primary) or (isinstance(arr[i], (int, float)) and arr[i] != 0)
        ]

        inner = self.res_scroll.inner
        inner.columnconfigure(0, weight=1)

        ttk.Label(
            inner,
            text=self._t("res_array_len", length=len(arr)),
            style="Muted.TLabel",
        ).grid(row=0, column=0, sticky=tk.W, padx=6, pady=(2, 6))

        for pos, idx in enumerate(indices, start=1):
            val = arr[idx]
            var = tk.StringVar(value=str(val))
            self.res_vars[idx] = var

            row_frame = ttk.Frame(inner, style="Panel.TFrame", padding=(10, 6))
            row_frame.grid(row=pos, column=0, sticky=tk.EW, pady=3, padx=2)
            row_frame.columnconfigure(0, weight=1)

            fg = PALETTE["fg"] if idx in primary else PALETTE["muted"]
            tk.Label(
                row_frame,
                text=format_resource_label(idx, self.labels, lang=self.lang),
                bg=PALETTE["panel"],
                fg=fg,
                anchor=tk.W,
                font=("Segoe UI", 10),
            ).grid(row=0, column=0, sticky=tk.EW, padx=(0, 10))

            ttk.Entry(row_frame, textvariable=var, width=10, justify=tk.RIGHT).grid(
                row=0, column=1, padx=(0, 6)
            )
            ttk.Button(
                row_frame,
                text="+50",
                width=5,
                command=lambda v=var: self._increment_var(v, 50),
            ).grid(row=0, column=2)

    def _bulk_fill_primary_resources(self) -> None:
        if not self.res_vars:
            return
        try:
            target = int(self.bulk_res_var.get().strip())
            if target < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(self._t("err_invalid_number_title"), self._t("err_invalid_res"))
            return

        primary = set(int(i) for i in self.labels.get("primary_resource_indices", [4, 5, 6, 7, 8]))
        filled = 0
        for idx, var in self.res_vars.items():
            if idx in primary:
                var.set(str(target))
                filled += 1
        self._set_status(self._t("status_res_updated", count=filled))

    # ------------------------------------------------------------------
    # Synchronization Between Tabs & save_obj
    # ------------------------------------------------------------------
    def _parse_non_negative_int(self, raw: str, field_name: str) -> int:
        try:
            val = int(raw.strip())
        except ValueError as exc:
            raise ValueError(self._t("err_field_int", field=field_name, raw=raw)) from exc
        if val < 0:
            raise ValueError(self._t("err_field_neg", field=field_name))
        return val

    def _apply_profile_and_coins_to_obj(self) -> None:
        if self.save_obj is None:
            return
        sv = self._sv()
        sv["companyName"] = self.company_var.get()
        sv["money"] = self._parse_non_negative_int(self.money_var.get(), self._t("field_money"))
        sv["xp"] = self._parse_non_negative_int(self.xp_var.get(), self._t("field_xp"))

        if self.coin_vars:
            coins = sv.get("recoveryCoins")
            if not isinstance(coins, dict):
                coins = {}
                sv["recoveryCoins"] = coins
            for map_id, var in self.coin_vars.items():
                coins[map_id] = self._parse_non_negative_int(
                    var.get(), self._t("field_tokens", map_id=map_id)
                )

    def _apply_current_resource_map_to_obj(self) -> None:
        if self.save_obj is None or self.current_res_map is None or not self.res_vars:
            return
        sv = self._sv()
        fobs = sv.get("fobsResources")
        if not isinstance(fobs, dict):
            return
        entry = fobs.get(self.current_res_map)
        if not isinstance(entry, dict) or not isinstance(entry.get("resources"), list):
            return
        arr = entry["resources"]
        for idx, var in self.res_vars.items():
            if 0 <= idx < len(arr):
                arr[idx] = self._parse_non_negative_int(
                    var.get(), self._t("field_resource", idx=idx)
                )

    def _apply_gui_tabs_to_obj(self) -> None:
        self._apply_profile_and_coins_to_obj()
        self._apply_current_resource_map_to_obj()

    def _on_tab_changed(self, _event: tk.Event[Any] | None = None) -> None:
        if self.save_obj is None:
            return
        selected = self.notebook.nametowidget(self.notebook.select())
        if selected is self.tab_raw and not self.tab_raw.is_dirty:
            try:
                self._apply_gui_tabs_to_obj()
                self.tab_raw.set_object(self.save_obj)
            except ValueError as exc:
                self._set_status(self._t("status_sync_err", err=exc))

    def _apply_raw_object(self, parsed: dict[str, Any]) -> None:
        self.save_obj = parsed
        self._populate_all_tabs()

    # ------------------------------------------------------------------
    # Save & Backup Restore
    # ------------------------------------------------------------------
    def save_current_file(self) -> None:
        if self.current_path is None or self.save_obj is None:
            messagebox.showwarning(self._t("no_file_title"), self._t("no_file_msg"))
            return

        if is_game_running(DEFAULT_EXE_NAME):
            proceed = messagebox.askyesno(
                self._t("game_running_title"),
                self._t("game_running_save_msg", exe=DEFAULT_EXE_NAME),
                icon="warning",
            )
            if not proceed:
                return

        selected = self.notebook.nametowidget(self.notebook.select())
        try:
            if selected is self.tab_raw or self.tab_raw.is_dirty:
                parsed = self.tab_raw.parse_current_json()
                packed = pack_ssf1_raw(
                    self.tab_raw.get_raw_text(),
                    flag=self.meta.flag,
                    chunk_size=self.meta.chunk_size,
                )
                self.save_obj = parsed
            else:
                self._apply_gui_tabs_to_obj()
                packed = pack_ssf1(
                    self.save_obj,
                    flag=self.meta.flag,
                    chunk_size=self.meta.chunk_size,
                )

            _, new_meta = unpack_ssf1(packed)
            backup_path = create_backup(self.current_path, self.backup_root)
            write_atomic(self.current_path, packed)
        except (ValueError, SSF1Error, OSError) as exc:
            messagebox.showerror(self._t("err_save_title"), str(exc))
            return

        self.meta = new_meta
        self._populate_all_tabs()
        self.refresh_slots(auto_load=False)
        self._update_loaded_status()
        messagebox.showinfo(
            self._t("saved_title"),
            self._t("saved_msg", path=self.current_path, backup=backup_path, md5=self.meta.md5_hex),
        )

    def open_backups_dialog(self) -> None:
        if self.current_path is None:
            messagebox.showwarning(self._t("no_file_title"), self._t("no_file_msg"))
            return
        backups = list_backups(self.current_path, self.backup_root)
        BackupsDialog(self, backups=backups, on_restore=self._restore_selected_backup, lang=self.lang)

    def _restore_selected_backup(self, backup_path: Path) -> None:
        if self.current_path is None:
            return
        if is_game_running(DEFAULT_EXE_NAME):
            if not messagebox.askyesno(
                self._t("game_running_title"),
                self._t("game_running_restore_msg", exe=DEFAULT_EXE_NAME),
                icon="warning",
            ):
                return
        try:
            create_backup(self.current_path, self.backup_root)
            restore_backup(backup_path, self.current_path)
        except (SSF1Error, OSError) as exc:
            messagebox.showerror(self._t("err_restore_title"), str(exc))
            return

        self.load_file(self.current_path)
        self.refresh_slots(auto_load=False)
        messagebox.showinfo(self._t("restored_title"), self._t("restored_msg", name=backup_path.name))
