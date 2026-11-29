"""High-signal Telegram notification helper (dry-run when credentials are unset)."""

import json
import os
from typing import Any
import urllib.request


def format_recommendation_alert(rec: dict[str, Any]) -> str:
    """Format a concise, high-signal alert message for a recommendation."""
    exp_ret = rec.get("expected_return")
    ret_range = rec.get("expected_return_range")
    if exp_ret is not None and ret_range is not None:
        low_ret, high_ret = ret_range
        ret_line = (
            f"Expected Return: {exp_ret*100:.1f}% "
            f"(Range: {low_ret*100:.1f}% to {high_ret*100:.1f}%)\n"
        )
    else:
        ret_line = "Expected Return: N/A (No promoted ML model)\n"
    return (
        f"[{rec['category']}] {rec['symbol']} ({rec.get('sector') or 'NSE'})\n"
        f"Price: INR {rec['reference_price']} ({rec['reference_date']})\n"
        f"Horizon: {rec['horizon_days']}d | Score: {rec['composite_score']}/100\n"
        f"{ret_line}"
        f"Confidence: {rec['confidence_level']} | Model: {rec['model_version']}"
    )


def send_telegram_alert(
    message: str,
    bot_token: str | None = None,
    chat_id: str | None = None,
) -> dict[str, Any]:
    """Send a Telegram message if configured; otherwise return dry_run status."""
    token = (bot_token or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    target_chat = (chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()

    if not token or not target_chat:
        return {"sent": False, "mode": "dry_run", "message": message}

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": target_chat, "text": message}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {"sent": bool(data.get("ok")), "mode": "telegram", "response": data}
