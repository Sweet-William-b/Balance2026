"""Focused clock checks; all invented dates below are parser fixtures, not video labels."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.time_origin import resolve_time_origin, absolute_datetime, annotate_times


def spoken(text, at=5):
    return [dict(start=at, end=at+5, text=text)]


def tagged(value, key='creation_time'):
    return dict(time_tags=dict(format={key: value}, streams=[]))


def test_time_origin():
    origin = resolve_time_origin(tagged('2026-09-10T06:23:00Z'), [])
    assert origin['source'] == 'video_metadata' and origin['precision'] == 'second'
    assert absolute_datetime(origin, 47) == '2026-09-10T14:23:47+08:00'
    origin = resolve_time_origin({}, spoken('二零二六年九月十日下午两点二十三分四十七秒'))
    assert origin['precision'] == 'second' and origin['status'] == 'resolved'
    assert resolve_time_origin({}, spoken('2026-09-10 14:23:47'))['status'] == 'resolved'
    assert absolute_datetime(origin, 15) == '2026-09-10T14:23:57+08:00'
    origin = resolve_time_origin({}, spoken('2026年9月10日14:23'))
    assert origin['precision'] == 'minute' and origin['anchor_resolution_seconds'] == 60
    assert absolute_datetime(origin, 15) == '2026-09-10T14:23:10+08:00'
    assert absolute_datetime(resolve_time_origin({}, spoken('2026年9月10日下午2:23')), 5).endswith('14:23:00+08:00')
    assert absolute_datetime(resolve_time_origin({}, spoken('2026年9月10日上午12点半')), 5).endswith('00:30:00+08:00')
    assert absolute_datetime(resolve_time_origin({}, spoken('2026年9月10日14:23:47'),
                             dict(spoken_time_reference='video_start')), 10).endswith('14:23:57+08:00')
    assert absolute_datetime(resolve_time_origin(tagged('2026-09-10T15:59:58Z'), []), 5) == '2026-09-11T00:00:03+08:00'
    assert resolve_time_origin(tagged('2026:09:10 14:23:00'), [])['status'] == 'resolved'
    assert resolve_time_origin(tagged('2026-09-10T14:23'), [])['precision'] == 'minute'
    assert resolve_time_origin({}, spoken('2026年9月10日'))['status'] == 'date_only'
    assert resolve_time_origin({}, spoken('下午两点二十三分'))['status'] == 'time_only'
    for meta, speech in (({}, []), (tagged('1904-01-01T00:00:00Z'), []),
                         ({}, spoken('2026年2月30日14:23'))):
        origin = resolve_time_origin(meta, speech)
        assert origin['status'] == 'missing' and absolute_datetime(origin, 47) is None
    for speech in (spoken('2026年9月11日14:23'), spoken('2026年9月11日'), spoken('下午四点二十三分')):
        origin = resolve_time_origin(tagged('2026-09-10T06:23:00Z'), speech)
        assert origin['status'] == 'conflict' and absolute_datetime(origin, 47) is None
    assert resolve_time_origin(tagged('2026-09-10T06:23:00Z'), spoken('2026年9月11日'))['opening_spoken_date'] == '2026-09-11'
    assert resolve_time_origin(tagged('2026-09-10T06:23:00Z'), [])['opening_spoken_date'] is None
    conflict = resolve_time_origin({}, spoken('2026年9月10日') + spoken('2026年9月11日', 15))
    assert conflict['opening_spoken_date'] is None and conflict['opening_spoken_date_status'] == 'conflict'
    origin = resolve_time_origin(tagged('2026-09-10T06:23:00Z'), spoken('2026年9月10日14:23:05'))
    assert origin['status'] == 'resolved' and origin['source'] == 'opening_speech'
    # Word cutoff excludes a later date even if Whisper emits one long segment.
    words = [dict(word='2026年9月10日', start=2, end=5, probability=.9),
             dict(word='14:23:47', start=6, end=9, probability=.8),
             dict(word='2025年1月1日', start=100, end=102, probability=.9)]
    origin = resolve_time_origin({}, [dict(start=2, end=102, text='', words=words)])
    assert absolute_datetime(origin, 16) == '2026-09-10T14:23:57+08:00'
    split = spoken('2026年9月10日', 2) + spoken('下午两点二十三分', 15)
    assert absolute_datetime(resolve_time_origin({}, split), 25) == '2026-09-10T14:23:10+08:00'
    measurements = [dict(status='matched', timestamp=16, event_timestamp=15, stable_confirmed_at=14),
                    dict(status='unmatched', timestamp=50, event_timestamp=50)]
    events = [dict(timestamp=15, end_timestamp=17)]
    stable = [dict(start=11, confirmed_at=14, end=18)]
    rows = [dict(timestamp=16)]
    annotate_times(origin, measurements, events, stable, rows)
    assert measurements[0]['measurement_datetime'] == rows[0]['datetime']
    assert measurements[0]['event_datetime'] == events[0]['event_datetime']
    assert measurements[1]['measurement_datetime'] is None
    assert stable[0]['confirmed_datetime'] == measurements[0]['stable_confirmed_datetime']


def test_opening_year_scope():
    for year, text in ((2026, '2026年9月10日14:23'), (2027, '二零二七年九月十日')):
        assert resolve_time_origin({}, spoken(text))['opening_spoken_date'] == f'{year}-09-10'
    for text in ('2016年11月24日14:23', '二零二零年十一月二十四日', '2028年1月1日'):
        origin = resolve_time_origin({}, spoken(text))
        assert origin['opening_spoken_date'] is None and origin['calendar_date'] is None
        assert origin['video_start'] is None and origin['opening_spoken_date_status'] == 'out_of_range'
        assert 'opening_spoken_year_out_of_range' in origin['warnings']
        assert origin['candidates'][0]['raw_text'] == text
    origin = resolve_time_origin(tagged('2025-09-10T06:23:00Z'), spoken('2016年11月24日14:23'))
    assert origin['source'] == 'video_metadata' and origin['calendar_date'] == '2025-09-10'
    assert origin['opening_spoken_date_status'] == 'out_of_range'
    origin = resolve_time_origin({}, spoken('2026年9月10日'), {'opening_allowed_years': [2027]})
    assert origin['opening_spoken_date_status'] == 'out_of_range'


if __name__ == '__main__':
    test_time_origin()
    test_opening_year_scope()
    print('Time origin checks passed')
