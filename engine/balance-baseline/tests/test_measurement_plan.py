"""视觉称量计划无需语音；碎片、卸载、缺失与多余候选的回归。"""
from src.measurement_plan import match_plan, visual_candidates

PLAN = {"weights": [{"nominal_g": n, "range_id": str(i)} for i,n in enumerate([200,50,10])]}


def segment(at, value, duration=4):
    return dict(start=at,end=at+duration,confirmed_at=at+3,display_reading_timestamp=at+3,
        value_g=value,resolution_g=.0001,display_value=f"{value:.4f}",unit="g",
        display_decimal_places=4,confidence=.9)


def zero(at):
    return dict(timestamp=at,value_g=0,resolution_g=.0001,confidence=.9)


def test_nine_visual_measurements_without_speech():
    segments=[];readings=[]
    for i, n in enumerate([200]*3+[50]*3+[10]*3):
        segments.append(segment(i*10,n));readings.extend([zero(i*10+6),zero(i*10+7)])
    slots,candidates,warnings=match_plan(PLAN,segments,readings)
    assert len(slots)==len(candidates)==9
    assert all(r["status"]=="matched" and r["needs_review"] for r in slots)
    assert not warnings
    assert [r["timestamp"] for r in slots]==[i*10+3 for i in range(9)]


def test_fragment_without_observed_unload_is_not_another_measurement():
    slots,candidates,warnings=match_plan(PLAN,[segment(0,200),segment(8,200,duration=8)],[])
    assert len(candidates)==1 and candidates[0]["timestamp"]==11
    assert candidates[0]["episode_members"]==[1,2]
    assert sum(r["status"]=="matched" for r in slots)==1
    assert "expected_measurements_incomplete" in warnings


def test_observed_unload_separates_repeated_weight():
    slots,candidates,_=match_plan(PLAN,[segment(0,200),segment(10,200)],[zero(6),zero(7)])
    assert len(candidates)==2 and slots[1]["timestamp"]==13


def test_extra_missing_and_unknown_config_are_explicit():
    segments=[segment(i*10,200) for i in range(4)]
    readings=[zero(i*10+6) for i in range(4)]+[zero(i*10+7) for i in range(4)]
    slots,candidates,warnings=match_plan(PLAN,segments,readings)
    assert len(slots)==9 and len(candidates)==4 and "visual_group_1_extra_candidates" in warnings
    assert slots[3]["display_value"] is None
    slots,candidates,warnings=match_plan({"weights":[]},[segment(0,50)],[])
    assert len(slots)==9 and len(candidates)==1
    assert all(r["standard_value_g"] is None for r in slots)
    assert "measurement_plan_not_configured" in warnings


def test_zero_is_excluded_and_unclassified_values_do_not_merge():
    candidates=visual_candidates([segment(0,0),segment(10,2000),segment(20,9000)],[],PLAN["weights"])
    assert len(candidates)==2


def test_raw_precision_and_unit_preserved_without_tolerance_correction():
    s=segment(0,50.1);s.update(display_value="50100.00",unit="mg",display_decimal_places=2)
    slots,_,_=match_plan(PLAN,[s],[])
    assert slots[3]["display_value"]=="50100.00" and slots[3]["display_unit"]=="mg"
    assert slots[3]["measured_value"]==50.1  # association never changes the OCR number to the nominal weight


def test_unitless_exact_zero_can_separate_loads_without_inventing_units():
    readings=[dict(timestamp=t,display_value="0.00",unit=None,value_g=None,resolution_g=None,confidence=.9) for t in (6,7)]
    slots,candidates,_=match_plan(PLAN,[segment(0,200),segment(10,200)],readings)
    assert len(candidates)==2 and slots[1]["status"]=="matched"
    assert all(r["unit"] is None and r["value_g"] is None for r in readings)


def test_unitless_nonzero_or_low_confidence_does_not_prove_unloading():
    for display,score in (("0.01",.9),("0.00",.2)):
        readings=[dict(timestamp=t,display_value=display,unit=None,value_g=None,resolution_g=None,confidence=score) for t in (6,7)]
        _,candidates,_=match_plan(PLAN,[segment(0,200),segment(10,200)],readings)
        assert len(candidates)==1
