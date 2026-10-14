"""Compare outputs to independently read sample frames, not full-video accuracy."""
import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results',type=Path,default=ROOT/'outputs/final_validation')
    parser.add_argument('--reference',type=Path,default=ROOT/'outputs/review/reference_observations.json')
    args=parser.parse_args()
    reference=json.loads(args.reference.read_text())
    rows=[]
    for device in ('cpu','cuda'):
        for path in sorted((args.results/device).glob('*/result.json')):
            result=json.loads(path.read_text())
            for i,event in enumerate(result['measurements']):
                ref=next((r for r in reference if r['video']==path.parent.name+'.mp4' and r['event']==i+1),None)
                if ref is None:
                    continue
                value=event['measured_value']
                tolerance=2*ref['resolution_g']
                compatible=(value is not None and ref['reference_min_g']-tolerance-1e-12 <= value
                            <= ref['reference_max_g']+tolerance+1e-12)
                rows.append(dict(video=ref['video'],device=device,event=i+1,measurement_index=event['measurement_index'],
                                 asr_weight_g=event['standard_value_g'],reference_min_g=ref['reference_min_g'],
                                 reference_max_g=ref['reference_max_g'],tolerance_g=tolerance,measured_value_g=value,
                                 visual_range_compatible=compatible,status=event['status'],reason=event['reason'],
                                 evidence=ref['evidence_sheet'],speech_review_status=ref['speech_review_status']))
    if not rows:
        parser.error('No matching results and reference observations')
    with (args.results/'reference_comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    (args.results/'reference_comparison.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    for device in ('cpu','cuda'):
        selected=[r for r in rows if r['device']==device]
        print(device,'sampled candidate events:',len(selected),'within visual range + 2 display increments:',
              sum(r['visual_range_compatible'] for r in selected),'unmatched:',sum(r['status']=='unmatched' for r in selected))
    print('This checks sampled display ranges only; speech and event recall lack independent labels.')
