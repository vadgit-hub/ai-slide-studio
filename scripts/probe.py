"""Run all three agents on the synthetic example. Never read a teacher's library."""

import argparse
from pathlib import Path
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description="Сквозная проверка с примером из examples")
    parser.add_argument("--provider", choices=["local", "orca", "vultr"], default="local")
    parser.add_argument(
        "--send-example", action="store_true", help="Разрешить отправку учебного примера в API"
    )
    args = parser.parse_args()
    if args.provider != "local" and not args.send_example:
        parser.error(
            "Для внешнего API укажите --send-example. Будет отправлен только учебный пример."
        )
    try:
        from dotenv import load_dotenv
        import agents
        import specialty as sp
    except ImportError:
        sys.exit("Запустите через Python из .venv после установки зависимостей.")
    load_dotenv(ROOT / ".env")
    if args.provider != "local":
        env, _, model = agents.PROVIDERS[args.provider]
        if not os.environ.get(env, "").strip():
            sys.exit(f"Добавьте {env} в локальный .env.")
        print("Выбрана модель", model, flush=True)
    job = agents.Request(
        title="Помогают ли подсказки ИИ учиться?",
        notes=(ROOT / "examples/example.txt").read_text(encoding="utf-8"),
        engine=args.provider,
        consent=args.send_example,
    )
    try:
        work = agents.generate(job)
        files = sp.export(job, sp.Result.model_validate(work["result"]), work["facts"])
    except ValueError as exc:
        sys.exit(str(exc)[:400])
    print(
        f"Проверка пройдена. Элементов {len(work['result']['items'])}. Этапов {len(work['trace'])}."
    )
    for filename, content in files.items():
        print(filename, len(content), "байт")


if __name__ == "__main__":
    main()
