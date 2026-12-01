import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from src.matcher import match_events
from src.screen_profiles import color_readout
from src.visual_candidates import silent_weighings


def test_screen_recovery_preserves_digits_and_split_mg():
    from unittest.mock import Mock, patch
    from main import retry_profile_reading
    from src.reading_parser import candidates, parse_reading

    digits = dict(text="20000.20", confidence=.98, bbox=[10, 10, 150, 62])
    m = dict(text="m", confidence=.81, bbox=[153, 41, 169, 62])
    g = dict(text="g", confidence=.98, bbox=[170, 41, 183, 63])
    assert candidates([digits, m, g])[0]["unit"] == "mg"
    assert candidates([digits, g])[0]["unit"] == "g"
    crop = np.zeros((80, 200, 3), dtype=np.uint8)
    config = dict(min_confidence=.5, unit_min_confidence=.3)
    ocr = Mock()
    for replacement, expected in (("20000.20 mg", True), ("2000.20 mg", False), ("200002.0 mg", False),
                                  ("20000.21 mg", False), ("2000020 mg", False)):
        ocr.reread_display_line.return_value = parse_reading(replacement)
        with patch("src.digit_geometry.lcd_decimal_position", return_value=5):
            result = retry_profile_reading(ocr, crop, [dict(digits, text="2000020")], config, .2, .5)
        assert (result is not None) == expected
    ocr.reread_display_line.return_value = parse_reading("200002.0 mg")
    assert retry_profile_reading(ocr, crop, [digits], config, .2, .5) is None
    ocr.reset_mock()
    ocr.reread_display_line.return_value = parse_reading("20000.20 mg")
    assert retry_profile_reading(ocr, crop, [digits], config, .2, .5, False)["unit"] == "mg"
    ocr.reread_display_line.assert_called_once()
    assert retry_profile_reading(ocr, crop, [dict(digits, text="2000020")], config, .2, .5, False) is None
    ocr.reread_display_line.assert_called_once()


def test_speech_anchor():
    def segment(start, end, text, value):
        return dict(start=start, end=end, confirmed_at=start+3, value_g=value,
                    resolution_g=.0001, display_value=text, unit="mg", confidence=.99)

    event = dict(timestamp=116, standard_value_g=50)
    config = dict(before_seconds=15, after_seconds=5, confirmation_grace_seconds=4,
                  ignore_unloaded_zero=True, zero_tolerance_digits=2,
                  max_relative_weight_difference=.5, ambiguity_margin_seconds=1,
                  speech_display_alignment_seconds=.8)
    earlier = segment(105, 108, "50000.3", 50.0003)
    spoken = segment(114, 120, "50057.3", 50.0573)
    result, = match_events([event], [earlier, spoken], config)
    assert result["display_value"] == "50057.3" and result["display_unit"] == "mg"
    assert result["measured_value"] == 50.0573
    missing, = match_events([event], [earlier], config)
    assert missing["status"] == "unmatched" and missing["display_value"] is None
    phrase = {**event, "end_timestamp": 118.8}
    late = segment(118.1, 122.0, "50057.3", 50.0573)
    aligned, = match_events([phrase], [earlier, late], config)
    assert aligned["display_value"] == "50057.3" and aligned["match_relation"] == "during_speech"
    ambiguous, = match_events([phrase], [segment(113, 117, "50000.3", 50.0003), late], config)
    assert ambiguous["status"] == "unmatched" and ambiguous["reason"] == "ambiguous_stable_intervals"


def test_color_roi_outgrows_partial_header():
    image = np.full((180, 360, 3), 50, dtype=np.uint8)
    image[20:50, 40:230] = (160, 30, 15)
    image[50:100, 17:283] = (190, 187, 190)
    image[65:92, 238:259] = 30
    sample = color_readout(image, [40, 20, 230, 50])
    assert sample.box[2] == 283


def test_long_unit_confirmation_requires_continuous_observed_digits():
    config = dict(before_seconds=15, after_seconds=5, confirmation_grace_seconds=4,
                  ignore_unloaded_zero=True, zero_tolerance_digits=2,
                  max_relative_weight_difference=.5, ambiguity_margin_seconds=1,
                  speech_display_alignment_seconds=.8, track_gray_unit_confirmation=True)
    event = dict(timestamp=10, end_timestamp=11, standard_value_g=73)
    segment = dict(start=32., confirmed_at=35., end=38., value_g=73.0003, unit="g",
                   resolution_g=.0001, display_decimal_places=4, display_value="73.0003",
                   tolerance_g=.0002, confidence=.99)
    blank = [dict(timestamp=i/2, track_id=-1, reading_issue="display_unit_absent",
                  unitless_display_value="73.0002") for i in range(20, 64)]
    lit = [dict(timestamp=i/2, track_id=-1, display_value="73.0003", unit="g",
                value_g=73.0003, resolution_g=.0001, unit_source="lcd_current_pixels")
           for i in range(64, 77)]
    result, = match_events([event], [segment], config, blank + lit)
    assert result["status"] == "matched" and result["match_relation"] == "after_speech"
    assert result["display_value"] == "73.0003" and result["display_reading_timestamp"] == 35.
    assert result["unit_confirmation_bridge"]["unitless_sample_count"] == 44
    for change in (dict(track_id=-2), dict(unitless_display_value="0.0000"),
                   dict(unitless_display_value="73.000"), dict(reading_issue="reading_missing")):
        broken = blank[:10] + [{**blank[10], **change}] + blank[11:] + lit
        result, = match_events([event], [segment], config, broken)
        assert result["status"] == "unmatched"
    result, = match_events([event], [segment], config, blank[:10] + blank[11:] + lit)
    assert result["status"] == "unmatched"
    result, _ = match_events([event, {**event, "timestamp": 34, "end_timestamp": 35}],
                             [segment], config, blank + lit)
    assert result["status"] == "unmatched"


def test_spoken_display_precedes_segment_end():
    config = dict(before_seconds=15, after_seconds=5, confirmation_grace_seconds=4,
                  ignore_unloaded_zero=True, zero_tolerance_digits=2,
                  max_relative_weight_difference=.5, ambiguity_margin_seconds=1,
                  speech_display_alignment_seconds=.8)
    event = dict(timestamp=10, end_timestamp=11, standard_value_g=2)
    segment = dict(start=9, confirmed_at=12, end=14, value_g=2.00005, unit="mg",
                   resolution_g=.00001, display_decimal_places=2, display_value="2000.05",
                   tolerance_g=.00002, display_reading_timestamp=14,
                   display_unit_source="recent_same_roi", confidence=.99)
    samples = [dict(timestamp=i/2, track_id=-1, unit="mg", resolution_g=.00001,
                    display_decimal_places=2, value_g=2.00003 if i <= 22 else 2.00005,
                    display_value="2000.03" if i <= 22 else "2000.05",
                    unit_source="lcd_current_pixels" if i <= 22 else "recent_same_roi")
               for i in range(18, 29)]
    result, = match_events([event], [segment], config, samples)
    assert result["display_value"] == "2000.03" and result["display_reading_timestamp"] == 11
    assert result["display_unit_source"] == "lcd_current_pixels"
    no_source, = match_events([event], [segment], config,
                              [{k: v for k, v in sample.items() if k != "unit_source"}
                               for sample in samples])
    assert no_source["display_unit_source"] is None
    fallback, = match_events([event], [segment], config, samples[-1:])
    assert fallback["display_selection_fallback"] == "stable_segment_representative"
    assert fallback["display_reading_timestamp"] == 14
    assert fallback["display_unit_source"] == "recent_same_roi"


def test_silent_separation_and_unknown_standard():
    def candidate(i, value, separation):
        return dict(candidate_id=str(i), end=i*10, source_track_id=1,
                    separation_evidence=separation, measured_value=value,
                    display_value=str(value), display_unit="g", display_reading_timestamp=i*10-1)

    candidates = [candidate(1, 7.2, "first_visible_candidate"),
                  candidate(2, 15.1, "observed_unload"), candidate(3, 39.3, "observed_unload")]
    readings = [dict(timestamp=c["end"]+offset, track_id=1, value=0, value_g=0, confidence=.9)
                for c in candidates for offset in (1, 1.4)]
    results = silent_weighings(candidates, readings)
    assert [r["band"] for r in results] == ["low", "mid", "high"]
    assert all(r["standard_value_g"] is None for r in results)
    candidates[1]["separation_evidence"] = "independence_not_proven"
    results = silent_weighings(candidates, readings)
    assert len(results) == 2 and results[0]["status"] == "needs_review"
    assert results[0]["measured_value"] is None
    open_platform, = silent_weighings(candidates[:1], [])
    assert open_platform["status"] == "observed_platform" and open_platform["measured_value"] == 7.2
    assert open_platform["selected_candidate_id"] is None and open_platform["band"] is None


if __name__ == "__main__":
    test_screen_recovery_preserves_digits_and_split_mg()
    test_speech_anchor()
    test_color_roi_outgrows_partial_header()
    test_long_unit_confirmation_requires_continuous_observed_digits()
    test_spoken_display_precedes_segment_end()
    test_silent_separation_and_unknown_standard()
    print("Screen and speech contracts passed")
