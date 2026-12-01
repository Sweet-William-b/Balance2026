import re

DIGITS = dict(zip("零〇一二两三四五六七八九", [0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9]))
NUM = r"[0-9零〇一二两三四五六七八九十百千万点.]+"
# “课”仅在“重量 + 单位 + 第几次”称量语句中视为“克”的同音误识。
EVENT = re.compile(rf"(?<![A-Za-z0-9零〇一二两三四五六七八九十百千万点.])(?P<weight>{NUM})\s*(?P<unit>毫克|克|课|mg|g)\s*[,，:：]?\s*第?\s*(?P<index>{NUM})\s*次(?:称量|称重|测量)?", re.I)


def chinese_number(text):
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if "点" in text:
        whole, fraction = text.split("点", 1)
        return chinese_number(whole) + float("0." + "".join(str(DIGITS[c]) for c in fraction))
    total, section, number = 0, 0, 0
    for char in text:
        if char in DIGITS:
            number = DIGITS[char]
        elif char in "十百千":
            section += (number or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            number = 0
        elif char == "万":
            total += (section + number or 1) * 10000
            section = number = 0
        else:
            raise ValueError(f"Invalid Chinese numeral: {text}")
    return float(total + section + number)


def parse_events(segments, merge_gap_seconds=1.5, min_duration_seconds=0.5):
    # Preserve each segment's text even when word alignment crosses a long silence.
    groups = []
    for segment in segments:
        if groups and segment["start"] - groups[-1][-1]["end"] <= merge_gap_seconds:
            groups[-1].append(segment)
        else:
            groups.append([segment])
    events = []
    for group in groups:
        combined, positions = "", []
        previous_token = None
        for segment in group:
            words = segment.get("words") or []
            tokens = [dict(start=w["start"], end=w["end"], text=w["word"],
                           source="asr_word_start", probability=w["probability"]) for w in words]
            if not tokens:
                tokens = [{**segment, "source": "asr_segment_start", "probability": None}]
            for token in tokens:
                # Whitespace separates identifiers from weights. A long silence
                # must also separate adjacent numeral tokens, even if ASR omitted
                # the space. Keep gaps before units/indices for alignment repair.
                text = token["text"]
                compact = re.sub(r"\s+", "", text)
                gap = (token["start"] - previous_token["end"]
                       if previous_token is not None else 0)
                numeric_boundary = (combined and compact and
                                    re.fullmatch(NUM, combined[-1]) and
                                    re.fullmatch(NUM, compact[0]))
                identifier_before = re.search(r"[A-Za-z]+\d+$", combined)
                if numeric_boundary and (gap > merge_gap_seconds or
                                         (text[:1].isspace() and identifier_before)):
                    combined += " " if gap <= merge_gap_seconds else "，"
                if text[:1].isspace() and combined and combined[-1].isalnum() and not numeric_boundary:
                    combined += " "
                start = len(combined)
                combined += re.sub(r"\s+", " ", text.strip())
                positions.append((start, len(combined), token))
                previous_token = token
        for match in EVENT.finditer(combined):
            contributors = [s for a, b, s in positions if b > match.start() and a < match.end()]
            aligned = contributors
            gap_seconds = 0.0
            for previous, current in zip(contributors, contributors[1:]):
                gap = current["start"] - previous["end"]
                if gap > merge_gap_seconds:
                    aligned = contributors[contributors.index(current):]
                    gap_seconds = max(gap_seconds, gap)
            if aligned[-1]["end"] - aligned[0]["start"] < min_duration_seconds:
                continue
            try:
                weight = chinese_number(match["weight"])
                index = chinese_number(match["index"])
            except (ValueError, KeyError):
                continue
            if index < 1 or not index.is_integer():
                continue
            unit = "mg" if match["unit"].lower() in ("毫克", "mg") else "g"
            events.append({"standard_value": weight, "standard_unit": unit,
                           "standard_value_g": weight * (.001 if unit == "mg" else 1),
                           "measurement_index": int(index), "timestamp": aligned[0]["start"],
                           "end_timestamp": aligned[-1]["end"], "raw_text": match.group(0),
                           "timestamp_source": "asr_word_after_gap" if gap_seconds else aligned[0]["source"],
                           "timestamp_gap_seconds": gap_seconds,
                           "asr_confidence": (sum(s["probability"] for s in contributors) / len(contributors)
                                              if all(s["probability"] is not None for s in contributors) else None)})
    return sorted(events, key=lambda e: e["timestamp"])
