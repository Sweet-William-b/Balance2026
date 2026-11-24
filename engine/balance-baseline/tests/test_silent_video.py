"""Contracts for silent/mixed-unit visual evidence and bounded identity scans."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import global_scan_interval
from src.visual_candidates import visual_candidates


def test_missing_identity_does_not_force_permanent_full_scans():
    cfg = dict(global_fps=1, sample_fps=3, tracked_global_interval_seconds=10, identity_scan_seconds=30)
    ids = dict(balance_id=None, operator_id=None)
    assert global_scan_interval(cfg, ids, True, 20, 20.3, False) == 1
    assert global_scan_interval(cfg, ids, True, 40, 40.3, False) == 10
    assert global_scan_interval(cfg, ids, True, 40, 41, False) == 1
    assert global_scan_interval(cfg, ids, True, 40, 40.3, True) == 1
    assert global_scan_interval(cfg, ids, False, 40, 40.3, False) == 1


def test_silent_candidates_keep_units_precision_and_source():
    segments = [dict(start=1, end=7, confirmed_at=4, value_g=2.00005, resolution_g=.00001,
                     unit='mg', display_value='2000.05', display_decimal_places=2,
                     display_reading_timestamp=6, display_selection_window_start=3,
                     display_selection_window_end=6),
                dict(start=12, end=18, confirmed_at=15, value_g=100.0006, resolution_g=.0001,
                     unit='g', display_value='100.0006', display_decimal_places=4,
                     display_reading_timestamp=17)]
    rows = [dict(timestamp=6,track_id=1,roi=[1,2,30,40],unit_source='ocr'),
            dict(timestamp=8,track_id=1,value_g=0,resolution_g=.001,confidence=.9),
            dict(timestamp=9,track_id=1,value_g=0,resolution_g=.001,confidence=.9),
            dict(timestamp=17,track_id=1,roi=[1,2,30,40],unit_source='ocr')]
    found = visual_candidates(segments,readings=rows)
    assert len(found) == 2
    assert found[0]['display_value'] == '2000.05' and found[0]['display_unit'] == 'mg'
    assert found[0]['measured_value'] == 2.00005 and found[0]['source_segment_index'] == 0
    assert found[0]['display_selection_window_start'] == 3
    assert found[1]['separation_evidence'] == 'observed_unload'
    assert all(c['standard_value_g'] is None and c['needs_review'] for c in found)
    for row in rows[1:3]:
        row.update(value_g=None, resolution_g=None, value=0, display_value='0.000', reading_issue='unit_missing')
    assert visual_candidates(segments,readings=rows)[1]['separation_evidence'] == 'observed_unload'
    assert rows[1]['value_g'] is None  # Separator evidence never supplies a measured unit/value.
    rows[1]['track_id'] = rows[2]['track_id'] = 2
    assert visual_candidates(segments,readings=rows)[1]['separation_evidence'] == 'independence_not_proven'
    rows[-1]['track_id'] = 2
    assert visual_candidates(segments,readings=rows)[1]['separation_evidence'] == 'independence_not_proven'
    assert len(visual_candidates([dict(segments[0], value_g=0)])) == 0
    assert len(visual_candidates([dict(segments[0], end=2)])) == 0


def test_unit_switch_restarts_confirmation():
    import yaml
    from src.stability import StabilityDetector
    from src.reading_parser import parse_reading
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / 'config/default.yaml').read_text(encoding='utf-8'))
    detector = StabilityDetector(cfg['stability'], 3)
    for i in range(13):
        row = dict(parse_reading('2000.05 mg'), timestamp=i/3, confidence=.99)
        detector.observe(row)
    assert detector.current is not None
    row = dict(parse_reading('2.000050 g'), timestamp=13/3, confidence=.99)
    detector.observe(row)
    assert detector.current is None and not row['stable']
    assert row['stability_reset_reason'] == 'display_unit_changed'
    for i in range(14,24):
        row = dict(parse_reading('2.000050 g'), timestamp=i/3, confidence=.99)
        detector.observe(row)
    assert detector.current['display_value'] == '2.000050'


def test_printed_label_cannot_lock_out_larger_unitless_lcd():
    from src.display_locator import DisplayLocator
    cfg = dict(min_hits=3, association_iou=.2, lost_seconds=5, switch_margin=5, right_padding=.65)
    locator = DisplayLocator(cfg)
    def item(box, value, unit=None):
        return dict(bbox=box, number_bbox=box, value=value, unit=unit)
    label = item([0, 10, 40, 25], .024)
    for t in range(12):
        locator.observe([label], t, (720, 324, 3))
    printed_id = locator.active['id']
    display = item([80, 420, 230, 455], 2000020)
    for t in range(12,15):
        locator.observe([label, display], t, (720,324,3))
    assert locator.active['id'] != printed_id
    assert locator.active['candidate']['value'] == 2000020
    # A proposal still has no unit and must not be a measured value.
    assert locator.active['candidate']['unit'] is None


def test_observed_serial_format_needs_repeated_exact_ocr():
    import yaml
    from src.id_recognizer import CardIdentityRecognizer
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / 'config/default.yaml').read_text(encoding='utf-8'))['identity']
    ids = CardIdentityRecognizer(cfg['patterns'], cfg['min_votes'])
    ids.observe([dict(text='8090316A',confidence=.99)], 0)
    assert ids.result()['balance_id'] is None
    ids.observe([dict(text='R090316A',confidence=.99)], 1)
    assert ids.result()['balance_id'] is None
    ids.observe([dict(text='R090316A',confidence=.99)], 2)
    assert ids.result()['balance_id'] == 'R090316A'


def test_resolution_profile_preserves_high_resolution_baseline():
    from src.display_strategy import compact_input_profile, compact_proposal
    assert compact_input_profile((720,324,3), {})
    assert compact_input_profile((324,720,3), {})
    assert not compact_input_profile((960,544,3), {})
    assert compact_input_profile((960,544,3), {'compact_max_short_side':600})
    assert not compact_input_profile((720,324,3), {'compact_display_recovery':False})
    assert compact_proposal(dict(value=200002,display_value='200002',display_decimal_places=0,
                                 number_bbox=[10,20,150,60]), {})
    assert not compact_proposal(dict(value=0,display_value='000000',display_decimal_places=0,
                                     number_bbox=[10,20,150,60]), {})


def test_tail_is_observation_not_a_confirmed_measurement():
    from src.visual_candidates import unconfirmed_tail
    from src.reading_parser import parse_reading
    row = dict(parse_reading('2000.070 mg'), timestamp=43.5, stable=False, unit_source='ocr')
    tail = unconfirmed_tail([row])
    assert tail['display_value'] == '2000.070' and tail['measured_value'] == 2.00007
    assert tail['status'] == 'insufficient_stable_evidence' and tail['needs_review']
    assert unconfirmed_tail([{**row,'stable':True}]) is None
    unknown = dict(parse_reading('2000.070'), timestamp=43.5, stable=False)
    assert unconfirmed_tail([unknown])['measured_value'] is None
    assert unconfirmed_tail([dict(parse_reading('0.000 mg'), timestamp=43.5)]) is None


def test_unit_variant_never_replaces_numeric_digits():
    from src.display_strategy import attach_variant_unit
    from src.reading_parser import parse_reading
    number = dict(parse_reading('100.00050'),number_bbox=[30,6,300,60],bbox=[30,6,300,60])
    unit = dict(parse_reading('10000050 g'),number_bbox=[10,2,100,20],bbox=[10,2,125,20])
    fused = attach_variant_unit(number,unit,1,3,.2)
    assert fused['display_value'] == '100.00050' and fused['display_decimal_places'] == 5
    assert fused['unit'] == 'g' and fused['value_g'] == 100.0005
    assert number['unit'] is None
    far = {**unit,'number_bbox':[500,2,600,20]}
    assert attach_variant_unit(number,far,1,3,.2)['unit'] is None


if __name__ == '__main__':
    test_missing_identity_does_not_force_permanent_full_scans()
    test_silent_candidates_keep_units_precision_and_source()
    test_unit_switch_restarts_confirmation()
    test_printed_label_cannot_lock_out_larger_unitless_lcd()
    test_observed_serial_format_needs_repeated_exact_ocr()
    test_resolution_profile_preserves_high_resolution_baseline()
    test_tail_is_observation_not_a_confirmed_measurement()
    test_unit_variant_never_replaces_numeric_digits()
    print('Silent video adaptation contracts passed')
