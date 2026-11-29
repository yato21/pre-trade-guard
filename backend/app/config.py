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
#   JournalSettings - настройки журнала без зависимости от токена
#   journal_settings_from_env - разобрать настройки журнала из окружения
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
# Предел справочных вызовов по секторам живёт в настройках проверки: Thresholds.sector_lookup_limit
# (переменная CHECKS_SECTOR_LOOKUP_LIMIT). Дублировать его здесь не нужно: один порог — один владелец.
DEFAULT_CA_BUNDLE = REPO_ROOT / "certs" / "ca-bundle.pem"

# Бюджет сервиса инструментов живёт рядом с клиентом MCP: значения по умолчанию — там же,
# в config их только читаем, чтобы не было двух источников истины.
from app.mcp.budget import (  # noqa: E402  (импорт после констант осознанный: без цикла)
    DEFAULT_INSTRUMENTS_PER_MINUTE,
    DEFAULT_SEARCH_PER_MINUTE,
)


def _positive_int(source: Mapping[str, str], name: str, default: int) -> int:
    """Прочитать целое положительное значение из окружения или вернуть значение по умолчанию."""
    raw = (source.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ConfigError(f"{name} должен быть целым числом, получено {raw!r}") from error
    if value < 1:
        raise ConfigError(f"{name} должен быть больше нуля, получено {value}")
    return value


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


# START_CONTRACT: journal_settings_from_env
#   PURPOSE: Собрать настройки журнала из окружения, не требуя токен песочницы: журнал пишется
#     и тогда, когда проверка ещё не может обратиться к MCP.
#   INPUTS: { env: Mapping | None - окружение, env_file: Path | None - файл .env }
#   OUTPUTS: { JournalSettings - путь, включённость, предел размера и число файлов }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: journal_settings_from_env
def journal_settings_from_env(
    env: Mapping[str, str] | None = None, env_file: Path | None = None
) -> JournalSettings:
    """Настройки журнала: читаются без токена и не мешают проверке при ошибке."""
    source: Mapping[str, str] = os.environ if env is None else env
    if env_file is not None:
        merged = load_env_file(env_file)
        merged.update(source)
        source = merged
    flag = (source.get("JOURNAL_DISABLED") or "").strip().lower()
    raw_path = (source.get("JOURNAL_PATH") or "").strip()
    raw_max = (source.get("JOURNAL_MAX_BYTES") or "").strip()
    raw_keep = (source.get("JOURNAL_KEEP_FILES") or "").strip()
    try:
        max_bytes = int(raw_max) if raw_max else DEFAULT_JOURNAL_MAX_BYTES
        keep_files = int(raw_keep) if raw_keep else DEFAULT_JOURNAL_KEEP_FILES
    except ValueError as error:
        raise ConfigError("JOURNAL_MAX_BYTES и JOURNAL_KEEP_FILES должны быть числами") from error
    export_flag = (source.get("JOURNAL_EXPORT_ENABLED") or "").strip().lower()
    return JournalSettings(
        path=Path(raw_path).expanduser() if raw_path else DEFAULT_JOURNAL_PATH,
        enabled=flag not in {"1", "true", "yes", "on"},
        export_enabled=export_flag in {"1", "true", "yes", "on"},
        max_bytes=max_bytes,
        keep_files=keep_files,
    )


@dataclass(frozen=True)
class JournalSettings:
    """Настройки журнала: они не зависят от токена песочницы и читаются отдельно."""

    path: Path = DEFAULT_JOURNAL_PATH
    enabled: bool = True
    export_enabled: bool = False
    max_bytes: int = DEFAULT_JOURNAL_MAX_BYTES
    keep_files: int = DEFAULT_JOURNAL_KEEP_FILES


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
    journal_export_enabled: bool = False
    # Бюджет сервиса инструментов: см. app/mcp/budget.py и ADR-0030.
    instruments_per_minute: int = DEFAULT_INSTRUMENTS_PER_MINUTE
    instruments_search_per_minute: int = DEFAULT_SEARCH_PER_MINUTE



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

        journal = journal_settings_from_env(source)
        per_minute = _positive_int(source, "TINVEST_INSTRUMENTS_PER_MINUTE", DEFAULT_INSTRUMENTS_PER_MINUTE)
        search_per_minute = _positive_int(
            source, "TINVEST_INSTRUMENTS_SEARCH_PER_MINUTE", DEFAULT_SEARCH_PER_MINUTE
        )
        if search_per_minute > per_minute:
            raise ConfigError(
                "TINVEST_INSTRUMENTS_SEARCH_PER_MINUTE не может быть больше TINVEST_INSTRUMENTS_PER_MINUTE: "
                "поиск бумаги не должен занимать бюджет проверки целиком"
            )
        return cls(
            token=token,
            base_url=(source.get("TINVEST_MCP_URL") or DEFAULT_SANDBOX_URL).strip(),
            ca_bundle=Path(source.get("TINVEST_CA_BUNDLE") or DEFAULT_CA_BUNDLE).expanduser(),
            timeout_seconds=timeout,
            cors_origins=parse_cors_origins(source.get("CORS_ORIGINS")),
            journal_path=journal.path,
            journal_enabled=journal.enabled,
            journal_max_bytes=journal.max_bytes,
            journal_keep_files=journal.keep_files,
            journal_export_enabled=journal.export_enabled,
            instruments_per_minute=per_minute,
            instruments_search_per_minute=search_per_minute,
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
