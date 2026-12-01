"""Recording-clock evidence and relative-video to wall-clock conversion."""
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from src.event_parser import DIGITS, chinese_number

NUMBER = r"[0-9零〇一二两三四五六七八九十]+"
DATE = re.compile(rf"(?P<year>[0-9零〇一二三四五六七八九]{{4}})\s*(?:年|[-/])\s*"
                  rf"(?P<month>{NUMBER})\s*(?:月|[-/])\s*(?P<day>{NUMBER})(?:日|号)?")
CLOCK = re.compile(rf"(?P<period>上午|下午|晚上|中午|凌晨|早上)?\s*"
                   rf"(?P<hour>{NUMBER})\s*(?:点|时|:|：)\s*"
                   rf"(?:(?P<half>半)|(?P<minute>{NUMBER})\s*(?:分)?"
                   rf"(?:\s*(?::|：)?\s*(?P<second>{NUMBER})\s*秒)?)?(?:整)?")
COLON_CLOCK = re.compile(r"(?P<period>上午|下午|晚上|中午|凌晨|早上)?(?<!\d)(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?(?!\d)")
TIME_TAGS = {"creation_time", "com.apple.quicktime.creationdate", "recording_time", "date", "datetime"}
PRECISION_SECONDS = {"second": 1, "minute": 60, "hour": 3600}
DEFAULT_OPENING_YEARS = (2026, 2027)
OPENING_YEAR_OUT_OF_RANGE = "opening_spoken_year_out_of_range"


def integer(text):
    if all(c in DIGITS or c.isdigit() for c in text):
        return int("".join(str(DIGITS[c]) if c in DIGITS else c for c in text))
    return int(chinese_number(text))


def opening_candidates(segments, config, timezone):
    # Use word times: one Whisper segment can span most of the video.
    limit = config.get("opening_seconds", 30)
    allowed_years = config.get("opening_allowed_years", DEFAULT_OPENING_YEARS)
    blocks = []
    for segment in segments:
        if segment.get("words"):
            tokens = [{"text": w["word"], **w} for w in segment["words"] if w["start"] < limit]
        elif segment["start"] < limit:
            tokens = [{**segment, "probability": None}]
        else:
            tokens = []
        for token in tokens:
            # An opening date and clock can straddle a pause or ASR segment boundary.
            if blocks:
                blocks[-1].append(token)
            else:
                blocks.append([token])
    result = []
    for block in blocks:
        text, positions = "", []
        for token in block:
            begin = len(text)
            text += token["text"].strip()
            positions.append((begin, len(text), token))
        dates = list(DATE.finditer(text))
        clocks = list(COLON_CLOCK.finditer(text)) or list(CLOCK.finditer(text))
        # ponytail: explicit calendar dates only; no server-date inference for "today".
        matches = [(d, next((c for c in clocks if c.start() >= d.end()), None)) for d in dates]
        if not dates:
            matches = [(None, c) for c in clocks]
        for day_match, clock_match in matches:
            first = day_match or clock_match
            last = clock_match or day_match
            involved = [t for a, b, t in positions if b > first.start() and a < last.end()]
            candidate = dict(source="opening_speech", raw_text=text[first.start():last.end()],
                             datetime=None, date=None, time=None, precision="date", error=None,
                             video_offset_seconds=involved[0]["start"],
                             asr_min_probability=min((t["probability"] for t in involved
                                                      if t.get("probability") is not None), default=None))
            try:
                if day_match and integer(day_match["year"]) not in allowed_years:
                    raise ValueError(OPENING_YEAR_OUT_OF_RANGE)
                calendar = date(*(integer(day_match[k]) for k in ("year", "month", "day"))) if day_match else None
                candidate["date"] = calendar.isoformat() if calendar else None
                if clock_match:
                    groups = clock_match.groupdict()
                    hour = integer(groups["hour"])
                    minute = 30 if groups.get("half") else integer(groups["minute"]) if groups.get("minute") else 0
                    second = integer(groups["second"]) if groups.get("second") else 0
                    period = groups.get("period")
                    if period:
                        if not 1 <= hour <= 12:
                            raise ValueError("Invalid 12-hour clock")
                        if period in ("下午", "晚上", "中午"):
                            hour = hour % 12 + 12
                        elif hour == 12:
                            hour = 0
                    # datetime validates 24-hour values even when a date is absent.
                    clock = datetime(2000, 1, 1, hour, minute, second).time()
                    candidate.update(time=clock.isoformat(), precision=("second" if groups.get("second")
                                     else "minute" if groups.get("minute") or groups.get("half") else "hour"))
                    offset = next(t["start"] for a, b, t in positions if b > clock_match.start())
                    reference = config.get("spoken_time_reference", "utterance")
                    if reference not in ("utterance", "video_start"):
                        raise ValueError("spoken_time_reference must be utterance or video_start")
                    candidate.update(video_offset_seconds=offset if reference == "utterance" else 0,
                                     anchor_method=reference)
                    if calendar:
                        candidate["datetime"] = datetime.combine(calendar, clock, timezone).isoformat()
                candidate["precision"] = candidate["precision"] if clock_match else "date"
            except (ValueError, KeyError) as exc:
                candidate["error"] = str(exc)
            result.append(candidate)
    return result


def resolve_time_origin(meta, segments, config=None):
    config = config or {}
    timezone = ZoneInfo(config.get("timezone", "Asia/Shanghai"))
    if config.get("spoken_time_reference", "utterance") not in ("utterance", "video_start"):
        raise ValueError("spoken_time_reference must be utterance or video_start")
    if config.get("opening_seconds", 30) <= 0 or config.get("conflict_tolerance_seconds", 5) < 0:
        raise ValueError("Require opening_seconds > 0 and conflict_tolerance_seconds >= 0")
    candidates = opening_candidates(segments, config, timezone)
    tags = meta.get("time_tags", {})
    scopes = [("format", tags.get("format", {}))]
    scopes += [(f"stream:{s['index']}", s.get("tags", {})) for s in tags.get("streams", [])]
    for scope, values in scopes:
        for key, raw in values.items():
            if key.lower() not in TIME_TAGS:
                continue
            candidate = dict(source="video_metadata", tag=key, scope=scope, raw_text=raw,
                             datetime=None, date=None, time=None, precision="date", error=None,
                             video_offset_seconds=0, anchor_method="video_start")
            try:
                value = raw.strip().replace("Z", "+00:00")
                if re.match(r"^\d{4}:\d{2}:\d{2} ", value):
                    value = value[:10].replace(":", "-") + value[10:]
                stamp = datetime.fromisoformat(value)
                if stamp.date() in (date(1904, 1, 1), date(1970, 1, 1)):
                    raise ValueError("Placeholder recording date")
                candidate["timezone_assumed"] = stamp.tzinfo is None
                stamp = stamp.replace(tzinfo=timezone) if stamp.tzinfo is None else stamp.astimezone(timezone)
                candidate["date"] = stamp.date().isoformat()
                clock_match = re.search(r"[T ]\d{2}:\d{2}(?P<seconds>:\d{2})?", value)
                if clock_match:
                    candidate.update(datetime=stamp.isoformat(), time=stamp.time().isoformat(),
                                     precision="second" if clock_match["seconds"] else "minute")
            except (ValueError, TypeError) as exc:
                candidate["error"] = str(exc)
            candidates.append(candidate)
    valid = [c for c in candidates if not c["error"]]
    complete = [c for c in valid if c["datetime"]]
    origin = dict(status="missing", video_start=None, calendar_date=None, source=None,
                  precision=None, timezone=str(timezone), candidates=candidates, warnings=[])
    spoken_dates = {c["date"] for c in candidates if c["source"] == "opening_speech" and c["date"]}
    rejected_spoken_year = any(c["error"] == OPENING_YEAR_OUT_OF_RANGE for c in candidates)
    origin["opening_spoken_date"] = next(iter(spoken_dates)) if len(spoken_dates) == 1 else None
    origin["opening_spoken_date_status"] = ("observed" if len(spoken_dates) == 1 else
                                            "conflict" if spoken_dates else
                                            "out_of_range" if rejected_spoken_year else "missing")
    if complete:
        # Full spoken calendar+clock wins only when the other evidence agrees.
        chosen = complete[0]
        start = datetime.fromisoformat(chosen["datetime"]) - timedelta(seconds=chosen["video_offset_seconds"])
        tolerance = config.get("conflict_tolerance_seconds", 5)
        for other in valid:
            at = start + timedelta(seconds=other["video_offset_seconds"])
            if other["datetime"]:
                delta = (datetime.fromisoformat(other["datetime"]) - at).total_seconds()
                conflicts = not (-PRECISION_SECONDS[other["precision"]] - tolerance <= delta
                                  <= PRECISION_SECONDS[chosen["precision"]] + tolerance)
            else:
                conflicts = bool(other["date"] and other["date"] != at.date().isoformat())
                if other["time"]:
                    clock_at = datetime.combine(at.date(), datetime.fromisoformat("2000-01-01T" + other["time"]).time(), timezone)
                    delta = (clock_at - at).total_seconds()
                    delta = (delta + 43200) % 86400 - 43200
                    conflicts |= not (-PRECISION_SECONDS[other["precision"]] - tolerance <= delta
                                      <= PRECISION_SECONDS[chosen["precision"]] + tolerance)
            if conflicts:
                origin.update(status="conflict", warnings=["recording_time_sources_conflict"])
                return origin
        origin.update(status="resolved", video_start=start.isoformat(), calendar_date=start.date().isoformat(),
                      source=chosen["source"], precision=chosen["precision"],
                      anchor_resolution_seconds=PRECISION_SECONDS[chosen["precision"]],
                      selected_candidate_index=candidates.index(chosen))
        if chosen["source"] == "video_metadata":
            origin["warnings"].append("metadata_time_not_verified_as_recording_start")
        else:
            origin["warnings"].append("spoken_clock_and_asr_alignment_not_independently_verified")
    elif valid:
        dates = {c["date"] for c in valid if c["date"]}
        if len(dates) > 1:
            origin.update(status="conflict", warnings=["recording_dates_conflict"])
        else:
            chosen = next((c for c in valid if c["date"]), valid[0])
            origin.update(status="date_only" if dates else "time_only", calendar_date=chosen["date"],
                          source=chosen["source"], precision="date" if dates else chosen["precision"],
                          warnings=["recording_clock_missing" if dates else "recording_date_missing"])
    else:
        origin["warnings"].append("recording_datetime_not_found")
    if any(c.get("asr_min_probability") is not None and c["asr_min_probability"] < .5 for c in valid):
        origin["warnings"].append("opening_time_asr_low_confidence")
    if rejected_spoken_year:
        origin["warnings"].append(OPENING_YEAR_OUT_OF_RANGE)
    return origin


def absolute_datetime(origin, timestamp):
    if origin["video_start"] is None or timestamp is None:
        return None
    return (datetime.fromisoformat(origin["video_start"]) + timedelta(seconds=timestamp)).isoformat(timespec="seconds")


def annotate_times(origin, measurements, events, stable_segments, rows):
    context = {"time_source": origin["source"], "time_precision": origin["precision"], "time_status": origin["status"]}
    for row in rows:
        row.update(context, datetime=absolute_datetime(origin, row["timestamp"]))
    for event in events:
        event.update(context, event_datetime=absolute_datetime(origin, event["timestamp"]),
                     end_datetime=absolute_datetime(origin, event["end_timestamp"]))
    for segment in stable_segments:
        segment.update(context, start_datetime=absolute_datetime(origin, segment["start"]),
                       confirmed_datetime=absolute_datetime(origin, segment["confirmed_at"]),
                       end_datetime=absolute_datetime(origin, segment["end"]))
    for measurement in measurements:
        at = measurement["timestamp"] if measurement["status"] == "matched" else None
        measurement.update(context, event_datetime=absolute_datetime(origin, measurement["event_timestamp"]),
                           measurement_datetime=absolute_datetime(origin, at),
                           stable_confirmed_datetime=absolute_datetime(origin, measurement.get("stable_confirmed_at")))
