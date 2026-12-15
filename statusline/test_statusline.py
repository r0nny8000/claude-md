import json
from datetime import datetime
from zoneinfo import ZoneInfo

from statusline import build_line, format_reset, format_tokens, session_tokens, spend_window, time_left

BERLIN = ZoneInfo("Europe/Berlin")


def epoch(*args):
    return int(datetime(*args, tzinfo=BERLIN).timestamp())


def write_transcript(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n")


def assistant(msg_id, input=0, cache_write=0, cache_read=0, output=0):
    return {
        "type": "assistant",
        "message": {
            "id": msg_id,
            "usage": {
                "input_tokens": input,
                "cache_creation_input_tokens": cache_write,
                "cache_read_input_tokens": cache_read,
                "output_tokens": output,
            },
        },
    }


def full_input(transcript_path):
    return {
        "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
        "effort": {"level": "high"},
        "context_window": {"used_percentage": 8.4},
        "cost": {"total_cost_usd": 4.1234},
        "transcript_path": str(transcript_path),
        "rate_limits": {
            "five_hour": {"used_percentage": 12.3, "resets_at": epoch(2026, 11, 19, 3, 59)},
            "seven_day": {"used_percentage": 3.1, "resets_at": epoch(2026, 11, 25, 5, 59)},
        },
    }


# 3h 12m before the five_hour reset in full_input
NOV_NOW = datetime(2026, 11, 19, 0, 47, tzinfo=BERLIN)


def test_time_left_in_hours():
    assert time_left(epoch(2026, 11, 19, 3, 59), NOV_NOW) == "3h 12m left"
    assert time_left(epoch(2026, 11, 19, 0, 59), NOV_NOW) == "0h 12m left"


def test_time_left_in_days():
    assert time_left(epoch(2026, 11, 25, 5, 59), NOV_NOW, in_days=True) == "6d 5h left"
    assert time_left(epoch(2026, 11, 19, 4, 47), NOV_NOW, in_days=True) == "0d 4h left"


def test_time_left_rounds_down():
    now = datetime(2026, 11, 19, 0, 46, 10, tzinfo=BERLIN)
    # 3h 12m 50s left
    assert time_left(epoch(2026, 11, 19, 3, 59), now) == "3h 12m left"


def test_format_tokens():
    assert format_tokens(0) == "0"
    assert format_tokens(950) == "950"
    assert format_tokens(85_350) == "85k"
    assert format_tokens(1_189_278) == "1.19M"


def test_format_reset_time_only():
    assert format_reset(epoch(2026, 11, 19, 3, 59)) == "3:59am"


def test_format_reset_time_only_even_on_another_day():
    assert format_reset(epoch(2026, 11, 20, 15, 5)) == "3:05pm"


def test_format_reset_with_weekday():
    assert format_reset(epoch(2026, 11, 19, 3, 59), with_weekday=True) == "th 3:59am"
    assert format_reset(epoch(2026, 11, 23, 15, 0), with_weekday=True) == "mo 3:00pm"


def test_format_reset_midnight_and_noon():
    assert format_reset(epoch(2026, 11, 19, 0, 30)) == "12:30am"
    assert format_reset(epoch(2026, 11, 19, 12, 0)) == "12:00pm"


def test_format_reset_uses_berlin_regardless_of_input_tz():
    # 02:59 UTC is 03:59 in Berlin (CET, UTC+1)
    utc_epoch = int(datetime(2026, 11, 19, 2, 59, tzinfo=ZoneInfo("UTC")).timestamp())
    assert format_reset(utc_epoch) == "3:59am"


def test_session_tokens_counts_each_message_once(tmp_path):
    transcript = tmp_path / "t.jsonl"
    # Claude Code writes one API response as several lines with the same message id
    write_transcript(transcript, [
        {"type": "user", "message": {"role": "user", "content": "hi"}},
        assistant("msg_1", input=10, cache_write=1000, cache_read=5000, output=200),
        assistant("msg_1", input=10, cache_write=1000, cache_read=5000, output=200),
        assistant("msg_2", input=5, cache_write=0, cache_read=7000, output=100),
    ])
    assert session_tokens(str(transcript)) == (10 + 1000 + 200 + 5 + 100, 12000)


def test_session_tokens_missing_file():
    assert session_tokens("/nonexistent/t.jsonl") == (0, 0)


def test_build_line_normal(tmp_path):
    transcript = tmp_path / "t.jsonl"
    write_transcript(transcript, [
        assistant("msg_1", input=54, cache_write=69_326, cache_read=1_189_278, output=15_970),
    ])
    assert build_line(full_input(transcript), now=NOV_NOW) == (
        "Opus 5.5 · high · ctx 8% · token 85k 1.19M (4.12$)"
        " · limits 5h 12% (3:59am, 3h 12m left) 1w 3% (we 5:59am, 6d 5h left)"
    )


def test_build_line_before_first_response(tmp_path):
    data = {
        "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
        "effort": {"level": "high"},
        "context_window": {"used_percentage": None},
        "cost": {"total_cost_usd": 0},
        "transcript_path": str(tmp_path / "missing.jsonl"),
    }
    assert build_line(data) == (
        "Opus 5.5 · high · ctx 0% · token 0 0 (0.00$)"
    )


def test_build_line_without_effort(tmp_path):
    data = full_input(tmp_path / "missing.jsonl")
    data["model"]["display_name"] = "Haiku 5.5"
    del data["effort"]
    assert build_line(data).startswith("Haiku 5.5 · ctx 8% · token ")


def test_build_line_one_limit_window_missing(tmp_path):
    data = full_input(tmp_path / "missing.jsonl")
    del data["rate_limits"]["five_hour"]
    assert build_line(data, now=NOV_NOW).endswith(
        "· token 0 0 (4.12$) · limits 1w 3% (we 5:59am, 6d 5h left)"
    )


def spend(**fields):
    return {"used_percentage": 50, "resets_at": epoch(2027, 1, 1, 1, 0), **fields}


NOW = datetime(2026, 12, 15, 23, 8, tzinfo=BERLIN)


def test_build_line_spend_limit_only(tmp_path):
    # What a Claude apps gateway sends: no five_hour or seven_day window
    data = full_input(tmp_path / "missing.jsonl")
    data["rate_limits"] = {
        "spend_limit": spend(used_usd=50.32, limit_usd=100, period="monthly"),
    }
    assert build_line(data, now=NOW).endswith(
        "· token 0 0 (4.12$) · limits 1m 50% (Jan 1, 17d left)"
    )


def test_spend_label_per_period():
    assert spend_window(spend(period="daily"), NOW).startswith("1d ")
    assert spend_window(spend(period="weekly"), NOW).startswith("1w ")
    assert spend_window(spend(period="monthly"), NOW).startswith("1m ")


def test_spend_before_period_arrives():
    assert spend_window(spend(), NOW) == "spend 50% (Jan 1, 17d left)"


def test_spend_on_reset_day_and_over_limit():
    now = datetime(2027, 1, 1, 0, 30, tzinfo=BERLIN)
    assert spend_window(spend(used_percentage=103.6, period="monthly"), now) == (
        "1m 104% (Jan 1, 0d left)"
    )
