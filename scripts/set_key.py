"""Save a provider key in the local .env without showing it in shell history."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["orca", "vultr"], default="orca")
    args = parser.parse_args()
    name = {"orca": "ORCAROUTER_API_KEY", "vultr": "VULTR_INFERENCE_API_KEY"}[args.provider]
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        sys.exit("Сначала выполните python start.py --setup.")
    if not sys.stdin.isatty():
        sys.exit("Используйте интерактивный терминал.")
    secret = getpass(f"{name} (ввод скрыт) ").strip()
    if len(secret) < 8 or not secret.isascii() or any(c in secret for c in " \t\r\n$'\"#\\"):
        sys.exit("Проверьте ключ. Настройки не изменены.")
    lines = path.read_text(encoding="utf-8").splitlines()
    output = [s for s in lines if s.partition("=")[0].strip() != name]
    with NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, prefix=".env."
    ) as f:
        f.write("\n".join([*output, f"{name}={secret}"]) + "\n")
    os.replace(f.name, path)
    print("Ключ сохранён локально. Перезапустите приложение.")


if __name__ == "__main__":
    main()
