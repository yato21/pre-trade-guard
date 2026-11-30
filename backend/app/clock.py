# START_MODULE_CONTRACT
#   PURPOSE: Давать отметку времени UTC в одном формате ISO-8601 для журнала, источников и запросов MCP.
#   SCOPE: Только текущее время. Разбор и арифметика дат — в M-MARKET-SNAPSHOT и M-ACCOUNT-SNAPSHOT.
#   DEPENDS: none
#   LINKS: M-ACTION-JOURNAL, M-MCP-CLIENT, M-MARKET-SNAPSHOT, M-LLM-ORCHESTRATOR, M-INVESTIGATION
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   utc_now_iso - текущее время UTC в ISO-8601 с миллисекундами и суффиксом Z
# END_MODULE_MAP
"""Единая отметка времени.

Формат один на весь процесс: миллисекунды и суффикс Z. Его проверяет цепочка журнала, а схема
контракта принимает такую отметку и в источниках ответа, и в фактах расследования.
"""

from __future__ import annotations

from datetime import datetime, timezone


# START_CONTRACT: utc_now_iso
#   PURPOSE: Отметка времени в UTC в формате ISO-8601 с миллисекундами и суффиксом Z.
#   INPUTS: {}
#   OUTPUTS: { str - отметка времени }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: utc_now_iso
def utc_now_iso() -> str:
    """Отметка времени в UTC: одинаковый вид в любом часовом поясе."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
