"""Compare vision using identical recorded speech events, without rerunning ASR.

This isolates OCR/stability/matching from Whisper decoding variation. It does not
replace native ASR output and is not an independent image-accuracy measurement.
"""
import argparse
import json
from pathlib import Path
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.matcher import match_events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--override', type=Path, action='append', default=[])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    config = yaml.safe_load((Path(__file__).resolve().parents[1] / 'config/default.yaml').read_text(encoding='utf-8'))
    report = []
    for reference in sorted(args.reference.glob('*/events.json')):
        events = json.loads(reference.read_text(encoding='utf-8'))
        if not events:
            continue
        target = args.candidate / reference.parent.name
        for override in args.override:
            if (override / reference.parent.name / 'result.json').is_file():
                target = override / reference.parent.name
        segments = json.loads((target / 'stable_segments.json').read_text(encoding='utf-8'))
        with (target / 'debug/raw_ocr.jsonl').open(encoding='utf-8') as stream:
            rows = [json.loads(line)['reading'] for line in stream]
        matched = match_events(events, segments, config['matching'], rows, config['stability'])
        native = json.loads((target / 'result.json').read_text(encoding='utf-8'))
        report.append(dict(video=reference.parent.name, reference_events=str(reference.resolve()),
                           candidate_result=str((target / 'result.json').resolve()),
                           shared_event_matched=sum(row['status'] == 'matched' for row in matched),
                           shared_event_count=len(events), measurements=matched,
                           native_speech_events=native['metrics']['speech_events'],
                           native_matched=native['metrics']['matched_events'],
                           visual_candidate_count=len(native['visual_candidates'])))
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    for row in report:
        print(f'{row["video"]}: visual {row["shared_event_matched"]}/{row["shared_event_count"]}, '
              f'native speech {row["native_matched"]}/{row["native_speech_events"]}')
    return int(any(row['shared_event_matched'] != row['shared_event_count'] for row in report))


if __name__ == '__main__':
    raise SystemExit(main())
