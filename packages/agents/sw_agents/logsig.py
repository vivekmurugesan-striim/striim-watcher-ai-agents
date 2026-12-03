"""Turns raw ``striim_mon_log_watcher`` rows into stable *signatures*, so a
burst of the same error collapses into one cluster and "have we seen this
before?" is a set lookup.

Two kinds of rows share that table:

* Striim server log lines — ``log_level`` ``ERROR``/``WARN`` and a ``message``
  shaped ``"<thread> <logger>.<method> (<File>.java:<line>)"``. Thread names
  change per occurrence (``RMIWebSocket-3``, ``hz.musing_kowalevski.event-1``),
  so the signature is the logger + method, not the raw text.
* StriimWatcher Smart Alerts — ``log_level`` ``"<AlertType>:<component>"``
  (``Application_Halted:admin.Orders``, ``OJet_MemoryUsageApply:target``) and
  a message carrying live numbers (``Memory Usage 99.62 (>90) %``), so numbers
  are masked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_HEX = re.compile(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{12,}\b", re.IGNORECASE)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_NUMBER = re.compile(r"(?<![A-Za-z_])-?\d+(?:[.,]\d+)*")
_SPACE = re.compile(r"\s+")
#: "<thread> <dotted.logger.method> (" — the logger/method is the stable part.
_JAVA_LOCATION = re.compile(r"^\S+\s+((?:[\w$]+\.)+[\w$<>]+)\s*\(")

#: Generic component names some Smart Alerts carry instead of a real one.
_GENERIC_COMPONENTS = {"", "source", "target", "n/a", "na", "null", "none"}
_NO_APP = {"", "n/a", "na", "null", "none"}
LOG_LEVELS = {"ERROR", "WARN", "WARNING", "SEVERE", "FATAL"}


def mask(text: str) -> str:
    text = _UUID.sub("<id>", text)
    text = _HEX.sub("<hex>", text)
    text = _IP.sub("<ip>", text)
    text = _NUMBER.sub("<n>", text)
    return _SPACE.sub(" ", text).strip()


@dataclass(frozen=True)
class Signature:
    #: ``ERROR``/``WARN`` for log lines, the alert type for Smart Alerts.
    family: str
    #: The normalized message — equal for every occurrence of the "same" event.
    pattern: str
    #: Short human label, e.g. "MonitoringAPI.getStats" or "OJet_MemoryUsageApply".
    label: str
    is_smart_alert: bool
    #: The component a Smart Alert names (``admin.Orders``), if meaningful.
    component: str | None

    @property
    def key(self) -> tuple[str, str]:
        return (self.family, self.pattern)


def signature(log_level: str | None, message: str | None) -> Signature:
    level = (log_level or "").strip()
    first_line = (message or "").strip().splitlines()[0] if (message or "").strip() else ""

    if ":" in level and level.split(":", 1)[0].upper() not in LOG_LEVELS:
        alert_type, component = level.split(":", 1)
        component = component.strip()
        return Signature(
            family=alert_type.strip(),
            pattern=mask(first_line)[:300],
            label=alert_type.strip(),
            is_smart_alert=True,
            component=None if component.lower() in _GENERIC_COMPONENTS else component,
        )

    family = level.upper() or "UNKNOWN"
    location = _JAVA_LOCATION.match(first_line)
    if location:
        dotted = location.group(1)
        parts = dotted.split(".")
        return Signature(
            family=family,
            pattern=dotted,
            label=".".join(parts[-2:]) if len(parts) >= 2 else dotted,
            is_smart_alert=False,
            component=None,
        )
    pattern = mask(first_line)[:300]
    return Signature(
        family=family, pattern=pattern, label=pattern[:80] or family, is_smart_alert=False, component=None
    )


def entity_for(sig: Signature, app_name: str | None, server: str | None) -> tuple[str, str]:
    """Who a log row is *about*: its app if it names one, else the component
    a Smart Alert names, else the server that logged it."""
    app = (app_name or "").strip()
    if app.lower() not in _NO_APP:
        return ("application", app)
    if sig.component:
        kind = "application" if sig.family.lower().startswith("application") else "component"
        return (kind, sig.component)
    if server and server.strip():
        return ("node", server.strip())
    return ("deployment", "unknown")


def title_for(sig: Signature, entity_name: str) -> str:
    # No counts in the title: it's part of a finding's identity, so it must
    # stay the same while the same burst carries on across runs.
    if sig.is_smart_alert:
        label = f"{sig.label} alerts"
    elif sig.family in LOG_LEVELS:
        noun = "errors" if sig.family in {"ERROR", "SEVERE", "FATAL"} else "warnings"
        label = f"{sig.label} {noun}"
    else:
        label = f"{sig.family} log entries: {sig.label}"
    return f"{entity_name}: {label}"[:300]
