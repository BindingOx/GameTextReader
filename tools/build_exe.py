"""Build GameTextReader.exe from the local source tree."""
import os
import shutil
import sys

from PyInstaller.__main__ import run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build():
    os.chdir(ROOT)
    for path in ("build", "dist"):
        target = os.path.join(ROOT, path)
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
    args = [
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name", "GameTextReader",
        "--icon", os.path.join("Assets", "icon.ico"),
        "--splash", os.path.join("Assets", "splash.png"),
        "--add-data", "Assets;Assets",
        "--collect-all", "rapidocr",
        "--collect-all", "argostranslate",
        "--collect-all", "piper",
        "--collect-all", "espeakng_loader",
        "--collect-all", "tkinterdnd2",
        "--collect-all", "winsdk",
        "--hidden-import", "win32com.client",
        "--hidden-import", "pyttsx3.drivers",
        "--hidden-import", "pyttsx3.drivers.sapi5",
        "--hidden-import", "kokoro_onnx",
        "--hidden-import", "pedalboard",
        "--hidden-import", "phonemizer",
        "--hidden-import", "onnxruntime",
        "--hidden-import", "torch",
        "main.py",
    ]
    run(args)


if __name__ == "__main__":
    build()
