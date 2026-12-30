"""Nightly schedule email: user settings, send rules and HTML."""
from __future__ import annotations

import re
from datetime import date
from html import escape

# The send_* settings decide whether an email goes out; the rest shape it.
DEFAULTS: dict = {
    "send_updated": True,
    "send_failed": True,
    "send_skipped": True,
    "send_unknown": False,
    "send_always": False,
    "weekly_heartbeat": True,
    "show_unchanged": True,
    "show_unknown": True,
    "highlight_errors": True,
    "include_errors": True,
    "summary_subject": True,
    "include_commit": True,
    "include_runtime": True,
    "recipients": "",  # blank means SMTP_TO from .env
}
HEARTBEAT_DAYS = 7
LOG_TAIL_LINES = 20

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_ADDRESS_RE = re.compile(r"[^@\s,<>]+@[^@\s,<>]+")


def merge_settings(stored: dict | None) -> dict:
    return {key: (stored or {}).get(key, default) for key, default in DEFAULTS.items()}


def parse_recipients(value: str) -> list[str]:
    addresses = [a.strip() for a in value.split(",") if a.strip()]
    for address in addresses:
        if not _ADDRESS_RE.fullmatch(address):
            raise ValueError(f'"{address}" is not a valid email address')
    return addresses


def clean_log_tail(lines: list[str]) -> list[str]:
    return [_ANSI_RE.sub("", line) for line in lines[-LOG_TAIL_LINES:]]


def _category(r: dict) -> str:
    if r.get("status") in ("failed", "skipped"):
        return r["status"]
    return {True: "updated", False: "unchanged"}.get(r.get("updated"), "unknown")


def send_reason(results: list[dict], settings: dict, last_sent: str | None) -> str | None:
    """'run', 'heartbeat', or None when no email should go out."""
    if settings["send_always"]:
        return "run"
    categories = {_category(r) for r in results}
    # A failed run that had already pulled new code still counts as an update.
    if any(r.get("updated") is True for r in results):
        categories.add("updated")
    if any(settings[f"send_{c}"] for c in categories if c != "unchanged"):
        return "run"
    if settings["weekly_heartbeat"]:
        if not last_sent or (date.today() - date.fromisoformat(last_sent)).days >= HEARTBEAT_DAYS:
            return "heartbeat"
    return None


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def build(results: list[dict], settings: dict, heartbeat: bool = False) -> tuple[str, str]:
    today = date.today().isoformat()
    categories = [_category(r) for r in results]

    subject = f"Deployment Helper — nightly schedule report ({today})"
    if settings["summary_subject"]:
        parts = [
            f"{categories.count(c)} {c}"
            for c in ("failed", "skipped", "updated", "unknown")
            if categories.count(c)
        ]
        subject = f"Deployment Helper: {', '.join(parts) or 'all quiet'} ({today})"
    if heartbeat:
        subject += " — weekly check-in"

    hidden = {
        c for c, shown in (("unchanged", settings["show_unchanged"]), ("unknown", settings["show_unknown"]))
        if not shown
    }
    rows = [r for r in results if _category(r) not in hidden]
    if settings["highlight_errors"]:
        rows.sort(key=lambda r: {"failed": 0, "skipped": 1}.get(_category(r), 2))

    columns = ["App", "Result", "Updated"]
    if settings["include_runtime"]:
        columns.append("Run time")
    if settings["include_commit"]:
        columns.append("Latest change")

    cell = "padding:6px 12px;border:1px solid #ccc;text-align:left;vertical-align:top;"
    labels = {"success": "✅ Success", "failed": "❌ Failed", "skipped": "⏭️ Skipped"}
    body = []
    for r in rows:
        updated = {True: "Yes", False: "No"}.get(r.get("updated"), "Unknown")
        values = [r.get("name", ""), labels.get(r.get("status"), "Unknown"), updated]
        if settings["include_runtime"]:
            values.append(_duration(r.get("seconds")))
        if settings["include_commit"]:
            values.append(r.get("commit", "") if r.get("updated") is True else "")
        colour = ""
        if settings["highlight_errors"]:
            colour = {"failed": "#fde2e2", "skipped": "#fff3cd"}.get(_category(r), "")
        style = f" style='background:{colour};'" if colour else ""
        body.append(
            f"<tr{style}>" + "".join(f"<td style='{cell}'>{escape(str(v))}</td>" for v in values) + "</tr>"
        )

    head = "".join(f"<th style='{cell}background:#f3f3f3;'>{c}</th>" for c in columns)
    html = [
        "<html><body style=\"font-family: -apple-system, Arial, sans-serif; color:#111;\">",
        f"<h2 style='margin-bottom:4px;'>Nightly deploy schedule report</h2><p style='color:#555;'>{today}</p>",
    ]
    if body:
        html.append(
            f"<table style='border-collapse:collapse;font-size:14px;'><thead><tr>{head}</tr></thead>"
            f"<tbody>{''.join(body)}</tbody></table>"
        )
    if len(results) > len(rows):
        html.append(f"<p style='color:#555;'>{len(results) - len(rows)} app(s) not listed, per your email settings.</p>")
    if settings["include_errors"]:
        for r in results:
            if _category(r) == "failed" and r.get("log_tail"):
                html.append(
                    f"<h3>{escape(r.get('name', ''))} — last log lines</h3>"
                    "<pre style='background:#f6f6f6;padding:10px;font-size:12px;white-space:pre-wrap;'>"
                    f"{escape(chr(10).join(r['log_tail']))}</pre>"
                )
    html.append("</body></html>")
    return subject, "\n".join(html)
