"""The dynamic map applies the evidence of a frame on arrays when every tile it touches is resident (a parked run: always),
instead of one Python callback per cell. Unlike the reverted C25 the values stay in arrays between frames; the per-cell
lists of a tile are brought up to date when somebody reads them. Oracle: verbatim copies of the code before; every value,
byte count, counter, cell order and written tile must be identical."""
from collections import OrderedDict
from itertools import chain
from pathlib import Path
import math,sqlite3,sys
import numpy as np
import pytest
from slam_and_twin.log_odds_octomap import _DecayFactors
from slam_and_twin.tiled_map import DiskBackedVoxelMap,DiskTileStore

RECORDING=Path.home()/'aethertwin_rec'/'wifi_stationary_60s'


# ---- verbatim copies of the code before the change: the oracles ----
class OldStore(DiskTileStore):
    def _trim(self,exclude=None):
        while len(self.cache)>self.max_resident_tiles or self.resident_bytes>self.max_resident_bytes:
            candidate=next((key for key in self.cache if key!=exclude),None)
            page=self.cache[candidate];self._write(candidate,page);self.resident_bytes-=page['bytes'];del self.cache[candidate];self.evictions+=1
        self.peak_resident_bytes=max(self.peak_resident_bytes,self.resident_bytes)

    def get_many(self,keys):
        coords,groups=self._groups(keys);values=np.zeros((len(coords),self.value_width),float);known=np.zeros(len(coords),bool)
        with self.lock:
            for tile,selected in groups:
                if tile in self.cache:
                    # One tolist() per tile instead of a numpy row index and int() per key; same keys, same floats.
                    self.cache.move_to_end(tile);get=self.cache[tile]['data'].get
                    found=[(index,value) for index,value in zip(selected.tolist(),map(get,map(tuple,coords[selected].tolist()))) if value is not None]
                    if found:rows,stored=zip(*found);rows=list(rows);values[rows]=stored;known[rows]=True
                else:
                    stored,rows=self._read_arrays(tile);self.streamed_reads+=1
                    if not len(stored):continue
                    local=stored%self.tile_size;flat=(local[:,0]*self.tile_size+local[:,1])*self.tile_size+local[:,2]
                    lookup=np.full(self.tile_size**3,-1,np.int32);lookup[flat]=np.arange(len(stored),dtype=np.int32)
                    requested=coords[selected]%self.tile_size;ids=(requested[:,0]*self.tile_size+requested[:,1])*self.tile_size+requested[:,2]
                    locations=lookup[ids];valid=locations>=0
                    values[selected[valid]]=rows[locations[valid]];known[selected[valid]]=True
        return values,known

    def update_many(self,keys,update):
        if self.readonly:raise TypeError('Tile store is read-only')
        coords,groups=self._groups(keys);width=self.value_width;getsizeof=sys.getsizeof;isfinite=math.isfinite;item_bytes=self._item_bytes
        cache=self.cache;max_tiles=self.max_resident_tiles;max_bytes=self.max_resident_bytes
        with self.lock:
            for tile,selected in groups:
                page=self._page(tile);data=page['data']
                # Python-int indices and key tuples from one tolist() per tile (equal to the old int()/map(int) values).
                for index,row in zip(selected.tolist(),coords[selected].tolist()):
                    key=tuple(row);old=data.get(key)
                    value=update(index,key,None if old is None else old.copy())
                    try:new=list(map(float,value))
                    except (TypeError,ValueError) as error:raise ValueError('Invalid tile callback value') from error
                    if len(new)!=width or not all(map(isfinite,new)):raise ValueError('Invalid tile callback value width/finiteness')
                    if old is None:before=getsizeof(data);data[key]=new;delta=getsizeof(data)-before+item_bytes(key,new);self.count+=1
                    # Overwriting an existing key never resizes a dict, so its size term is 0; _replaced_bytes inlined.
                    else:data[key]=new;delta=getsizeof(new)-getsizeof(old) if len(new)==len(old) else item_bytes(key,new)-item_bytes(key,old)
                    page['bytes']+=delta;self.resident_bytes+=delta;page['dirty']=True
                    # _trim only when a budget is exceeded (otherwise it would only raise the peak), as after EACH assignment before.
                    if len(cache)>max_tiles or self.resident_bytes>max_bytes:self._trim(exclude=tile)
                    elif self.resident_bytes>self.peak_resident_bytes:self.peak_resident_bytes=self.resident_bytes


class OldMap(DiskBackedVoxelMap):
    def __init__(self,path,*a,**k):
        super().__init__(path,*a,**k);store=self.cells;store.__class__=OldStore

    def _apply_evidence(self,free,hits,penetrations):
        free=list(free);keys=free+list(hits);boundary=len(free)
        t=self.timestamp;decay=_DecayFactors(self.decay_rate,t);minimum=self.minimum;maximum=self.maximum
        def apply(index,key,old):
            previous=0. if old is None else old[0]*decay[old[2]]
            if index<boundary:return [max(minimum,previous-.4),0.,t]
            perm=penetrations[key] if old is None else .7*old[1]+.3*penetrations[key]
            return [min(maximum,previous+hits[key]),perm,t]
        # An int64 (N,3) array instead of a tuple list: _groups converts the same coordinates either way.
        self.cells.update_many(np.fromiter(chain.from_iterable(keys),np.int64,3*len(keys)).reshape(-1,3),apply)
# ---- end of oracles ----


COUNTERS=('count','resident_bytes','peak_resident_bytes','evictions','page_reads','page_writes','streamed_reads')


def rows(store):
    with sqlite3.connect(store.path/'tiles.sqlite') as conn:return conn.execute('SELECT * FROM tiles ORDER BY x,y,z').fetchall()


def same_counters(new,old):
    assert [getattr(new.cells,k) for k in COUNTERS]==[getattr(old.cells,k) for k in COUNTERS]
    assert [(tile,page['dirty'],page['bytes']) for tile,page in new.cells.cache.items()]==[(tile,page['dirty'],page['bytes']) for tile,page in old.cells.cache.items()]
    a,b=[{k:v for k,v in m.cells.statistics().items() if k!='cell_array_bytes'} for m in (new,old)];assert a==b  # that one is new


def same_cells(new,old):
    same_counters(new,old)
    same=[list(p['data'].items()) for p in new.cells.cache.values()]==[list(p['data'].items()) for p in old.cells.cache.values()];assert same
    for page in new.cells.cache.values():assert page['bytes']==sys.getsizeof(page['data'])+sum(new.cells._item_bytes(k,v) for k,v in page['data'].items())


def same_reads(new,old,points):
    for a,b in zip(new.query(points,return_known=True),old.query(points,return_known=True)):assert a.dtype==b.dtype and np.array_equal(a,b)
    keys=np.floor(points/new.voxel_size).astype(np.int64)
    for a,b in zip(new.cells.get_many(keys),old.cells.get_many(keys)):assert np.array_equal(a,b)


def cloud(rng,n,spread):
    pts=np.zeros((n,7),np.float32);pts[:,:3]=rng.normal(0,spread,(n,3))+rng.normal(0,.3,3);pts[:,3]=rng.random(n)
    pts[:,5]=rng.integers(1,3,n);pts[:,4]=np.minimum(pts[:,5],rng.integers(0,3,n));return pts


# resident: like the live map. The others also evict, reload, exceed the byte budget or clamp.
CASES={'resident':(dict(voxel_size=.18,decay_rate=.98,max_age=1.),dict(max_resident_tiles=300)),
       'clamped':(dict(voxel_size=.3,decay_rate=.999,min_log_odds=-1,max_log_odds=1.2,max_age=2.),dict(tile_size=8,max_resident_tiles=900)),
       'evicting':(dict(voxel_size=.18,decay_rate=.98,max_age=.6),dict(tile_size=16,max_resident_tiles=30)),
       'few bytes':(dict(voxel_size=.18,decay_rate=.98,max_age=1.),dict(tile_size=16,max_resident_tiles=64,max_resident_bytes=5_000_000))}


@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('echoes',[False,True])
def test_evidence_reads_deletes_and_files_are_identical(tmp_path,case,echoes):
    settings,budgets=CASES[case];rng=np.random.default_rng(len(case));pair=[cls(tmp_path/name,**settings,**budgets) for cls,name in ((DiskBackedVoxelMap,'new'),(OldMap,'old'))]
    new,old=pair;t=0.;on_arrays=0
    try:
        for step in range(70):
            t+=float(rng.choice([.1,.16,.3,.01]));pts=cloud(rng,int(rng.integers(1,500)),1.2);origin=rng.normal(0,.1,3)
            extra=dict(beam_ids=np.arange(len(pts))//2,return_metadata_valid=True) if echoes else {}
            for m in pair:m.voxelize_and_update(pts,timestamp=t,origin=origin,return_state=False,**extra)
            on_arrays+=any(getattr(p,'ahead',False) for p in new.cells.cache.values())
            same_counters(new,old)
            if step%3==0:same_reads(new,old,rng.uniform(-4,4,(600,3)))
            if step%9==4:same_cells(new,old)
            if step%13==5:  # other writers between two frames
                key=next(iter(old.cells.cache.values()))['data'];key=next(iter(key))
                for m in pair:m.cells[key]=[.5,.1,t];del m.cells[key];m.cells[key]=[.25,.2,t]
                extra_keys=rng.integers(-9,9,(80,3))
                for m in pair:m.cells.update_many(extra_keys,lambda i,k,v:[(0. if v is None else v[0])+i*1e-3,.5,t])
            if step%17==8:
                a,b=[[(tile,c.tolist(),v.tolist()) for tile,c,v in m.cells.iter_tiles()] for m in pair];same=a==b;assert same
                assert np.array_equal(new.occupied_points(),old.occupied_points()) and np.array_equal(new.free_points(),old.free_points())
            if step%19==11:
                for m in pair:m.flush()
                assert rows(new.cells)==rows(old.cells)
        assert on_arrays>(1 if case=='few bytes' else 10),on_arrays  # near the byte budget most frames take the old path
        assert (old.cells.evictions>0)==(case in ('evicting','few bytes'))
    finally:
        for m in pair:m.close()
    assert rows(new.cells)==rows(old.cells)


def test_a_map_that_stops_being_finite_fails_as_before(tmp_path):
    new,old=DiskBackedVoxelMap(tmp_path/'new',.18),OldMap(tmp_path/'old',.18);rng=np.random.default_rng(1)
    try:
        for t in (.1,.2,float('nan')):
            pts=cloud(rng,200,1.);failed=[]
            for m in (new,old):
                try:m.voxelize_and_update(pts,timestamp=t,return_state=False)
                except ValueError as error:failed.append(str(error))
            assert len(set(failed))==len(failed)//2;same_cells(new,old)
    finally:
        for m in (new,old):m.close()


def test_a_subclass_with_its_own_evidence_rule_keeps_it(tmp_path):
    class Counting(DiskBackedVoxelMap):
        seen=0
        def _apply_evidence(self,free,hits,penetrations):self.seen+=1;super()._apply_evidence(free,hits,penetrations)
    m=Counting(tmp_path/'m',.18)
    try:
        for t in (.1,.2):m.voxelize_and_update(cloud(np.random.default_rng(1),200,1.),timestamp=t,return_state=False)
        assert m.seen==2
    finally:m.close()


def test_a_settled_frame_makes_no_python_call_per_cell(tmp_path):
    """Before: more than one call per touched cell (about 9,400 on a real L2 frame)."""
    m=DiskBackedVoxelMap(tmp_path/'m',.18,.98,max_age=30.,max_resident_tiles=128);rng=np.random.default_rng(2);pts=cloud(rng,3000,2.);calls=[0]
    def count(frame,event,argument):calls[0]+=event=='call'
    try:
        for t in (.1,.2):m.voxelize_and_update(pts,timestamp=t,return_state=False)
        cells=len(m.cells);sys.setprofile(count)
        try:m.voxelize_and_update(pts,timestamp=.3,return_state=False)
        finally:sys.setprofile(None)
    finally:m.close()
    assert cells>4000 and calls[0]<1000,(cells,calls)


@pytest.mark.skipif(not RECORDING.exists(),reason='real bench recording not on this machine')
def test_real_l2_sweeps_are_identical(tmp_path):
    from ingestion.recorder_replayer import ReplaySource
    from core.se3_math import transform_points
    pair=[cls(tmp_path/name,.18,.98,max_age=2.,max_resident_tiles=128,max_resident_bytes=67108864) for cls,name in ((DiskBackedVoxelMap,'new'),(OldMap,'old'))];source=ReplaySource(RECORDING)
    try:
        for k,frame in zip(range(60),iter(source)):
            pose=frame.sensor_pose_world;pts=frame.lidar_points.copy();pts[:,:3]=transform_points(pose,pts[:,:3])
            for m in pair:m.voxelize_and_update(pts,timestamp=frame.timestamp,origin=pose[:3,3],beam_ids=frame.beam_ids,return_metadata_valid=frame.return_metadata_valid,return_state=False)
            same_counters(*pair)
            if k%4==0:same_reads(*pair,pts[:,:3].astype(float))
            if k%20==19:same_cells(*pair)
    finally:
        source.close()
        for m in pair:m.close()
    assert rows(pair[0].cells)==rows(pair[1].cells)
