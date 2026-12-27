"""Small self-contained installer used for the delivery build."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_NAME = "KulonTool"
APP_VERSION = "0.0.1"
DEFAULT_INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Programs" / APP_NAME


def _payload_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    # PyInstaller keeps the original data-file name when the payload is
    # bundled with ``--add-data ...;.``. Keep the legacy name as a fallback so
    # older installer builds remain understandable, while the current
    # portable package name is resolved correctly.
    for name in ("KulonTool_v0.0.1_Portable.zip", "payload.zip"):
        candidate = base / name
        if candidate.is_file():
            return candidate
    return base / "KulonTool_v0.0.1_Portable.zip"


def _safe_extract(archive: zipfile.ZipFile, destination: Path) -> None:
    root = destination.resolve()
    for member in archive.infolist():
        target = (destination / member.filename).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Unsafe archive path: {member.filename}")
    archive.extractall(destination)


def _copy_tree(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)


def main() -> None:
    root = tk.Tk()
    root.title(f"{APP_NAME} {APP_VERSION} Installer")
    root.geometry("560x230")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=f"Install {APP_NAME} {APP_VERSION}", font=("Segoe UI", 14, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Choose an installation folder. Existing program files may be updated.").pack(anchor="w", pady=(8, 14))

    install_dir = tk.StringVar(value=str(DEFAULT_INSTALL_DIR))
    row = ttk.Frame(frame)
    row.pack(fill="x")
    ttk.Entry(row, textvariable=install_dir).pack(side="left", fill="x", expand=True)

    def browse() -> None:
        selected = filedialog.askdirectory(initialdir=install_dir.get(), title="Choose installation folder")
        if selected:
            install_dir.set(selected)

    ttk.Button(row, text="Browse...", command=browse).pack(side="left", padx=(8, 0))
    status = tk.StringVar(value="Ready")
    ttk.Label(frame, textvariable=status).pack(anchor="w", pady=(14, 4))
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", side="bottom")

    def install() -> None:
        target = Path(install_dir.get().strip().strip('"')).expanduser()
        if not target:
            messagebox.showerror(APP_NAME, "Please choose an installation folder.", parent=root)
            return
        payload = _payload_path()
        if not payload.is_file():
            messagebox.showerror(APP_NAME, "The installer payload is missing.", parent=root)
            return
        try:
            status.set("Installing...")
            root.update_idletasks()
            with tempfile.TemporaryDirectory(prefix="kulontool-install-") as temporary:
                staging = Path(temporary)
                with zipfile.ZipFile(payload) as archive:
                    _safe_extract(archive, staging)
                _copy_tree(staging, target)
            status.set("Installation complete")
            messagebox.showinfo(APP_NAME, f"Installed to:\n{target}", parent=root)
            root.destroy()
        except Exception as exc:
            status.set("Installation failed")
            messagebox.showerror(APP_NAME, f"Installation failed:\n{exc}", parent=root)

    ttk.Button(buttons, text="Install", command=install).pack(side="right")
    ttk.Button(buttons, text="Cancel", command=root.destroy).pack(side="right", padx=(0, 8))
    root.mainloop()


if __name__ == "__main__":
    main()
