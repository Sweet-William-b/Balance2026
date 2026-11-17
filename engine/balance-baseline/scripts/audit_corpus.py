"""Audit candidate provenance and render source pixels for independent review.

Provenance consistency is not proof that OCR read the image correctly.
"""
import argparse
import csv
import json
from pathlib import Path

import cv2
from PIL import Image, ImageDraw


def audit(directory):
    result = json.loads((directory / 'result.json').read_text(encoding='utf-8'))
    rows = list(csv.DictReader((directory / 'timeline.csv').open(encoding='utf-8-sig')))
    by_time = {round(float(row['timestamp']), 5): row for row in rows}
    candidates = result.get('visual_candidates', [])
    cap = cv2.VideoCapture(result['metrics']['video'])
    source_dir = directory / 'candidate_sources'
    source_dir.mkdir(exist_ok=True)
    failures, review = [], []
    sheet = Image.new('RGB', (1200, max(1, (len(candidates) + 2) // 3) * 220), 'white')
    draw = ImageDraw.Draw(sheet)
    for index, candidate in enumerate(candidates):
        at = candidate['display_reading_timestamp']
        source = by_time.get(round(at, 5))
        if source is None:
            failures.append(f'{index}: source sample missing')
            continue
        for key, expected in [('display_value', candidate['display_value']),
                              ('unit', candidate['display_unit'])]:
            if source[key] != expected:
                failures.append(f'{index}: {key} differs from original OCR sample')
        if not source['value_g'] or abs(float(source['value_g']) - candidate['measured_value']) > 1e-10:
            failures.append(f'{index}: numeric value differs from source')
        start, end = candidate['start'], candidate['end']
        if not start - 1e-5 <= at <= end + 1e-5:
            failures.append(f'{index}: representative time outside stable interval')
        roi = json.loads(source['roi'])
        cap.set(cv2.CAP_PROP_POS_MSEC, at * 1000)
        ok, frame = cap.read()
        if ok and roi:
            x1, y1, x2, y2 = roi
            margin = max(10, y2 - y1)
            crop = frame[max(0, y1 - margin):min(frame.shape[0], y2 + margin),
                         max(0, x1 - 10):min(frame.shape[1], x2 + 10)]
            image = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
            image.save(source_dir / f'{candidate["candidate_id"]}.png')
            image.thumbnail((390, 170))
            x, y = (index % 3) * 400, (index // 3) * 220
            sheet.paste(image, (x, y))
            label = f'{candidate["candidate_id"]}  {at:.2f}s  {candidate["display_value"]} {candidate["display_unit"]}'
            draw.text((x, y + 173), label, fill='black')
            draw.text((x, y + 192), candidate.get('separation_evidence', 'legacy evidence'), fill='black')
        review.append(dict(candidate_id=candidate['candidate_id'], timestamp=at,
                           display_value=candidate['display_value'], display_unit=candidate['display_unit'],
                           separation=candidate.get('separation_evidence')))
    cap.release()
    sheet.save(directory / 'candidate_source_review.jpg')
    sheet.save(directory / 'candidate_source_review.png')
    report = dict(video=result['metrics']['video'], candidate_count=len(candidates),
                  provenance_failures=failures, candidates=review,
                  limitation='Source consistency checked; OCR accuracy and physical repetition count require pixel review.')
    (directory / 'provenance_audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    args = parser.parse_args()
    reports = [audit(path.parent) for path in sorted(args.corpus.glob('*/result.json'))]
    print(json.dumps([dict(video=Path(r['video']).name, candidates=r['candidate_count'],
                           failures=r['provenance_failures']) for r in reports], ensure_ascii=False, indent=2))
    raise SystemExit(int(any(r['provenance_failures'] for r in reports)))
