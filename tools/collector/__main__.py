"""CLI сборщика: `python3 -m tools.collector [--once] [--env-file PATH]`."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from tools.collector.service import CollectorConfig, run_collector
from app.config import ConfigError, REPO_ROOT, Settings
from app.logging_setup import configure_logging


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сборщик стакана T-Invest в SQLite")
    parser.add_argument("--once", action="store_true", help="сделать один проход и выйти")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="необязательный .env; на сервере используйте systemd EnvironmentFile",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging()
    env_file = args.env_file
    if env_file is None and (REPO_ROOT / ".env").is_file():
        env_file = REPO_ROOT / ".env"
    try:
        settings = Settings.from_env(env_file=env_file)
        config = CollectorConfig.from_env(env_file=env_file)
    except (ConfigError, ValueError, OSError) as error:
        print(f"collector config error: {error}", file=sys.stderr)
        return 2
    return asyncio.run(run_collector(config=config, settings=settings, once=args.once))


if __name__ == "__main__":
    raise SystemExit(main())
