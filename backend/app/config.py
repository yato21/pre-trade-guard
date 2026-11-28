# START_MODULE_CONTRACT
#   PURPOSE: Настройки процесса — токен песочницы, адрес MCP, бандл сертификатов, таймауты.
#   SCOPE: Только чтение окружения и значения по умолчанию. Сеть и файлы не трогает.
#   DEPENDS: none
#   LINKS: M-CHECK-API, M-MCP-CLIENT, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Settings - неизменяемый набор настроек процесса
#   Settings.from_env - собрать настройки из окружения, при желании дочитав файл .env
#   load_env_file - прочитать KEY=VALUE из файла, не перекрывая уже заданное окружение
#   Settings.require_ca_bundle - проверить бандл сертификатов
#   ConfigError - отсутствие или порча обязательной настройки
#   DEFAULT_SANDBOX_URL - адрес MCP песочницы
#   DEFAULT_TIMEOUT_SECONDS - таймаут одного вызова MCP
#   DEFAULT_CORS_ORIGINS - пустой список разрешённых origin: CORS выключен
#   parse_cors_origins - разобрать список origin из окружения
#   DEFAULT_JOURNAL_PATH - файл журнала действий по умолчанию
#   DEFAULT_JOURNAL_MAX_BYTES - предел размера файла журнала
#   DEFAULT_JOURNAL_KEEP_FILES - сколько старых файлов журнала хранить
#   REPO_ROOT - корень репозитория
#   BACKEND_ROOT - каталог backend внутри репозитория
#   DEFAULT_CA_BUNDLE - путь к бандлу сертификатов в репозитории
# END_MODULE_MAP
"""Настройки процесса.

Секреты приходят только из окружения: `SANDBOX_TOKEN` обязателен, в git и в логи не попадает.
Инструменты командной строки дочитывают `.env` сами, чтобы не требовать `set -a` в каждой сессии.
Таймаут и адрес MCP переопределяются переменными, чтобы замеры можно было повторить.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

DEFAULT_SANDBOX_URL = "https://sandbox-invest-public-api.tbank.ru/mcp"
DEFAULT_TIMEOUT_SECONDS = 20.0
# Пустой список означает «CORS выключен»: по умолчанию чужие origin не разрешены.
DEFAULT_CORS_ORIGINS: tuple[str, ...] = ()

# backend/app/config.py -> backend/app -> backend -> корень репозитория
# Корень репозитория: по умолчанию вычисляется от файла; для не-editable установки
# задаётся TINVEST_REPO_ROOT, иначе пути к certs/ и contract/ уедут в site-packages.
REPO_ROOT = Path(os.environ.get("TINVEST_REPO_ROOT") or Path(__file__).resolve().parents[2]).resolve()
BACKEND_ROOT = REPO_ROOT / "backend"
# Журнал действий: файл, предел размера и сколько старых файлов хранить.
DEFAULT_JOURNAL_PATH = REPO_ROOT / "backend" / "artifacts" / "journal.jsonl"
DEFAULT_JOURNAL_MAX_BYTES = 5_000_000
DEFAULT_JOURNAL_KEEP_FILES = 5
DEFAULT_CA_BUNDLE = REPO_ROOT / "certs" / "ca-bundle.pem"


class ConfigError(RuntimeError):
    """Обязательная настройка отсутствует или задана неверно."""


# START_CONTRACT: load_env_file
#   PURPOSE: Прочитать KEY=VALUE из файла .env, не перекрывая уже экспортированные переменные.
#   INPUTS: { path: Path - путь к файлу .env }
#   OUTPUTS: { dict[str, str] - переменные файла без перекрытия окружения }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: load_env_file
def load_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            values[key] = value
    return values


# START_CONTRACT: Settings
#   PURPOSE: Неизменяемый снимок настроек; токен не печатается в repr и в логах.
#   INPUTS: { token: str - токен песочницы, base_url: str - адрес MCP, ca_bundle: Path - бандл TLS,
#             timeout_seconds: float - таймаут одного вызова MCP }
#   OUTPUTS: { Settings - настройки процесса }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: Settings
# START_CONTRACT: parse_cors_origins
#   PURPOSE: Разобрать список разрешённых origin из строки окружения.
#   INPUTS: { value: str | None - значение переменной, origin через запятую }
#   OUTPUTS: { tuple[str, ...] - origin; пустой список означает «CORS выключен» }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_cors_origins
def parse_cors_origins(value: str | None) -> tuple[str, ...]:
    """Origin через запятую; пустое значение даёт пустой список."""
    return tuple(origin.strip() for origin in (value or "").split(",") if origin.strip())


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    base_url: str = DEFAULT_SANDBOX_URL
    ca_bundle: Path = DEFAULT_CA_BUNDLE
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    journal_path: Path = DEFAULT_JOURNAL_PATH
    journal_enabled: bool = True
    journal_max_bytes: int = DEFAULT_JOURNAL_MAX_BYTES
    journal_keep_files: int = DEFAULT_JOURNAL_KEEP_FILES

    # START_CONTRACT: Settings.from_env
    #   PURPOSE: Собрать настройки из окружения, не подставляя молча пустой токен.
    #   INPUTS: { env: Mapping[str, str] | None - окружение, по умолчанию os.environ,
    #             env_file: Path | None - файл .env, значения из него не перекрывают окружение }
    #   OUTPUTS: { Settings - настройки процесса }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: Settings.from_env
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, env_file: Path | None = None) -> "Settings":
        source: Mapping[str, str] = os.environ if env is None else env
        if env_file is not None:
            merged = load_env_file(env_file)
            merged.update(source)
            source = merged
        token = (source.get("SANDBOX_TOKEN") or "").strip()
        if not token:
            raise ConfigError(
                "SANDBOX_TOKEN не задан. Экспортируйте токен песочницы: "
                "set -a && . ./.env && set +a (см. .env.example)"
            )

        raw_timeout = (source.get("TINVEST_MCP_TIMEOUT") or "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_SECONDS
        except ValueError as error:
            raise ConfigError(f"TINVEST_MCP_TIMEOUT должен быть числом, получено {raw_timeout!r}") from error

        journal_flag = (source.get("JOURNAL_DISABLED") or "").strip().lower()
        journal_path = (source.get("JOURNAL_PATH") or "").strip()
        raw_max_bytes = (source.get("JOURNAL_MAX_BYTES") or "").strip()
        raw_keep_files = (source.get("JOURNAL_KEEP_FILES") or "").strip()
        try:
            max_bytes = int(raw_max_bytes) if raw_max_bytes else DEFAULT_JOURNAL_MAX_BYTES
            keep_files = int(raw_keep_files) if raw_keep_files else DEFAULT_JOURNAL_KEEP_FILES
        except ValueError as error:
            raise ConfigError("JOURNAL_MAX_BYTES и JOURNAL_KEEP_FILES должны быть числами") from error
        return cls(
            token=token,
            base_url=(source.get("TINVEST_MCP_URL") or DEFAULT_SANDBOX_URL).strip(),
            ca_bundle=Path(source.get("TINVEST_CA_BUNDLE") or DEFAULT_CA_BUNDLE).expanduser(),
            timeout_seconds=timeout,
            cors_origins=parse_cors_origins(source.get("CORS_ORIGINS")),
            journal_path=Path(journal_path).expanduser() if journal_path else DEFAULT_JOURNAL_PATH,
            journal_enabled=journal_flag not in {"1", "true", "yes", "on"},
            journal_max_bytes=max_bytes,
            journal_keep_files=keep_files,
        )

    # START_CONTRACT: Settings.require_ca_bundle
    #   PURPOSE: Проверить бандл сертификатов до первого сетевого вызова.
    #   INPUTS: {}
    #   OUTPUTS: { Path - путь к существующему бандлу }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: Settings.require_ca_bundle
    def require_ca_bundle(self) -> Path:
        if not self.ca_bundle.is_file():
            raise ConfigError(
                f"Бандл сертификатов не найден: {self.ca_bundle}. Соберите certs/ca-bundle.pem"
            )
        return self.ca_bundle
