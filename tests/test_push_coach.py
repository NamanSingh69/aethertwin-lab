"""Live guidance while recording (tools/record_raw.py). Synthetic frames and loopback devices only."""
import json
import numpy as np
import pytest

from core.contracts import IMUSample,MultiModalSensorFrame
from tests.test_capture_gap import Outage
from tests.test_raw_transport import KEY,W,H,node
from tools.record_raw import Coach

OK={'cloud':.05,'imu':.01,'camera':.05}


def frame(rate_deg_s=0.,shake=.02,seed=0):
    rng=np.random.default_rng(seed);gyro=[0,0,np.radians(rate_deg_s)]
    return MultiModalSensorFrame(0,0.,np.zeros((10,7),np.float32),tuple(IMUSample(t,gyro+rng.normal(0,shake,3),[0,0,9.8]) for t in np.arange(0,.084,.004)),sweep_duration=.083)


def test_the_push_is_led_from_hold_to_go_to_hold():
    coach=Coach('mobile',60.);said=[(t,line) for t in np.arange(0,60,.5) for line in coach.lines(t,OK)]
    text=[line for _,line in said];assert len(text)==3
    assert 'HOLD STILL' in text[0] and 'GO' in text[1] and 'start mark' in text[2]
    assert said[0][0]==0 and 10<=said[1][0]<=11 and 49<=said[2][0]<=51
    assert not [line for t in np.arange(0,60,.5) for line in Coach('stationary',60.).lines(t,OK)]


def test_a_silent_stream_is_called_out_while_it_lasts_and_when_it_ends():
    coach=Coach('mobile',60.);coach.lines(20.,OK);assert not coach.lines(20.5,{**OK,'cloud':.6})
    first=coach.lines(21.,{**OK,'cloud':1.2});assert len(first)==1 and 'NO LiDAR points for 1 s' in first[0] and 'STOP' in first[0]
    assert not coach.lines(21.5,{**OK,'cloud':1.7})  # not a line every half second
    assert 'NO LiDAR points for 4 s' in coach.lines(23.5,{**OK,'cloud':4.2})[0]
    back=coach.lines(30.,OK);assert len(back)==1 and 'back' in back[0] and not coach.lines(30.5,OK)
    assert 'camera frames' in Coach('stationary',60.).lines(5.,{**OK,'camera':2.})[0]


def test_fast_turns_are_called_out_and_counted_and_vibration_is_not():
    coach=Coach('mobile',60.);coach.lines(20.,OK)
    coach.frame(frame(shake=.3));assert not coach.lines(20.5,OK)
    coach.frame(frame(75.));line=coach.lines(21.,OK);assert len(line)==1 and 'SLOWER' in line[0] and '75' in line[0]
    summary=coach.summary();assert summary['turn_rate_limit_deg_s']==60 and summary['sweeps_over_limit']==1 and summary['max_turn_rate_deg_s']==pytest.approx(75,abs=2)


@pytest.mark.parametrize('seconds,complete',[(2.5,True),(4.6,False),(60.,False)])  # the second one comes back just before the end
def test_an_outage_during_a_recording_is_announced_survived_and_reported(tmp_path,capsys,monkeypatch,seconds,complete):
    """A stream that is still silent when the recording ends makes it a failure: its last part is missing."""
    import yaml
    from core.configuration import load_config
    from tools import record_raw
    key=tmp_path/'node.key';key.write_text(KEY.hex());key.chmod(0o600);server,_=node();outage=Outage(server,'cloud',seconds)
    config=load_config('config/system_config.yaml')
    config['live'].update(capture_host='127.0.0.1',capture_port=server.address[1],capture_key_file=str(key),camera_width=W,camera_height=H,
                          capture_sync_timeout_seconds=.3,capture_sync_retries=1)
    path=tmp_path/'lab.yaml';path.write_text(yaml.safe_dump(config));out=tmp_path/'rec'
    from ingestion import raw_transport as rt
    # Counted from the recorder's own start, not from this test's: on a busy PC the start-up is slow and the stream was back too early.
    # Back at 6.2 s: after the last whole second, before the source ends at 6.5 (measured: 6.1 to 6.3 is that case).
    monkeypatch.setattr(record_raw,'Coach',lambda *a:outage.start(rt.host_monotonic()+1.6) or Coach(*a))
    try:code=record_raw.main(['--config',str(path),'--output',str(out),'--duration','6','--bringup','--allow-synthetic'])
    finally:server.close()
    report=json.loads((out/'capture_report.json').read_text());text=capsys.readouterr().out
    assert 'NO LiDAR points' in text and report['frames']>5
    if not complete:
        assert code==1 and 'last part is missing' in report['error'] and report['elapsed_s']<9
        assert seconds<60 or 'LiDAR points' in report['error'] and 'still silent' in report['error'];return
    assert code==0 and report['error'] is None
    assert [g['stream'] for g in report['stream_gaps']]==['cloud'] and report['stream_gaps'][0]['seconds']==pytest.approx(2.5,abs=.4)


def test_a_lost_link_is_not_blamed_on_the_sensor_cables():
    lines=Coach('stationary',60.).lines(5.,{'cloud':3.,'imu':3.,'camera':3.},link='reconnecting')
    assert len(lines)==1 and 'LINK to the Pi' in lines[0] and 'cable' not in lines[0]
    coach=Coach('stationary',60.);down={'cloud':3.,'imu':3.,'camera':3.};coach.lines(5.,down,link='reconnecting')
    assert coach.lines(8.,{'cloud':.3,'imu':.3,'camera':.3},link='reconnecting')==[]  # came back and dropped again at once
    assert 'link is back' in coach.lines(9.,OK)[0]
