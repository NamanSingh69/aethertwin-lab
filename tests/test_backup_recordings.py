"""tools/backup_recordings.py: a second copy without one big drive."""
import json
import pytest
from tools import backup_recordings as b


@pytest.fixture
def day(tmp_path):
    rec=tmp_path/'rec'/'walks';rec.mkdir(parents=True);(rec/'recording.json').write_text('{}')
    for k in range(6):(rec/f'chunk_{k:06d}.npz').write_bytes(bytes([k])*1000)
    small=tmp_path/'results';small.mkdir();(small/'spans.csv').write_text('a,b');(small/'node.key').write_text('secret');return rec,small


def test_the_first_named_goes_first_and_the_rest_spills_to_the_next_place(day,tmp_path,capsys):
    rec,small=day;one,two=tmp_path/'one',tmp_path/'two';room={one:3500,two:10**6}
    assert b.main([str(small),str(rec),'--to',str(one),str(two)],free=lambda p:room[p]-sum(f.stat().st_size for f in p.rglob('*') if f.is_file()),reserve=0)==0
    assert (one/'results'/'spans.csv').read_text()=='a,b' and (one/'walks'/'chunk_000000.npz').exists() and (two/'walks'/'chunk_000005.npz').exists()
    copies=[p.name for d in (one,two) for p in d.rglob('*.npz')];assert sorted(copies)==[f'chunk_{k:06d}.npz' for k in range(6)]
    assert not list(tmp_path.glob('*/results/node.key'))[1:] and not (one/'results'/'node.key').exists() and 'node.key' in capsys.readouterr().out
    index=json.loads((two/b.INDEX).read_text());assert all(len(v['sha256'])==64 for v in index.values())


def test_too_little_room_is_a_failure_that_names_what_has_one_copy_only(day,tmp_path,capsys):
    rec,small=day;one=tmp_path/'one';assert b.main([str(small),str(rec),'--to',str(one)],free=lambda p:2500-sum(f.stat().st_size for f in p.rglob('*.npz')),reserve=0)==1
    assert 'ONE COPY ONLY' in capsys.readouterr().out


def test_a_second_run_copies_nothing_and_finds_a_damaged_copy(day,tmp_path,capsys):
    rec,small=day;one=tmp_path/'one';run=lambda *x:b.main([str(rec),'--to',str(one),*x]);assert run()==0
    before={p:p.stat().st_mtime_ns for p in one.rglob('*.npz')};assert run()==0 and before=={p:p.stat().st_mtime_ns for p in one.rglob('*.npz')}
    bad=one/'walks'/'chunk_000002.npz';bad.write_bytes(b'x'*1000);capsys.readouterr();assert run()==1
    assert bad.read_bytes()==b'x'*1000 and 'chunk_000002.npz' in capsys.readouterr().out  # never overwritten: the good one may be either


def test_an_interrupted_copy_is_not_taken_for_a_whole_one(day,tmp_path):
    rec,_=day;one=tmp_path/'one';(one/'walks').mkdir(parents=True);(one/'walks'/'chunk_000001.npz.part').write_bytes(b'12');assert b.main([str(rec),'--to',str(one)])==0
    assert (one/'walks'/'chunk_000001.npz').stat().st_size==1000


def test_a_place_inside_the_source_or_nothing_to_copy_is_refused(day,tmp_path):
    rec,_=day;assert b.main([str(rec),'--to',str(rec/'copy')])==2 and b.main([str(tmp_path/'no'),'--to',str(tmp_path/'x')])==2


def test_the_original_is_never_taken_for_its_own_copy(day,tmp_path):
    rec,_=day;assert b.main([str(rec),'--to',str(rec.parent)])==2 and not (rec.parent/b.INDEX).exists()


def test_a_dead_place_does_not_stop_the_others_and_a_missing_folder_not_the_rest(day,tmp_path,capsys):
    rec,small=day;one,two=tmp_path/'one',tmp_path/'two'
    def free(p):
        if p==one:raise OSError('stick pulled')
        return 10**9
    assert b.main([str(small),str(tmp_path/'never_built'),str(rec),'--to',str(one),str(two)],free=free)==1  # 1: the missing folder is named, all else is copied
    assert len(list(two.rglob('*.npz')))==6 and 'never_built' in capsys.readouterr().out


def test_an_unreadable_old_copy_is_named_and_the_rest_goes_on(day,tmp_path,monkeypatch,capsys):
    rec,_=day;one=tmp_path/'one';assert b.main([str(rec),'--to',str(one)])==0;real=b.sha256
    def broken(p):
        if p==one/'walks'/'chunk_000003.npz':raise OSError('bad sector')
        return real(p)
    monkeypatch.setattr(b,'sha256',broken);(rec/'new.npz').write_bytes(b'1');assert b.main([str(rec),'--to',str(one)])==1
    assert (one/'walks'/'new.npz').exists() and 'chunk_000003.npz' in capsys.readouterr().out


def test_a_share_that_drops_out_does_not_stop_the_other_place(day,tmp_path,monkeypatch):
    rec,_=day;one,two=tmp_path/'one',tmp_path/'two';real=type(one).exists
    def exists(self,**k):
        if one in self.parents:raise OSError(64,'network name no longer available')
        return real(self,**k)
    def free(p):
        if p==one:raise OSError(64,'gone')
        return 10**9
    monkeypatch.setattr(type(one),'exists',exists);b.main([str(rec),'--to',str(one),str(two)],free=free);assert len(list(two.rglob('*.npz')))==6


def test_an_index_that_is_not_ours_does_not_stop_the_backup(day,tmp_path):
    rec,_=day;x=tmp_path/'stick';x.mkdir();(x/b.INDEX).write_text('[]');b.main([str(rec),'--to',str(x)],free=lambda p:10**9);assert len(list(x.rglob('*.npz')))==6


def test_the_newest_recording_goes_first(day,tmp_path):
    import os
    rec,_=day;root=rec.parent;old=root/'a_synthetic';old.mkdir();(old/'x.npz').write_bytes(b'0'*1000);os.utime(old,(1e9,1e9));one=tmp_path/'one'
    b.main([str(root),'--to',str(one)],free=lambda p:6500-sum(f.stat().st_size for f in p.rglob('*.npz')),reserve=0);assert len(list(one.rglob('chunk*')))==6 and not list(one.rglob('x.npz'))


def test_two_folders_of_one_name_do_not_mix(day,tmp_path):
    rec,_=day;other=tmp_path/'other'/'walks';other.mkdir(parents=True);assert b.main([str(rec),str(other),'--to',str(tmp_path/'x')])==2


def test_a_file_that_changed_since_is_kept_beside_the_old_copy(tmp_path,capsys):
    notes=tmp_path/'reports';notes.mkdir();(notes/'guide.json').write_text('one');drive=tmp_path/'drive';run=lambda:b.main([str(notes),'--to',str(drive)],reserve=0)
    assert run()==0;(notes/'guide.json').write_text('two');assert run()==0 and run()==0;(notes/'guide.json').write_text('three');assert run()==0
    kept=sorted(p.read_text() for p in (drive/'reports').iterdir());assert kept==['one','three','two'] and (drive/'reports/guide.json').read_text()=='one' and 'DIFFERENT' not in (out:=capsys.readouterr().out) and 'guide.v3.json' in out and 'newest' in out
    (drive/'reports/guide.json').write_text('rot');(notes/'guide.json').write_text('one');assert run()==1  # a damaged copy is still named
