"""Claude Code status line: model, effort, context, session tokens, 5h, week and spend limits.

Reads the status line JSON from stdin and prints one line. Field reference:
https://code.claude.com/docs/en/statusline
"""

import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
# Hardcoded instead of strftime("%b %a %p"): the system locale is German, which
# would give "Dez" for December, "Mo" for Monday and an empty string for am/pm.
MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]
WEEKDAYS = ["mo", "tu", "we", "th", "fr", "sa", "su"]
SPEND_PERIODS = {"daily": "1d", "weekly": "1w", "monthly": "1m"}


def format_tokens(n):
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{round(n / 1000)}k"
    return f"{n / 1_000_000:.2f}M"


def format_reset(resets_at, with_weekday=False):
    t = datetime.fromtimestamp(resets_at, BERLIN)
    hour = t.hour % 12 or 12
    clock = f"{hour}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"
    if with_weekday:
        return f"{WEEKDAYS[t.weekday()]} {clock}"
    return clock


def time_left(resets_at, now, in_days=False):
    # Rounded down, so the line never promises more time than is left.
    minutes = int(resets_at - now.timestamp()) // 60
    hours = minutes // 60
    if in_days:
        return f"{hours // 24}d {hours % 24}h left"
    return f"{hours}h {minutes % 60}m left"


def session_tokens(transcript_path):
    """Return (new, cached) tokens for the session.

    new = input + cache writes + output; cached = cache reads. The status line
    JSON has no cumulative count, so this sums the transcript.
    """
    usage_by_message = {}
    try:
        with open(transcript_path) as f:
            for line in f:
                record = json.loads(line)
                message = record.get("message")
                if isinstance(message, dict) and message.get("usage"):
                    # One API response appears on several lines with the same id;
                    # keying by id counts it once.
                    usage_by_message[message.get("id")] = message["usage"]
    except (OSError, TypeError):
        return 0, 0

    new = cached = 0
    for usage in usage_by_message.values():
        new += (
            usage.get("input_tokens", 0)
            + usage.get("cache_creation_input_tokens", 0)
            + usage.get("output_tokens", 0)
        )
        cached += usage.get("cache_read_input_tokens", 0)
    return new, cached


def limit_window(label, window, now, weekly=False):
    reset = format_reset(window["resets_at"], with_weekday=weekly)
    left = time_left(window["resets_at"], now, in_days=weekly)
    return f"{label} {round(window['used_percentage'])}% ({reset}, {left})"


def spend_window(spend, now):
    # The gateway sends period a few minutes after used_percentage, so the
    # line needs a label for the time in between.
    label = SPEND_PERIODS.get(spend.get("period"), "spend")
    reset = datetime.fromtimestamp(spend["resets_at"], BERLIN)
    days_left = (reset.date() - now.date()).days
    date = f"{MONTHS[reset.month - 1]} {reset.day}"
    return f"{label} {round(spend['used_percentage'])}% ({date}, {days_left}d left)"


def build_line(data, now=None):
    parts = [data["model"]["display_name"]]

    effort = (data.get("effort") or {}).get("level")
    if effort:
        parts.append(f"{effort}")

    context = (data.get("context_window") or {}).get("used_percentage") or 0
    parts.append(f"ctx {round(context)}%")

    new, cached = session_tokens(data.get("transcript_path"))
    cost = (data.get("cost") or {}).get("total_cost_usd") or 0
    parts.append(
        f"token {format_tokens(new)} {format_tokens(cached)} ({cost:.2f}$)"
    )

    # Subscriptions get five_hour and seven_day, a Claude apps gateway gets
    # spend_limit; each window can also be absent on its own, so show only
    # what is there.
    now = now or datetime.now(BERLIN)
    limits = data.get("rate_limits") or {}
    windows = []
    if limits.get("five_hour"):
        windows.append(limit_window("5h", limits["five_hour"], now))
    if limits.get("seven_day"):
        windows.append(limit_window("1w", limits["seven_day"], now, weekly=True))
    if limits.get("spend_limit"):
        windows.append(spend_window(limits["spend_limit"], now))
    if windows:
        parts.append("limits " + " ".join(windows))

    return " · ".join(parts)


if __name__ == "__main__":
    print(build_line(json.load(sys.stdin)))
