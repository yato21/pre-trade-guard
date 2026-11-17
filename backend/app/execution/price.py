# START_MODULE_CONTRACT
#   PURPOSE: Проверить цену лимитной заявки до расчёта карточки и до отправки в песочницу.
#   SCOPE: Положительность, кратность тику и коридор limitUp/limitDown. Формулы исполнения — в M-WALK-THE-BOOK.
#   DEPENDS: none
#   LINKS: M-PRICE-VALIDATION, V-M-PRICE-VALIDATION
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   PriceError - цена не прошла проверку; преобразуется в PRICE_OUT_OF_BOUNDS на границе API
#   validate_limit_price - проверить цену против тика и коридора стакана
# END_MODULE_MAP
"""Проверка цены лимитной заявки.

Функция чистая: на вход только цена, тик и границы. Одна проверка используется и /check, и /orders,
чтобы карточка не показывала цифры для заявки, которую отправка заведомо отклонит.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from app.service.errors import PriceOutOfBounds


class PriceError(PriceOutOfBounds):
    """Цена не положительна, не кратна тику или вышла за коридор."""


def _decimal(value: Decimal | str | int) -> Decimal:
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise PriceError(f"Цена должна быть числом, получено {value!r}") from error


def validate_limit_price(
    price: Decimal | str | int,
    *,
    tick_size: Decimal | str | int | None,
    limit_up: Decimal | str | int | None,
    limit_down: Decimal | str | int | None,
) -> Decimal:
    """Вернуть нормализованную цену или бросить PriceOutOfBounds.

    Нулевой/отрицательный тик или отсутствие границ означают, что соответствующий контроль
    недоступен: проверка не выдумывает ограничение, но положительность цены обязательна всегда.
    """
    value = _decimal(price)
    if not value.is_finite() or value <= 0:
        raise PriceError("Цена лимита должна быть положительной.")

    tick = _decimal(tick_size) if tick_size not in (None, "") else None
    if tick is not None and tick > 0:
        if value % tick != 0:
            raise PriceError(f"Цена {value} не кратна шагу цены {tick}.")

    up = _decimal(limit_up) if limit_up not in (None, "") else None
    down = _decimal(limit_down) if limit_down not in (None, "") else None
    if up is not None and value > up:
        raise PriceError(f"Цена {value} выше верхней границы коридора {up}.")
    if down is not None and value < down:
        raise PriceError(f"Цена {value} ниже нижней границы коридора {down}.")
    return value
