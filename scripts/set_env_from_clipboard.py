"""Store one clipboard secret in the project .env without printing it."""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import tkinter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"
ENV_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")


def read_clipboard(*, clear: bool) -> str:
    root = tkinter.Tk()
    root.withdraw()
    try:
        value = root.clipboard_get().strip()
        if clear:
            root.clipboard_clear()
            root.update()
    finally:
        root.destroy()
    if not value:
        raise ValueError("Clipboard is empty.")
    if "\n" in value or "\r" in value:
        raise ValueError("Clipboard must contain exactly one value.")
    return value


def update_env(name: str, value: str) -> None:
    original = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.exists() else ""
    replacement = f"{name}={value}"
    lines = original.splitlines()
    found = False
    updated: list[str] = []
    for line in lines:
        if line.startswith(f"{name}="):
            updated.append(replacement)
            found = True
        else:
            updated.append(line)
    if not found:
        updated.append(replacement)

    payload = "\n".join(updated).rstrip() + "\n"
    fd, temporary_name = tempfile.mkstemp(
        dir=ENV_PATH.parent,
        prefix=".env.",
        suffix=".tmp",
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(temporary_name, ENV_PATH)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--keep-clipboard", action="store_true")
    args = parser.parse_args()

    if not ENV_NAME_PATTERN.fullmatch(args.name):
        raise ValueError("Invalid environment variable name.")
    secret = read_clipboard(clear=not args.keep_clipboard)
    update_env(args.name, secret)
    print(f"Saved {args.name} to .env; clipboard cleared.")


if __name__ == "__main__":
    main()
