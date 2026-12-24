"""Stopping by kill, systemd or docker must close a recording like Ctrl-C does; a crash needs a way out that exists."""
import json,os,re,signal,subprocess,sys,time
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('value',['nan','inf','0','-1'])
def test_a_duration_that_never_ends_is_refused(value,tmp_path):
    import main
    with pytest.raises(ValueError,match='--duration'):main.main(['--mode','sim','--headless',f'--duration={value}','--output',str(tmp_path)])


@pytest.mark.skipif(sys.platform=='win32',reason='Windows has no SIGTERM: a stop there ends the process at once')
def test_sigterm_closes_the_recording(tmp_path):
    from ingestion.recorder_replayer import ReplaySource
    recording=tmp_path/'rec'
    process=subprocess.Popen([sys.executable,'main.py','--mode','sim','--headless','--max-frames','500','--threads','1','--record',str(recording),'--output',str(tmp_path/'out')],
        cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        limit=time.monotonic()+120
        while not (recording/'chunk_000001.npz').exists() and process.poll() is None and time.monotonic()<limit:time.sleep(.2)
        process.send_signal(signal.SIGTERM);process.wait(60)
    finally:
        if process.poll() is None:process.kill();process.wait()
    assert not (recording/'.recording.lock').exists() and len(ReplaySource(recording))>0


def test_the_message_after_a_crash_names_a_way_out_that_works(tmp_path):
    from ingestion.recorder_replayer import FrameRecorder,ReplaySource
    from ingestion.synthetic_lab_simulator import SyntheticLabSimulator
    from core.configuration import load_config
    config=load_config(ROOT/'config/system_config.yaml');source=SyntheticLabSimulator(1,config);recorder=FrameRecorder(tmp_path/'rec',chunk_size=2)
    for _ in range(3):recorder.write(source.next_frame())  # the third is still in memory when the program dies
    source.close()
    with pytest.raises(ValueError,match=r'\.recording\.lock'):ReplaySource(tmp_path/'rec')
    (tmp_path/'rec/.recording.lock').unlink();assert len(list(ReplaySource(tmp_path/'rec')))==2


def test_readme_commands_never_write_over_shipped_files():
    tracked=set(subprocess.run(['git','ls-files'],cwd=ROOT,capture_output=True,text=True).stdout.split('\n')) if (ROOT/'.git').exists() else set(json.loads((ROOT/'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))['files'])
    text=(ROOT/'README.md').read_text(encoding='utf-8');outputs=re.findall(r'--output[ =]([^\s`]+)',text);assert outputs and tracked
    assert [o for o in outputs if o in tracked or any(t.startswith(o.rstrip('/')+'/') for t in tracked)]==[]
    assert not re.search(r'export_ground_truth_example\.py`',text)  # without --output it aims at the shipped folder


@pytest.mark.parametrize('value',[float('nan'),float('inf'),0.,-1.])
def test_the_service_refuses_an_endless_duration(value,tmp_path):
    from command_center.runtime import BrowserRuntime
    from core.configuration import load_config
    with pytest.raises(ValueError,match='duration'):BrowserRuntime(load_config(ROOT/'config/system_config.yaml'),output=tmp_path/'out',duration=value)
    assert not (tmp_path/'out').exists()
