#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import base64
import copy
import json
import os
import subprocess
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog

# ---------- constants ----------
APP_NAME = "OpenOCS"
VERSION = "1.2.0"

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".openOCS")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

LAUNCH_TOOLS = ["opencode", "claude", "cursor"]
LAUNCH_MODES = [("tabs", "单窗口多标签"), ("windows", "多窗口")]

DEFAULT_PROFILE = {
    "paths": [],
    "launch_tool": "opencode",
    "window_title": "OpenOCS",
    "require_admin": False,
    "launch_mode": "tabs",
}

DEFAULT_CONFIG = {
    "terminal_path": "wt.exe",
    "profiles": {"Default": dict(DEFAULT_PROFILE)},
    "active_profile": "Default",
}


# ================================================================
#  Config I/O
# ================================================================

def load_config():
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.isfile(CONFIG_FILE):
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (json.JSONDecodeError, IOError):
        return dict(DEFAULT_CONFIG)

    cfg.setdefault("terminal_path", "wt.exe")
    cfg.setdefault("profiles", {"Default": dict(DEFAULT_PROFILE)})
    cfg.setdefault("active_profile", "Default")

    if cfg["active_profile"] not in cfg["profiles"]:
        cfg["active_profile"] = "Default"
        if "Default" not in cfg["profiles"]:
            cfg["profiles"]["Default"] = dict(DEFAULT_PROFILE)

    for p in cfg["profiles"].values():
        for k, v in DEFAULT_PROFILE.items():
            p.setdefault(k, v)

    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)


# ================================================================
#  Launch Logic
# ================================================================

def _encode_ps_cmd(command):
    return base64.b64encode(command.encode("utf-16-le")).decode()


def _make_tab_args(path, tool):
    ps_cmd = "Set-Location '" + path + "'; if ($?) { " + tool + " }"
    encoded = _encode_ps_cmd(ps_cmd)
    return ["powershell.exe", "-NoExit", "-EncodedCommand", encoded]


def _build_argv(terminal, title, path, tool):
    return [terminal, "--title", title] + _make_tab_args(path, tool)


def launch_wt(config, profile_key, paths):
    if not paths:
        return

    profile = config["profiles"].get(profile_key, dict(DEFAULT_PROFILE))
    tool = profile.get("launch_tool", "opencode")
    title = profile.get("window_title", APP_NAME)
    require_admin = profile.get("require_admin", False)
    launch_mode = profile.get("launch_mode", "tabs")
    terminal = config.get("terminal_path", "wt.exe")

    def _exec(argv):
        if require_admin:
            args_str = " ".join(argv)
            cmd = ["powershell.exe", "-NoProfile", "-Command",
                   "Start-Process " + terminal + " -Verb RunAs -ArgumentList '" + args_str + "'"]
            return subprocess.Popen(cmd, shell=False)
        return subprocess.Popen(argv, shell=False)

    try:
        if launch_mode == "windows":
            for p in paths:
                _exec([terminal, "--title", title] + _make_tab_args(p, tool))
        else:
            # Tabs mode: first call opens window, subsequent calls add tabs
            for i, p in enumerate(paths):
                if i == 0:
                    argv = [terminal, "-w", "0", "--title", title] + _make_tab_args(p, tool)
                else:
                    argv = [terminal, "-w", "0", "new-tab", "--title", title] + _make_tab_args(p, tool)
                _exec(argv)
                if i < len(paths) - 1:
                    time.sleep(0.3)
    except FileNotFoundError:
        messagebox.showerror(
            "启动失败",
            "找不到终端程序: " + terminal + "\n\n"
            "请在「设置」中配置正确的终端路径，\n"
            "或确认已安装 Windows Terminal。\n\n"
            "  winget install Microsoft.WindowsTerminal"
        )
    except Exception as e:
        messagebox.showerror("启动失败", str(e))


# ================================================================
#  Tab 1 - Paths
# ================================================================

class PathsTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self._path_vars = []
        self._path_frames = []

        # --- row 1: profile selector (left) | launch buttons (right) ---
        row1 = ttk.Frame(self)
        row1.pack(fill=tk.X, padx=12, pady=(12, 4))

        ttk.Label(row1, text="当前配置:").pack(side=tk.LEFT)
        self.profile_var = tk.StringVar()
        self.profile_cb = ttk.Combobox(
            row1, textvariable=self.profile_var, state="readonly", width=18
        )
        self.profile_cb.pack(side=tk.LEFT, padx=(6, 12))
        self.profile_cb.bind("<<ComboboxSelected>>", self._on_profile_switch)

        ttk.Button(row1, text="启动全部", command=self._launch_all).pack(
            side=tk.RIGHT, padx=(2, 0))
        ttk.Button(row1, text="启动选中", command=self._launch_selected).pack(
            side=tk.RIGHT, padx=2)

        # --- row 2: path management buttons ---
        row2 = ttk.Frame(self)
        row2.pack(fill=tk.X, padx=12, pady=(0, 8))

        ttk.Button(row2, text="添加路径", command=self._add_path).pack(
            side=tk.LEFT, padx=(0, 2))
        ttk.Button(row2, text="编辑", command=self._edit_path).pack(
            side=tk.LEFT, padx=2)
        ttk.Button(row2, text="删除", command=self._remove_path).pack(
            side=tk.LEFT, padx=2)

        ttk.Label(row2, text="（勾选要启动的路径）", foreground="gray").pack(
            side=tk.LEFT, padx=(12, 0))

        # --- path list ---
        list_frame = ttk.Frame(self)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))

        self.canvas = tk.Canvas(list_frame, borderwidth=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.canvas.yview)
        self.scroll_frame = ttk.Frame(self.canvas)

        self.scroll_frame.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.canvas.bind("<Enter>", self._bind_mousewheel)
        self.canvas.bind("<Leave>", self._unbind_mousewheel)

        self._refresh_profile_list()
        self._refresh_path_list()

    def _bind_mousewheel(self, _event):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_mousewheel(self, _event):
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _refresh_profile_list(self):
        profiles = list(self.app.config["profiles"].keys())
        self.profile_cb["values"] = profiles
        self.profile_var.set(self.app.config["active_profile"])

    def _on_profile_switch(self, _event):
        new = self.profile_var.get()
        if new != self.app.config["active_profile"]:
            self.app.config["active_profile"] = new
            save_config(self.app.config)
            self._refresh_path_list()
            self.app.settings_tab._load_profile_settings()
            self.app._update_status()

    def _get_active_profile(self):
        key = self.app.config["active_profile"]
        return self.app.config["profiles"].get(key, dict(DEFAULT_PROFILE))

    def _clear_path_list(self):
        for f in self._path_frames:
            f.destroy()
        self._path_vars.clear()
        self._path_frames.clear()

    def _refresh_path_list(self):
        self._clear_path_list()
        for p in self._get_active_profile().get("paths", []):
            self._add_path_row(p)

    def _add_path_row(self, path_str):
        var = tk.BooleanVar(value=False)
        frame = ttk.Frame(self.scroll_frame)
        frame.pack(fill=tk.X, pady=1)

        ttk.Checkbutton(frame, variable=var).pack(side=tk.LEFT)
        ttk.Label(frame, text=path_str, anchor="w").pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        self._path_vars.append((path_str, var))
        self._path_frames.append(frame)

    def _get_paths(self):
        return [v[0] for v in self._path_vars]

    def _get_selected_paths(self):
        return [p for p, v in self._path_vars if v.get()]

    def _save_paths(self):
        self._get_active_profile()["paths"] = self._get_paths()

    def _add_path(self):
        result = _PathDialog(self.winfo_toplevel(), title="添加路径").show()
        if not result:
            return
        if result in self._get_paths():
            messagebox.showwarning("重复", "此路径已在列表中。")
            return
        self._add_path_row(result)
        self._save_paths()
        save_config(self.app.config)

    def _edit_path(self):
        selected = self._get_selected_paths()
        if len(selected) != 1:
            messagebox.showinfo("编辑路径", "请只选择一个路径进行编辑。")
            return
        old = selected[0]
        new = simpledialog.askstring(
            "编辑路径", "请编辑目录路径:",
            initialvalue=old, parent=self.winfo_toplevel()
        )
        if not new or new.strip() == old:
            return
        new = new.strip()
        if new in self._get_paths() and new != old:
            messagebox.showwarning("重复", "此路径已在列表中。")
            return
        for i, (p, v) in enumerate(self._path_vars):
            if p == old:
                self._path_vars[i] = (new, v)
                break
        self._save_paths()
        save_config(self.app.config)
        self._refresh_path_list()

    def _remove_path(self):
        selected = self._get_selected_paths()
        if not selected:
            messagebox.showinfo("删除路径", "请选择要删除的路径。")
            return
        if not messagebox.askyesno(
            "确认删除", "确定要删除 " + str(len(selected)) + " 个已选路径吗？"
        ):
            return
        self._path_vars = [(p, v) for p, v in self._path_vars if p not in selected]
        self._save_paths()
        save_config(self.app.config)
        self._refresh_path_list()

    def _launch_selected(self):
        paths = self._get_selected_paths()
        if not paths:
            messagebox.showinfo("启动", "请至少勾选一个路径再启动。")
            return
        launch_wt(self.app.config, self.app.config["active_profile"], paths)

    def _launch_all(self):
        paths = self._get_paths()
        if not paths:
            messagebox.showinfo("启动", "暂未配置路径，请先添加。")
            return
        launch_wt(self.app.config, self.app.config["active_profile"], paths)

    def external_profile_refresh(self):
        self._refresh_profile_list()
        self._refresh_path_list()


# ================================================================
#  Tab 2 - Settings
# ================================================================

class SettingsTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self._vars = {}
        self._building = False

        # --- section: global ---
        header_global = ttk.Label(
            self, text="全局设置", font=("", 10, "bold")
        )
        header_global.pack(anchor="w", padx=16, pady=(12, 4))

        # terminal path
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=4)
        ttk.Label(row, text="终端路径:", width=12, anchor="e").pack(side=tk.LEFT)
        self._terminal_var = tk.StringVar()
        ttk.Entry(row, textvariable=self._terminal_var, width=40).pack(
            side=tk.LEFT, padx=(8, 4), fill=tk.X, expand=True)
        ttk.Button(row, text="浏览...", command=self._browse_terminal).pack(
            side=tk.LEFT)
        ttk.Label(
            self,
            text="（如需更换其他终端工具，请填写其可执行文件路径）",
            foreground="gray", font=("", 9)
        ).pack(anchor="w", padx=28, pady=(0, 4))

        # --- separator ---
        ttk.Separator(self, orient="horizontal").pack(fill=tk.X, padx=12, pady=12)

        # --- section: per-profile ---
        header_profile = ttk.Label(
            self, text="当前配置设置", font=("", 10, "bold")
        )
        header_profile.pack(anchor="w", padx=16, pady=(0, 4))

        # launch tool
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=4)
        ttk.Label(row, text="启动工具:", width=12, anchor="e").pack(side=tk.LEFT)
        self._vars["launch_tool"] = tk.StringVar()
        cb = ttk.Combobox(
            row, textvariable=self._vars["launch_tool"],
            state="readonly", values=LAUNCH_TOOLS, width=18
        )
        cb.pack(side=tk.LEFT, padx=(8, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._on_change())

        # window title
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=4)
        ttk.Label(row, text="窗口标题:", width=12, anchor="e").pack(side=tk.LEFT)
        self._vars["window_title"] = tk.StringVar()
        ttk.Entry(row, textvariable=self._vars["window_title"], width=30).pack(
            side=tk.LEFT, padx=(8, 0))

        # launch mode (radio)
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=4)
        ttk.Label(row, text="启动方式:", width=12, anchor="e").pack(side=tk.LEFT)
        self._vars["launch_mode"] = tk.StringVar()
        mode_frame = ttk.Frame(row)
        mode_frame.pack(side=tk.LEFT, padx=(8, 0))
        for value, label in LAUNCH_MODES:
            ttk.Radiobutton(
                mode_frame, text=label, value=value,
                variable=self._vars["launch_mode"], command=self._on_change
            ).pack(side=tk.LEFT, padx=(0, 12))

        # require admin
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=4)
        ttk.Label(row, text="管理员模式:", width=12, anchor="e").pack(side=tk.LEFT)
        self._vars["require_admin"] = tk.BooleanVar()
        ttk.Checkbutton(
            row, text="以管理员权限启动终端",
            variable=self._vars["require_admin"], command=self._on_change
        ).pack(side=tk.LEFT, padx=(8, 0))

        ttk.Label(
            self,
            text="（以上设置仅对当前配置生效，切换配置后自动加载对应设置）",
            foreground="gray", font=("", 9)
        ).pack(anchor="w", padx=28, pady=(8, 0))

        self._load_all()

    def _browse_terminal(self):
        path = filedialog.askopenfilename(
            title="选择终端可执行文件",
            filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")]
        )
        if path:
            self._terminal_var.set(path)
            self.app.config["terminal_path"] = path
            save_config(self.app.config)

    def _load_all(self):
        self._building = True
        self._terminal_var.set(self.app.config.get("terminal_path", "wt.exe"))
        self._building = False
        self._load_profile_settings()

    def _load_profile_settings(self, *_):
        if self._building:
            return
        self._building = True
        profile = self._get_active_profile()
        for key, var in self._vars.items():
            var.set(profile.get(key))
        self._building = False

    def _get_active_profile(self):
        key = self.app.config["active_profile"]
        return self.app.config["profiles"].get(key, dict(DEFAULT_PROFILE))

    def _on_change(self):
        if self._building:
            return
        if self._terminal_var.get() != self.app.config.get("terminal_path", "wt.exe"):
            self.app.config["terminal_path"] = self._terminal_var.get()
        profile = self._get_active_profile()
        for key, var in self._vars.items():
            profile[key] = var.get()
        save_config(self.app.config)


# ================================================================
#  Tab 3 - Profiles
# ================================================================

class ProfilesTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app

        ttk.Label(self, text="配置管理", font=("", 10, "bold")).pack(
            anchor="w", padx=12, pady=(12, 4))

        list_frame = ttk.Frame(self)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))

        self.listbox = tk.Listbox(
            list_frame, height=8, exportselection=False, activestyle="none"
        )
        self.listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill=tk.X, padx=12, pady=(0, 12))

        ttk.Button(btn_frame, text="+ 新建", command=self._new_profile).pack(
            side=tk.LEFT, padx=(0, 2))
        ttk.Button(btn_frame, text="克隆", command=self._clone_profile).pack(
            side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="激活", command=self._activate_profile).pack(
            side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="重命名", command=self._rename_profile).pack(
            side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="删除", command=self._delete_profile).pack(
            side=tk.RIGHT, padx=(0, 2))

        self._refresh()

    def _refresh(self):
        sel = self._selected()
        self.listbox.delete(0, tk.END)
        for name in self.app.config["profiles"]:
            marker = " *当前" if name == self.app.config["active_profile"] else ""
            self.listbox.insert(tk.END, name + marker)
        if sel and sel in self.app.config["profiles"]:
            idx = list(self.app.config["profiles"].keys()).index(sel)
            self.listbox.selection_set(idx)

    def _selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return None
        return self.listbox.get(sel[0]).replace(" *当前", "")

    def _on_select(self, _event):
        pass

    def _new_profile(self):
        name = simpledialog.askstring(
            "新建配置", "配置名称:", parent=self.winfo_toplevel()
        )
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self.app.config["profiles"]:
            messagebox.showwarning("重复", "配置 \"" + name + "\" 已存在。")
            return
        self.app.config["profiles"][name] = dict(DEFAULT_PROFILE)
        self.app.config["active_profile"] = name
        save_config(self.app.config)
        self._refresh()
        self.app.paths_tab.external_profile_refresh()
        self.app.settings_tab._load_profile_settings()
        self.app._update_status()

    def _clone_profile(self):
        src = self._selected()
        if not src:
            messagebox.showinfo("克隆", "请先选择要克隆的配置。")
            return
        name = simpledialog.askstring(
            "克隆配置", "将 \"" + src + "\" 克隆为:",
            parent=self.winfo_toplevel()
        )
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self.app.config["profiles"]:
            messagebox.showwarning("重复", "配置 \"" + name + "\" 已存在。")
            return
        self.app.config["profiles"][name] = copy.deepcopy(
            self.app.config["profiles"][src])
        save_config(self.app.config)
        self._refresh()

    def _activate_profile(self):
        name = self._selected()
        if not name:
            messagebox.showinfo("激活", "请选择要激活的配置。")
            return
        if name == self.app.config["active_profile"]:
            return
        self.app.config["active_profile"] = name
        save_config(self.app.config)
        self._refresh()
        self.app.paths_tab.external_profile_refresh()
        self.app.settings_tab._load_profile_settings()
        self.app._update_status()

    def _rename_profile(self):
        old = self._selected()
        if not old:
            messagebox.showinfo("重命名", "请选择要重命名的配置。")
            return
        if old == "Default":
            messagebox.showwarning("重命名", "无法重命名默认配置。")
            return
        new = simpledialog.askstring(
            "重命名配置", "将 \"" + old + "\" 重命名为:",
            initialvalue=old, parent=self.winfo_toplevel()
        )
        if not new or new.strip() == old:
            return
        new = new.strip()
        if new in self.app.config["profiles"]:
            messagebox.showwarning("重复", "配置 \"" + new + "\" 已存在。")
            return
        self.app.config["profiles"][new] = self.app.config["profiles"].pop(old)
        if self.app.config["active_profile"] == old:
            self.app.config["active_profile"] = new
        save_config(self.app.config)
        self._refresh()
        self.app.paths_tab.external_profile_refresh()
        self.app.settings_tab._load_profile_settings()
        self.app._update_status()

    def _delete_profile(self):
        name = self._selected()
        if not name:
            messagebox.showinfo("删除", "请选择要删除的配置。")
            return
        if name == "Default":
            messagebox.showwarning("删除", "无法删除默认配置。")
            return
        if len(self.app.config["profiles"]) <= 1:
            messagebox.showwarning("删除", "无法删除唯一剩下的配置。")
            return
        if not messagebox.askyesno(
            "确认删除",
            "确定要删除配置 \"" + name + "\" 吗？\n\n此操作无法撤销。"
        ):
            return
        del self.app.config["profiles"][name]
        if self.app.config["active_profile"] == name:
            self.app.config["active_profile"] = next(iter(self.app.config["profiles"]))
        save_config(self.app.config)
        self._refresh()
        self.app.paths_tab.external_profile_refresh()
        self.app.settings_tab._load_profile_settings()
        self.app._update_status()


# ================================================================
#  Tab 4 - About
# ================================================================

class AboutTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        frame = ttk.Frame(self)
        frame.pack(expand=True)

        ttk.Label(frame, text=APP_NAME, font=("", 20, "bold")).pack(pady=(20, 4))
        ttk.Label(frame, text="版本 " + VERSION, font=("", 10)).pack(pady=(0, 8))
        ttk.Label(
            frame,
            text=(
                "一键在 Windows 终端中\n"
                "打开多个 opencode 会话。\n\n"
                "配置文件:  %USERPROFILE%\\.openOCS\\config.json"
            ),
            justify="center", foreground="gray",
        ).pack(pady=(0, 16))

        ttk.Button(
            frame, text="打开配置目录",
            command=lambda: os.startfile(CONFIG_DIR)
        ).pack(pady=(4, 20))


# ================================================================
#  Path Dialog (with Browse button)
# ================================================================

class _PathDialog:
    def __init__(self, parent, title="添加路径"):
        self.result = None
        self.top = tk.Toplevel(parent)
        self.top.title(title)
        self.top.transient(parent)
        self.top.grab_set()
        self.top.resizable(False, False)

        frame = ttk.Frame(self.top, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="请输入或选择目录路径:").pack(anchor="w", pady=(0, 6))

        self.entry_var = tk.StringVar()
        entry = ttk.Entry(frame, textvariable=self.entry_var, width=50)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(frame, text="浏览...", command=self._browse).pack(
            side=tk.LEFT, padx=(6, 0))

        btn_row = ttk.Frame(self.top, padding=(12, 0, 12, 12))
        btn_row.pack(fill=tk.X)
        ttk.Button(btn_row, text="确定", command=self._ok).pack(side=tk.LEFT)

        self.top.bind("<Return>", lambda e: self._ok())
        self.top.bind("<Escape>", lambda e: self._cancel())

        self.top.update_idletasks()
        w, h = self.top.winfo_width(), self.top.winfo_height()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        self.top.geometry("+{0}+{1}".format(x, y))

        entry.focus_set()

    def _browse(self):
        path = filedialog.askdirectory(parent=self.top, title="选择目录")
        if path:
            self.entry_var.set(path)

    def _ok(self):
        path = self.entry_var.get().strip()
        if path:
            self.result = path
        self.top.destroy()

    def _cancel(self):
        self.top.destroy()

    def show(self):
        self.top.wait_window()
        return self.result


# ================================================================
#  Main App
# ================================================================

class App:
    def __init__(self):
        self.config = load_config()

        self.root = tk.Tk()
        self.root.title(APP_NAME + " v" + VERSION)
        self.root.geometry("640x520")
        self.root.minsize(540, 400)

        style = ttk.Style()
        style.theme_use("vista" if "vista" in style.theme_names() else "default")

        # status bar
        self.status_var = tk.StringVar()
        status = ttk.Frame(self.root)
        status.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Separator(status, orient="horizontal").pack(fill=tk.X)
        ttk.Label(status, textvariable=self.status_var, padding=(8, 4)).pack(side=tk.LEFT)

        # notebook
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 0))

        self.paths_tab = PathsTab(self.notebook, self)
        self.settings_tab = SettingsTab(self.notebook, self)
        self.profiles_tab = ProfilesTab(self.notebook, self)
        self.about_tab = AboutTab(self.notebook)

        self.notebook.add(self.paths_tab, text="  路径  ")
        self.notebook.add(self.settings_tab, text="  设置  ")
        self.notebook.add(self.profiles_tab, text="  配置  ")
        self.notebook.add(self.about_tab, text="  关于  ")

        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_change)

        self.root.bind("<Control-l>", lambda e: self.paths_tab._launch_all())
        self.root.bind("<Control-n>", lambda e: self.paths_tab._add_path())

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._update_status()

    def _update_status(self):
        self.status_var.set(
            "当前配置: " + self.config["active_profile"]
            + "    终端: " + self.config.get("terminal_path", "wt.exe")
        )

    def _on_tab_change(self, _event):
        tab_id = self.notebook.index(self.notebook.select())
        if tab_id == 0:
            self.paths_tab._refresh_profile_list()
            self.paths_tab._refresh_path_list()

    def _on_close(self):
        save_config(self.config)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
