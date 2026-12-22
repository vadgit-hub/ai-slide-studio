"""Run from a fresh clone using Python 3.11+."""

from pathlib import Path
import argparse
import sys
import os
import subprocess
import secrets
import venv
from shutil import which

root = Path(__file__).resolve().parent
os.chdir(root)


def main():
    parser = argparse.ArgumentParser(description="Запуск кабинета преподавателя")
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--setup", action="store_true", help="Только создать локальные настройки")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit("Нужен Python 3.11 или новее.")
    config = root / ".env"
    if not config.exists():
        text = (
            (root / ".env.example")
            .read_text(encoding="utf8")
            .replace("TEACHER_PASSWORD=", "TEACHER_PASSWORD=" + secrets.token_urlsafe(18))
        )
        with open(
            os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8"
        ) as f:
            f.write(text)
    print(
        "Пароль преподавателя хранится в .env рядом со start.py. Не передавайте этот файл.",
        flush=True,
    )
    if args.setup:
        return
    if args.docker:
        if not which("docker"):
            sys.exit("Установите Docker Compose или запустите без --docker.")
        subprocess.run(["docker", "compose", "up", "--build", "-d"], check=True)
        return
    py = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists() or not (root / ".venv" / "pyvenv.cfg").exists():
        try:
            venv.create(str(py.parent.parent), with_pip=True)
        except (subprocess.CalledProcessError, ImportError) as exc:
            raise SystemExit(
                "Не удалось создать окружение. На Ubuntu установите python3-venv и повторите запуск."
            ) from exc
    if subprocess.run(
        [str(py), "-m", "pip", "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode:
        try:
            venv.create(str(py.parent.parent), with_pip=True)
        except (subprocess.CalledProcessError, ImportError) as exc:
            raise SystemExit(
                "Нужен pip. На Ubuntu установите python3-venv, затем повторите запуск."
            ) from exc
    for req in ["requirements.txt", "requirements-dev.txt"] if args.test else ["requirements.txt"]:
        mark = root / ".venv" / (req + ".installed")
        if not mark.exists() or mark.read_bytes() != (root / req).read_bytes():
            subprocess.run(
                [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-r", req],
                check=True,
            )
            mark.write_bytes((root / req).read_bytes())
    command = ["-m", "pytest", "-q"] if args.test else ["start.py", "--serve"]
    raise SystemExit(subprocess.call([str(py), *command]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        from dotenv import load_dotenv
        import uvicorn
        from specialty import PORT

        load_dotenv(root / ".env")
        if len(os.environ.get("TEACHER_PASSWORD", "")) < 12:
            sys.exit("Задайте в .env пароль из 12 или более символов.")
        port = int(os.environ.get("PORT", PORT))
        print(f"Адрес преподавателя http://127.0.0.1:{port}", flush=True)
        uvicorn.run(
            "app:app",
            host=os.getenv("BIND", "127.0.0.1"),
            port=port,
            access_log=False,
            proxy_headers=False,
        )
    else:
        main()
