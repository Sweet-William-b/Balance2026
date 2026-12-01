"""Contracts for silent/mixed-unit visual evidence and bounded identity scans."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import global_scan_interval
from src.visual_candidates import silent_weighings, visual_candidates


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


def test_same_reading_on_both_sides_of_unstable_transition():
    def sample(t, value=None, **changes):
        return {**dict(timestamp=t, track_id=1, value=value, value_g=value,
                       unit='g', resolution_g=.001, confidence=.9), **changes}

    def candidates(bridge, enabled=True):
        first = dict(start=0, end=4, confirmed_at=3, display_reading_timestamp=4,
                     value_g=10, resolution_g=.001, unit='g', display_value='10.000')
        second = dict(first, start=12, end=16, confirmed_at=15, display_reading_timestamp=16)
        rows = [sample(4, 10), *bridge, sample(16, 10)]
        return visual_candidates([first, second], readings=rows, use_unstable_transitions=enabled)

    changing = [sample(7, 6.3), sample(7.3, 5.2), sample(7.6, 6.1)]
    found = candidates(changing)
    assert found[1]['separation_evidence'] == 'observed_unstable_transition'
    assert found[1]['unstable_transition'] == dict(previous_candidate_id='visual-1',
                                                    kind='changing_digits', first_timestamp=7,
                                                    last_timestamp=7.6, supporting_sample_count=3)
    first, last = silent_weighings(found, changing)
    assert first['status'] == 'observed_round' and first['display_value'] == '10.000'
    assert last['status'] == 'observed_platform' and last['display_value'] == '10.000'
    assert candidates(changing, enabled=False)[1]['separation_evidence'] == 'independence_not_proven'

    for issue in ('display_unstable_marker', 'display_unit_absent'):
        marker = [sample(t, reading_issue=issue) for t in (7, 7.3, 7.6)]
        assert candidates(marker)[1]['unstable_transition']['kind'] == 'screen_status'
    for bridge in (changing[:1], [sample(t, 6.3) for t in (7, 7.3, 7.6)],
                   [sample(t, 10.001) for t in (7, 7.3, 7.6)],
                   [sample(t) for t in (7, 7.3, 7.6)],
                   [sample(t, 5, track_id=2, reading_issue='display_unit_absent') for t in (7, 7.3, 7.6)],
                   [sample(t, reading_issue='display_unit_absent') for t in (5, 7, 9)]):
        assert candidates(bridge)[1]['separation_evidence'] == 'independence_not_proven'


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


def test_track_change_needs_geometry_and_observed_transition():
    from src.visual_candidates import silent_weighings
    first = dict(start=0, end=4, confirmed_at=3, display_reading_timestamp=4,
                 value_g=10, resolution_g=.001, unit='g', display_value='10.000')
    second = dict(first, start=6, end=10, confirmed_at=9, display_reading_timestamp=10)
    roi, other = [20, 100, 220, 150], [24, 102, 222, 152]
    before = dict(timestamp=4, track_id=1, roi=roi)
    after = dict(timestamp=10, track_id=2, roi=other)
    missing = [dict(timestamp=t, track_id=2, roi=other) for t in (5, 5.3, 5.6)]
    def get(bridge, source=after):
        return visual_candidates([first, second], readings=[before, *bridge, source], use_unstable_transitions=True)
    continued = get(missing)
    assert continued[1]['possible_continuation']['kind'] == 'compatible_platform_across_ocr_gap'
    assert len(silent_weighings(continued, missing)) == 1
    moving = [dict(row, reading_issue='display_unit_absent') for row in missing]
    assert get(moving)[1]['separation_evidence'] == 'observed_unstable_transition'
    offscreen = get(moving, dict(after, roi=[0, 250, 190, 300]))[1]
    assert offscreen['separation_evidence'] == 'independence_not_proven'
    assert 'possible_continuation' not in offscreen


def test_lcd_decimal_touching_neighbor_requires_visible_gap_pixels():
    import numpy as np
    from src.screen_profiles import lcd_digit_ink, lcd_gap_points
    gray = np.full((180, 800), 180, dtype=np.uint8)
    positions = [(180, 235), (251, 304), (323, 378)]
    gray[8:98, 186:235] = 20
    gray[87:97, 235:246] = 30
    assert lcd_gap_points(gray, 180, positions) == [1]
    gray[18:97, 310:317] = 30  # A long stroke is not a decimal.
    assert lcd_gap_points(gray, 180, positions) == [1]
    gray[2:6, :638] = 20
    ink = lcd_digit_ink(gray < 140, 180, 235)
    assert not ink[:3].any() and ink[15:85].any()
    gray[87:97, 235:246] = 180
    assert lcd_gap_points(gray, 180, positions) == []


def test_repeated_eof_reading_is_still_unconfirmed():
    from src.visual_candidates import unconfirmed_tail
    from src.reading_parser import parse_reading
    readings = [dict(parse_reading('2000.07 mg'), timestamp=i/3, stable=False,
                     confidence=.99, track_id=-1, unit_source='lcd_current_pixels') for i in range(7)]
    tail = unconfirmed_tail(readings, max_gap=.8)
    assert tail['status'] == 'insufficient_stable_evidence'
    assert tail['observed_seconds'] == 2 and tail['supporting_sample_count'] == 7
    readings[-1]['unit_source'] = 'confirmed_fixed_range'
    assert 'observed_seconds' not in unconfirmed_tail(readings, max_gap=.8)


def test_short_silent_tail_requires_separator_and_eof():
    from src.reading_parser import parse_reading
    from src.visual_candidates import confirm_silent_tail, unconfirmed_tail

    box = [0, 0, 100, 30]
    previous = dict(end=2, source_track_id=1, source_roi=box, display_unit='mg', measured_value=2.00007)
    bridge = [dict(timestamp=3+i/3, track_id=1, roi=box, reading_issue='display_unit_absent') for i in range(3)]
    samples = [dict(parse_reading('2000.07 mg'), timestamp=5+i/3, track_id=1, roi=box,
                    unit_source='lcd_current_pixels', confidence=.98) for i in range(7)]
    tail = unconfirmed_tail(samples, max_gap=.8)
    assert confirm_silent_tail(tail, [previous], bridge+samples, 7.2, .8, 1.8)['status'] == 'observed_short_tail'
    assert confirm_silent_tail(tail, [previous], samples, 7.2, .8, 1.8) is None
    assert confirm_silent_tail(tail, [previous], bridge+samples, 8.0, .8, 1.8) is None
    assert confirm_silent_tail(tail, [previous], bridge+samples, 7.2, .8, 2.1) is None
    pseudo_tail = dict(tail, source_track_id=-1)
    pseudo_previous = dict(previous, source_track_id=-1, source_roi=[500, 0, 600, 30])
    assert confirm_silent_tail(pseudo_tail, [pseudo_previous], bridge+samples, 7.2, .8, 1.8) is None
    numeric = [dict(parse_reading(text), timestamp=3+i/3, track_id=1, roi=box, confidence=.98)
               for i, text in enumerate(('1999.91 mg', '1999.80 mg', '2000.20 mg'))]
    original = dict(previous, display_decimal_places=2)
    assert confirm_silent_tail(tail, [original], numeric+samples, 7.2, .8, 1.8)[
        'unstable_transition']['kind'] == 'changing_digits'


def test_first_sustained_silent_value_ignores_later_drift():
    from src.reading_parser import parse_reading
    from src.visual_candidates import first_sustained_display

    rows = [dict(parse_reading(text + ' mg'), timestamp=index / 3,
                 track_id=1, confidence=.99, unit_source='lcd_current_pixels')
            for index, text in enumerate(['2000.04'] * 7 + ['2000.05'] * 10 + ['2000.06'] * 10)]
    sample, start = first_sustained_display(rows, 'mg', 1, 3, .8)
    assert sample is rows[16] and start == rows[7]['timestamp']
    rows[10]['unit_source'] = 'recent_same_roi'
    sample, start = first_sustained_display(rows, 'mg', 1, 3, .8)
    assert sample is rows[26] and start == rows[17]['timestamp']


def test_lcd_geometry_retry_requires_current_matching_unit():
    from unittest.mock import patch
    import numpy as np
    from src.screen_profiles import ScreenProfiles

    quad = np.float32([[11, 10], [110, 12], [109, 50], [10, 48]])
    screen = np.zeros((180, 800, 3), dtype=np.uint8)
    for unit, expected in [('mg', {'unit': 'mg'}), ('g', None), (None, None)]:
        with patch('src.screen_profiles.rectify', return_value=screen) as warp, \
             patch('src.screen_profiles.read_lcd', side_effect=[('visible', None), ('visible', {'unit': 'mg'})]), \
             patch('src.screen_profiles.unit_from_lcd', return_value=(unit, None)):
            result = ScreenProfiles.lcd_sample(None, screen, quad, True, True)
        assert warp.call_count == 2 and result.reading == expected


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
    test_same_reading_on_both_sides_of_unstable_transition()
    test_track_change_needs_geometry_and_observed_transition()
    test_lcd_decimal_touching_neighbor_requires_visible_gap_pixels()
    test_repeated_eof_reading_is_still_unconfirmed()
    test_short_silent_tail_requires_separator_and_eof()
    test_first_sustained_silent_value_ignores_later_drift()
    test_lcd_geometry_retry_requires_current_matching_unit()
    test_unit_switch_restarts_confirmation()
    test_printed_label_cannot_lock_out_larger_unitless_lcd()
    test_observed_serial_format_needs_repeated_exact_ocr()
    test_resolution_profile_preserves_high_resolution_baseline()
    test_tail_is_observation_not_a_confirmed_measurement()
    test_unit_variant_never_replaces_numeric_digits()
    print('Silent video adaptation contracts passed')
