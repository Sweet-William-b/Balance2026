"""Keep confirmed display units inside a complete, fixed-range weighing group."""


def weighing_groups(events, lead_seconds, tail_seconds):
    groups = []
    for index in range(len(events)-2):
        triplet = events[index:index+3]
        if [event["measurement_index"] for event in triplet] != [1, 2, 3]:
            continue
        if len({event["standard_value_g"] for event in triplet}) != 1:
            continue
        start = triplet[0]["timestamp"]
        end = triplet[-1]["end_timestamp"]
        lower = max(0, start-lead_seconds)
        upper = end+tail_seconds
        if index:
            lower = max(lower, (events[index-1]["end_timestamp"]+start)/2)
        if index+3 < len(events):
            upper = min(upper, (end+events[index+3]["timestamp"])/2)
        groups.append((lower, upper))
    return groups


class RangeUnitEvidence:
    def __init__(self, groups):
        self.groups = groups
        self.key = None
        self.unit = None
        self.pending = None

    def at(self, timestamp, track_id):
        group = next((i for i, (lo, hi) in enumerate(self.groups) if lo <= timestamp <= hi), None)
        key = (group, track_id) if group is not None and track_id is not None else None
        if key != self.key:
            self.key = key
            self.unit = None
            self.pending = None
        return self.unit

    def observe(self, unit, timestamp):
        if self.key is None or self.unit or not unit:
            return
        if self.pending and self.pending[0] == unit and timestamp > self.pending[1]:
            self.unit = unit
        self.pending = (unit, timestamp)
