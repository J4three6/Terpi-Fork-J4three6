import os
from pathlib import Path
import subprocess
import tkinter
from tkinter import messagebox

launcher = Path(__file__).resolve().parent / "Iniciar Terpi.cmd"
try:
    subprocess.run(
        [str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"),
         "/d", "/c", "call", str(launcher)],
        cwd=launcher.parent,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
except (OSError, subprocess.CalledProcessError):
    window = tkinter.Tk()
    window.withdraw()
    messagebox.showerror(
        "Terpi",
        "No se pudo abrir Terpi. Ejecuta Iniciar Terpi.cmd para ver el error.",
        parent=window,
    )
    window.destroy()
