import re


class CardIdentityRecognizer:
    def __init__(self, patterns, min_votes=2):
        self.patterns = {k: [re.compile(p, re.I) for p in v] for k, v in patterns.items()}
        self.min_votes = min_votes
        self.evidence = {key: {} for key in patterns}

    def observe(self, items, timestamp):
        for kind, patterns in self.patterns.items():
            seen = set()
            for item in items:
                text = item["text"].strip().upper()
                if item["confidence"] < 0.5:
                    continue
                for pattern in patterns:
                    for match in pattern.finditer(text):
                        code = match.group(0)
                        if code in seen:
                            continue
                        seen.add(code)
                        record = self.evidence[kind].setdefault(code, {"frames": 0, "score": 0, "first_seen": timestamp})
                        record["frames"] += 1
                        record["score"] += item["confidence"]

    def result(self):
        results = {}
        for kind, values in self.evidence.items():
            eligible = [k for k in values if values[k]["frames"] >= self.min_votes]
            ordered = sorted(eligible, key=lambda k: (
                next((i for i, p in enumerate(self.patterns[kind]) if p.fullmatch(k)), len(self.patterns[kind])),
                -values[k]["frames"], -values[k]["score"]))
            results[kind] = ordered[0] if ordered else None
        return results


class QRCodeIdentityRecognizer:
    """Reserved interface: future QR decoding returns identity candidates."""
    enabled = False

    def recognize(self, frame):
        return []
