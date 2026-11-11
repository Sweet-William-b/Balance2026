import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reading_parser import parse_reading, candidates

MATCH_CONFIG = dict(before_seconds=15, after_seconds=30, ambiguity_margin_seconds=1,
                    max_relative_weight_difference=.5,
                    ignore_unloaded_zero=True, zero_tolerance_digits=2)

def test_parser():
    assert parse_reading("2O.OOO2 mg")["value_g"] == 0.0200002
    assert parse_reading("I0.0001 g")["value"] == 10.0001
    assert parse_reading("50.0002")["value_g"] is None
    for text in ("Max120g d=0.01mg", "2026-09-10", "15:46", "O", "9", "nan", "50kg"):
        assert parse_reading(text) is None
    items = [
        {"text": "50.0002", "confidence": .9, "bbox": [10, 10, 100, 40]},
        {"text": "mg", "confidence": .8, "bbox": [110, 15, 140, 35]},
        {"text": "g", "confidence": .9, "bbox": [300, 200, 320, 230]},
    ]
    assert candidates(items)[0]["unit"] == "mg"


def test_temporal():
    from src.stability import StabilityDetector
    from src.event_parser import parse_events, chinese_number
    from src.matcher import match_events
    cfg=dict(window_seconds=2,stable_seconds=1,max_gap_seconds=.8,min_valid_ratio=.7,
             threshold_g=0,max_digit_fluctuation=2,mad_multiplier=3,max_outlier_ratio=.2)
    detector=StabilityDetector(cfg,5)
    for i in range(40):
        value=[20.0001,20.0002,20.0002,20.0003,20.0002][i%5]
        row=dict(timestamp=i/5,value_g=value,unit='g',resolution_g=.0001,confidence=.9)
        detector.observe(row)
    assert detector.segments and abs(detector.segments[-1]['value_g']-20.0002)<.0001
    missing=dict(timestamp=20,value_g=None)
    detector.observe(missing)
    assert detector.current is None
    assert chinese_number('一百二十五')==125
    assert chinese_number('零点五')==.5
    events=parse_events([dict(start=10,end=11,text='一百克'),dict(start=11.1,end=12,text='第二次称量')])
    assert len(events)==1 and events[0]['measurement_index']==2 and events[0]['timestamp']==10
    # Unloaded zero must not be assigned to a nonzero standard weight.
    segments=[dict(start=9,confirmed_at=10,end=15,value_g=0,unit='g',confidence=.9,resolution_g=.0001),
              dict(start=14,confirmed_at=17,end=20,value_g=100.0003,unit='g',confidence=.9,resolution_g=.0001)]
    matches=match_events(events,segments,MATCH_CONFIG)
    assert matches[0]['measured_value']==100.0003


def test_word_timing():
    from src.event_parser import parse_events
    segments=[dict(start=0,end=200,text='100克第一次称量100克第二次称量',words=[
        dict(start=45,end=46,word='100克',probability=.9),
        dict(start=46,end=47,word='第一次称量',probability=.8),
        dict(start=90,end=91,word='100克',probability=.9),
        dict(start=91,end=92,word='第二次称量',probability=.8)])]
    events=parse_events(segments)
    assert [e['timestamp'] for e in events]==[45,90]
    assert all(e['timestamp_source']=='asr_word_start' for e in events)
    homophone = parse_events([dict(start=100, end=102, text='五十课第一次称量')])
    assert len(homophone) == 1
    assert homophone[0]['standard_value_g'] == 50
    assert homophone[0]['raw_text'] == '五十课第一次称量'


def test_locator_identity():
    from src.display_locator import DisplayLocator
    from src.id_recognizer import CardIdentityRecognizer, QRCodeIdentityRecognizer
    import yaml
    config=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/default.yaml').read_text(encoding='utf-8'))
    item=dict(text='50.0002 g',confidence=.9,bbox=[50,80,200,120])
    locator=DisplayLocator(config['locator'])
    for t in range(3):
        roi=locator.observe(candidates([item]),t,(300,400))
    assert roi is not None and roi[0]<50 and roi[2]>200
    assert not locator.track_reading(dict(number_bbox=[250,200,280,230],bbox=[250,200,280,230]),4)
    assert locator.track_reading(dict(number_bbox=[50,80,200,120],bbox=[50,80,220,120]),6)
    assert locator.observe([],7,(300,400)) is not None
    assert locator.observe([],12,(300,400)) is None
    ids=CardIdentityRecognizer(config['identity']['patterns'])
    for t in range(2):
        ids.observe([dict(text='天平编号F002 校验人员JY001',confidence=.9)],t)
    assert ids.result()==dict(balance_id='F002',operator_id='JY001')
    assert not QRCodeIdentityRecognizer.enabled
    for t in range(20):
        ids.observe([dict(text='DZTP170911C',confidence=.99)],t)
    assert ids.result()['balance_id']=='F002'


def test_outliers_and_drift():
    from src.stability import StabilityDetector
    cfg=dict(window_seconds=2,stable_seconds=1,max_gap_seconds=.8,min_valid_ratio=.7,
             threshold_g=0,max_digit_fluctuation=2,mad_multiplier=3,max_outlier_ratio=.2)
    stable=StabilityDetector(cfg,5)
    drifting=StabilityDetector(cfg,5)
    for i in range(50):
        row=dict(timestamp=i/5,value_g=20 if i%15==0 else 20.0002,unit='g',resolution_g=.0001,confidence=.9)
        stable.observe(row)
        drifting.observe(dict(timestamp=i/5,value_g=20+i*.001,unit='g',resolution_g=.0001,confidence=.9))
    assert stable.segments
    assert not drifting.segments
    noisy=StabilityDetector({**cfg, "max_outlier_ratio": .3},3)
    for i in range(45):
        row=dict(timestamp=i/3,value_g=200002 if i%5==0 else 20.0002,unit='g',
                 resolution_g=1 if i%5==0 else .0001,confidence=.9)
        noisy.observe(row)
        if i%5==0:
            assert not row['stable'] and not row['inlier']
    assert noisy.segments and noisy.segments[-1]['value_g']==20.0002


def test_separate_unit_and_unloaded_zero():
    from src.event_parser import parse_events
    from src.matcher import match_events
    items=[dict(text='50',confidence=.9,bbox=[10,10,100,50]),
           dict(text='g',confidence=.9,bbox=[105,15,125,45])]
    assert candidates(items)[0]['value_g']==50
    assert candidates([items[0]])==[]
    assert parse_reading('50.o000 g') is None
    events=parse_events([dict(start=10,end=11,text='一百克第一次称量')])
    segments=[dict(start=11,confirmed_at=14,end=20,value_g=.0001,unit='g',
                   resolution_g=.0001,confidence=.9),
              dict(start=15,confirmed_at=18,end=22,value_g=100.0003,unit='g',
                   resolution_g=.0001,confidence=.9)]
    config=MATCH_CONFIG
    assert match_events(events,segments,config)[0]['measured_value']==100.0003


def test_split_mg():
    items=[dict(text='20000.2',confidence=.9,bbox=[10,10,100,50]),
           dict(text='m',confidence=.9,bbox=[110,15,130,45]),
           dict(text='g',confidence=.9,bbox=[133,15,145,45])]
    reading=candidates(items)[0]
    assert reading['unit']=='mg' and abs(reading['value_g']-20.0002)<1e-9



def test_alignment_gaps_and_ongoing_match():
    from src.event_parser import parse_events
    from src.matcher import match_events
    def word(text, start, end):
        return dict(word=text, start=start, end=end, probability=.9)
    words=[word('50',100,100.6),word('克',128,128.4),word('第一次称量',128.4,129.5)]
    events=parse_events([dict(start=100,end=130,text='50克第一次称量',words=words)])
    assert len(events)==1 and events[0]['timestamp']==128
    assert events[0]['timestamp_source']=='asr_word_after_gap'
    collapsed=[word('20克',150,150),word('第一次称量',150,150)]
    assert not parse_events([dict(start=150,end=150,text='',words=collapsed)])
    stable=[dict(start=90,confirmed_at=94,end=99,value_g=200.0009,unit='g',confidence=.9,resolution_g=.0001),
            dict(start=110,confirmed_at=114,end=120,value_g=0,unit='g',confidence=.9,resolution_g=.0001),
            dict(start=126,confirmed_at=128,end=132,value_g=50.0003,unit='g',confidence=.9,resolution_g=.0001)]
    config=MATCH_CONFIG
    earlier=dict(events[0],timestamp=96,standard_value_g=200)
    result=match_events([earlier,events[0]],stable,config)
    assert [r['measured_value'] for r in result]==[200.0009,50.0003]
    ended=[dict(stable[0],end=95)]
    assert match_events([earlier],ended,config)[0]['match_relation']=='before_speech'


def test_three_seconds_and_bidirectional_ambiguity():
    from src.stability import StabilityDetector
    from src.matcher import match_events
    import yaml
    cfg=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/default.yaml').read_text(encoding='utf-8'))
    for interval in (1/3, .334):
        detector=StabilityDetector(cfg['stability'],3)
        for i in range(10):
            row=dict(timestamp=i*interval,value_g=20.0002,unit='g',resolution_g=.0001,confidence=.9)
            detector.observe(row)
            if i<9:
                assert not row['stable']
        assert len(detector.segments)==1
        seg=detector.segments[0]
        assert 3 <= seg['confirmed_at']-seg['start'] < 3.1
        # A change of unit cannot reuse the previous stability window.
        detector.observe(dict(timestamp=3.4,value_g=.02,unit='mg',resolution_g=.0000001,confidence=.9))
        assert detector.current is None
    event=dict(timestamp=10,standard_value_g=50)
    before=dict(start=4,confirmed_at=7,end=9,value_g=50.0002,unit='g',resolution_g=.0001,confidence=.9)
    after=dict(start=8,confirmed_at=11,end=15,value_g=50.0003,unit='g',resolution_g=.0001,confidence=.9)
    assert match_events([event],[before],MATCH_CONFIG)[0]['match_relation']=='before_speech'
    assert match_events([event],[after],MATCH_CONFIG)[0]['match_relation']=='after_speech'
    ambiguous=match_events([event],[before,after],MATCH_CONFIG)[0]
    assert ambiguous['measured_value'] is None and ambiguous['reason']=='ambiguous_stable_intervals'
    assert len(ambiguous['match_candidates'])==2
    tiny=dict(before,value_g=.00003,resolution_g=.00001)
    rejected=match_events([event],[tiny],MATCH_CONFIG)[0]
    assert rejected['measured_value'] is None and rejected['rejected_candidates'][0]['value_g']==.00003
    # Serial-only video must never produce a balance card identity.
    from src.id_recognizer import CardIdentityRecognizer
    ids=CardIdentityRecognizer(cfg['identity']['patterns'])
    for i in range(3):
        ids.observe([dict(text='DZTP170911C',confidence=.99)],i)
    assert ids.result()['balance_id'] is None


def test_observed_display_value_and_precision():
    from src.stability import StabilityDetector
    from src.matcher import match_events
    import json
    import yaml
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1]/'config/default.yaml').read_text(encoding='utf-8'))
    # Optional strict mode: count only the unchanged plateau.
    cfg['stability']['require_identical_display'] = True
    detector = StabilityDetector(cfg['stability'], 3)
    texts = ['200.0007'] * 3 + ['200.0008'] * 2 + ['200.0009'] * 11
    for index, text in enumerate(texts):
        row = dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9)
        detector.observe(row)
        if index < 14:
            assert not row['stable']
    segment = detector.segments[0]
    assert segment['start'] == 5/3 and segment['confirmed_at'] == 14/3
    assert segment['value_g'] == 200.0009 and segment['display_value'] == '200.0009'
    assert segment['display_decimal_places'] == 4
    detector.observe(dict(parse_reading('200.0008 g'), timestamp=16/3, confidence=.9))
    assert detector.current is None
    # Small fluctuations still cannot invent digits.
    cfg['stability']['require_identical_display'] = False
    detector = StabilityDetector(cfg['stability'], 3)
    # Even-sized first window: the arithmetic median is 200.00085, never on the display.
    texts = ['200.0007'] * 3 + ['200.0008'] * 2 + ['200.0009'] * 5
    rows = []
    for index, text in enumerate(texts):
        row = dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9)
        detector.observe(row)
        rows.append(row)
    segment = detector.segments[0]
    assert segment['value_g'] == 200.0009 and segment['display_value'] == '200.0009'
    assert segment['display_decimal_places'] == 4 and segment['display_reading_timestamp'] == 3
    assert segment['value_g'] in [r['value_g'] for r in rows]
    assert rows[-1]['stable_display_value'] == '200.0009'
    event = dict(timestamp=3, standard_value_g=200)
    result = match_events([event], detector.segments, MATCH_CONFIG)[0]
    assert result['measured_value'] == 200.0009 and result['display_value'] == '200.0009'
    assert result['display_unit'] == 'g' and result['display_raw_ocr'] == '200.0009 g'
    for text, unit, expected_g in [('200.0000', 'g', 200), ('20000.0', 'mg', 20),
                                   ('-0.0000', 'g', 0), ('+050.00', 'g', 50),
                                   ('2.00008', 'g', 2.00008), ('50', 'g', 50)]:
        detector = StabilityDetector(cfg['stability'], 3)
        for index in range(10):
            detector.observe(dict(parse_reading(f'{text} {unit}'), timestamp=index/3, confidence=.9))
        matched = match_events([dict(timestamp=3, standard_value_g=expected_g)], detector.segments, MATCH_CONFIG)[0]
        restored = json.loads(json.dumps(matched))
        assert restored['display_value'] == text and restored['display_unit'] == unit
        assert restored['measured_value'] == expected_g
        assert restored['display_decimal_places'] == (len(text.split('.')[1]) if '.' in text else 0)
    assert parse_reading('20000.2 mg')['value_g'] == 20.0002
    # An occasional finer OCR token cannot dictate the recorded display precision.
    detector = StabilityDetector(cfg['stability'], 3)
    for index, text in enumerate(['200.0008', '200.0009'] * 4 + ['200.00085', '200.0009']):
        detector.observe(dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9))
    assert detector.segments[0]['display_decimal_places'] == 4
    assert detector.segments[0]['value_g'] != 200.00085


def test_default_small_fluctuations_keep_observed_reading():
    from src.stability import StabilityDetector
    from src.matcher import match_events
    import yaml
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1]/'config/default.yaml').read_text(encoding='utf-8'))
    assert cfg['stability']['require_identical_display'] is False
    detector = StabilityDetector(cfg['stability'], 3)
    texts = ['100.0003', '100.0004'] * 5
    for index, text in enumerate(texts):
        detector.observe(dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9))
    segment = detector.segments[0]
    assert segment['confirmed_at'] == 3
    assert segment['display_value'] in texts
    assert segment['value_g'] == parse_reading(segment['display_value'] + ' g')['value_g']
    assert segment['display_decimal_places'] == 4
    matched = match_events([dict(timestamp=1, standard_value_g=100)], detector.segments, MATCH_CONFIG)[0]
    assert matched['status'] == 'matched' and matched['display_value'] in texts
    excessive = StabilityDetector(cfg['stability'], 3)
    for index, text in enumerate(['100.0003', '100.0006'] * 8):
        excessive.observe(dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9))
    assert not excessive.segments


def test_recent_window_uses_display_duration():
    from src.stability import StabilityDetector
    from src.matcher import match_events
    import yaml
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1]/'config/default.yaml').read_text(encoding='utf-8'))
    detector = StabilityDetector(cfg['stability'], 3)
    # Early confirmation chooses 10.003; later 10.004 occupies the full window.
    texts = ['10.003'] * 10 + ['10.003', '10.004'] * 3 + ['10.004'] * 10
    for index, text in enumerate(texts):
        detector.observe(dict(parse_reading(text + ' g'), timestamp=index/3, confidence=.9))
        if index == 9:
            assert detector.current['display_value'] == '10.003'
    assert len(detector.segments) == 1
    segment = detector.segments[0]
    assert segment['display_value'] == '10.004' and segment['value_g'] == 10.004
    assert abs(segment['display_duration_seconds'] - 3) < 1e-9
    assert segment['display_selection_window_end'] == 25/3
    assert segment['display_reading_timestamp'] == 25/3
    assert segment['stability_anchor_g'] == 10.003
    matched = match_events([dict(timestamp=3, standard_value_g=10)], detector.segments, MATCH_CONFIG)[0]
    assert matched['display_value'] == '10.004'
    assert matched['value_source'] == 'observed_display_longest_duration_in_window'

    # Equal sample counts but unequal elapsed times must choose the longer display.
    detector = StabilityDetector(cfg['stability'], 3)
    times = [0, .7, 1.4, 2.1, 2.4, 2.6, 2.8, 3]
    for timestamp, text in zip(times, ['10.003'] * 4 + ['10.004'] * 4):
        detector.observe(dict(parse_reading(text + ' g'), timestamp=timestamp, confidence=.9))
    assert detector.current['display_value'] == '10.003'
    assert abs(detector.current['display_duration_seconds'] - 2.4) < 1e-9

    # A duration tie selects the latest observation, preserving its text.
    detector = StabilityDetector(cfg['stability'], 3)
    for index, text in enumerate(['10.003'] * 3 + ['10.004'] * 4):
        detector.observe(dict(parse_reading(text + ' g'), timestamp=index/2, confidence=.9))
    assert detector.current['display_value'] == '10.004'
    assert abs(detector.current['display_duration_seconds'] - 1.5) < 1e-9


if __name__ == "__main__":
    checks = (test_parser, test_temporal, test_word_timing, test_locator_identity,
              test_outliers_and_drift, test_separate_unit_and_unloaded_zero, test_split_mg,
              test_alignment_gaps_and_ongoing_match, test_three_seconds_and_bidirectional_ambiguity,
              test_observed_display_value_and_precision, test_default_small_fluctuations_keep_observed_reading,
              test_recent_window_uses_display_duration)
    for check in checks:
        check()
    print(f"{len(checks)} core checks passed")
