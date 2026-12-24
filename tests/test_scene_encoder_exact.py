"""The live service encodes every snapshot on its own thread, which shares the interpreter lock with the frame loop: on
the parked bench that thread was most of the "localization" time (reports/gpu/2026-12_frame_loop.md). The encoder now
converts arrays without a Python object per value; every packet and every scene must stay byte for byte the same.
Oracle: verbatim copies of the code before the change."""
import json,sys
from dataclasses import asdict,is_dataclass,replace
import math
import numpy as np
import pytest
import command_center.protocol as protocol
from command_center.protocol import MAX_HEADER,MAX_PACKET,PREFIX,DTYPES,SHAPES,SceneAccumulator,SceneEncoder
from core.contracts import OrientedGeofence3D,SemanticClass,TrackedEntity3D,TwinMasterFrameState
from visualization import websocket_broadcaster as broadcaster
from visualization.websocket_broadcaster import _traffic_message,frame_message


# ---- verbatim copies of the code before the change: the oracles ----
def old_json_value(value):
    if isinstance(value,np.ndarray): return old_json_value(value.tolist())
    if isinstance(value,np.generic): return old_json_value(value.item())
    if isinstance(value,float) and not math.isfinite(value): return None
    if isinstance(value,dict): return {str(k):old_json_value(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)): return [old_json_value(v) for v in value]
    if is_dataclass(value): return old_json_value(asdict(value))
    return value


def old_floor_message(state,max_samples):
    points=np.asarray(state.floor_grid_points); risk=np.asarray(state.floor_risk_values)
    colors=np.asarray(state.floor_risk_colors); n=len(points)
    if len(risk)!=n or len(colors)!=n: raise ValueError("Floor-risk arrays must be aligned")
    stride=max(1,int(np.ceil(n/max_samples)))
    indices=np.array([start+int(np.argmax(risk[start:start+stride])) for start in range(0,n,stride)],dtype=np.int64)
    return {"centers":points[indices],"risk":risk[indices],"colors":colors[indices],
            "source_indices":indices,"source_count":n,"source_block_size":stride,
            "sampling":"peak_risk_per_source_block","source_peak_risk":float(risk.max()) if n else None}


def old_frame_message(state,max_voxels=20000,max_floor_samples=4096,max_traffic_cells=4096):
    if min(max_voxels,max_floor_samples,max_traffic_cells)<1: raise ValueError("Telemetry limits must be positive")
    n=len(state.voxel_centers); stride=max(1,int(np.ceil(n/max_voxels)))
    tracks=[]
    for ent in state.entities:
        tracks.append({"track_id":ent.track_id,"semantic_class":int(ent.semantic_class),
                       "semantic_name":ent.semantic_class.name,"class_probs":ent.class_probs,
                       "confidence":ent.confidence,"position":ent.position,"velocity":ent.velocity,
                       "acceleration":ent.acceleration,"obb_corners":ent.obb_corners,
                       "eigen_invariants":ent.eigen_invariants,"covariance":ent.covariance,
                       "speed":ent.speed,"heading_rad":ent.heading_rad,"member_count":len(ent.member_points),
                       "state_kind":ent.state_kind,"last_observed_timestamp":ent.last_observed_timestamp,
                       "measurement_age_seconds":None if ent.last_observed_timestamp is None else max(0.,state.timestamp-ent.last_observed_timestamp),
                       "predicted_trajectory":ent.predicted_trajectory,"ttc_seconds":ent.ttc_seconds,
                       "ttc_status":"collision_predicted" if np.isfinite(ent.ttc_seconds) else "no_collision",
                       "breached_geofences":ent.breached_geofence_names})
    from hardware_halo import halo_state
    result={"schema_version":1,"message_type":"twin.frame","frame_id":state.frame_id,
            "timestamp":state.timestamp,"units":{"length":"m","time":"s","velocity":"m/s"},
            "coordinate_frame":"world_z_up","fps":state.fps,"sensor_pose_world":state.sensor_pose_world,
            "identity":{"lab_id":state.lab_id,"rig_id":state.rig_id,"map_revision":state.map_revision,
                        "calibration_id":state.calibration_id},
            "source_mode":state.source_mode if state.source_mode!='unspecified' else state.diagnostics.get('source_mode','unspecified'),
            "processed_at_unix":state.processed_at_unix,"validity":state.validity,
            "halo":halo_state(state,**state.diagnostics.get('halo_options',{})),
            "tracks":tracks,"geofences":state.geofences,"alerts":state.active_alerts,
            "voxels":{"centers":state.voxel_centers[::stride],"colors":state.voxel_colors[::stride],
                      "flow":state.voxel_flow_vectors[::stride],"sampling_stride":stride,"source_count":n},
            "floor_risk":old_floor_message(state,max_floor_samples),
            "traffic_heatmap":_traffic_message(state,max_traffic_cells),
            "path":state.planned_safe_path,"trajectory_status":state.trajectory_status,
            "diagnostics":state.diagnostics}
    return old_json_value(result)


def old_encode_packet(metadata,sections):
    header=dict(metadata);directory=[];parts=[];offset=0
    if set(sections)-SHAPES.keys():raise ValueError('Unknown binary section')
    for name,value in sections.items():
        kind='<i4' if name in ('voxels.keys','voxels.deleted') else ('<f8' if name=='path' else '<f4')
        array=np.ascontiguousarray(value,dtype=DTYPES[kind])
        if array.ndim!=SHAPES[name]:raise ValueError(f'Invalid {name} dimensions')
        if array.ndim==2 and name!='traffic_heatmap.values' and array.shape[1]!=(6 if name=='gemini_inlay' else 3):
            raise ValueError(f'Invalid {name} columns')
        if not np.isfinite(array).all():raise ValueError(f'Nonfinite {name}')
        padding=(-offset)%8
        if padding:parts.append(bytes(padding));offset+=padding
        data=array.tobytes()
        directory.append({'name':name,'dtype':kind,'shape':list(array.shape),'offset':offset,'length':len(data)})
        parts.append(data);offset+=len(data)
    header['protocol_version']=2;header['sections']=directory
    data=json.dumps(old_json_value(header),allow_nan=False,separators=(',',':')).encode('utf-8')
    if len(data)>MAX_HEADER:raise ValueError('Scene header exceeds limit')
    start=PREFIX.size+len(data);padding=(-start)%8
    if start+padding+offset>MAX_PACKET:raise ValueError('Scene packet exceeds limit')
    return PREFIX.pack(b'ATWN',2,0,len(data))+data+bytes(padding)+b''.join(parts)


class OldEncoder(SceneEncoder):
    def __init__(self,*a,**k):super().__init__(*a,**k);self.previous={}
    def encode(self,state,now):
        full_scene=old_frame_message(state,max_voxels=self.max_voxels)
        scene=dict(full_scene)
        for name in ('voxels','floor_risk','traffic_heatmap'):scene[name]=dict(full_scene[name])
        sections={}
        for section in ('voxels','floor_risk','traffic_heatmap'):
            names={'voxels':('centers','colors','flow'),'floor_risk':('centers','risk','colors'),
                   'traffic_heatmap':('values',)}[section]
            for name in names:
                value=scene[section].pop(name)
                shape=(-1,3) if name in ('centers','colors','flow') else (-1,)
                array=np.asarray(value,dtype=np.float32)
                if section!='traffic_heatmap':array=array.reshape(shape)
                sections[f'{section}.{name}']=array
        sections['path']=np.asarray(scene.pop('path') or [],dtype=np.float64).reshape(-1,3)
        inlay=state.gemini_inlay_points
        if inlay is not None:
            stride=max(1,int(np.ceil(len(inlay)/5000)))
            sections['gemini_inlay']=np.asarray(inlay[::stride],np.float32)
            scene['gemini_inlay']={'source_count':len(inlay),'sampling_stride':stride}
        centers=sections['voxels.centers'];raw_keys=np.floor(centers.astype(float)/self.voxel_size)
        if np.any(np.abs(raw_keys)>np.iinfo(np.int32).max):raise ValueError('Voxel key overflow')
        keys=raw_keys.astype(np.int32)
        _,selection=np.unique(keys,axis=0,return_index=True);selection.sort();keys=keys[selection]
        for name in ('centers','colors','flow'):sections['voxels.'+name]=sections['voxels.'+name][selection]
        sections['voxels.keys']=keys;scene['voxels']['voxel_size']=self.voxel_size
        # Inspector payloads are deliberately bounded independently of algorithms.
        scene['track_source_count']=len(scene['tracks']);scene['tracks']=scene['tracks'][:256]
        self.sequence+=1
        metadata={'kind':'keyframe','sequence':self.sequence,'base_sequence':None,'stream_id':self.stream_id,
                  'sent_at_unix':now,'scene':scene}
        keyframe=old_encode_packet(metadata,sections)
        current={tuple(key):(sections['voxels.centers'][i].tobytes()+sections['voxels.colors'][i].tobytes()+
                             sections['voxels.flow'][i].tobytes()) for i,key in enumerate(keys)}
        identity=(state.lab_id,state.rig_id,state.map_revision,state.calibration_id,state.source_mode)
        force=self.previous_identity!=identity or (self.sequence-1)%self.keyframe_interval==0
        if force:incremental=keyframe
        else:
            selected=np.array([i for i,key in enumerate(keys) if self.previous.get(tuple(key))!=current[tuple(key)]],dtype=np.int64)
            delta=dict(sections)
            for name in ('keys','centers','colors','flow'):delta['voxels.'+name]=sections['voxels.'+name][selected]
            delta['voxels.deleted']=np.asarray([key for key in self.previous if key not in current],np.int32).reshape(-1,3)
            incremental=old_encode_packet({**metadata,'kind':'delta','base_sequence':self.sequence-1},delta)
        self.previous=current;self.previous_identity=identity
        return keyframe,incremental,full_scene
# ---- end of oracles ----


def entity(rng,i,ttc):
    center=rng.uniform(-3,3,3);corners=center+rng.uniform(-1,1,(8,3))
    return TrackedEntity3D(i,SemanticClass(i%7),np.full(7,1/7),1/7,center,rng.normal(size=3),np.zeros(3),np.zeros(3),1.,.3,corners.min(0),corners.max(0),corners,
        rng.normal(size=(5,3)),rng.normal(size=10),ttc,rng.normal(size=(11,3)),False,('Zone',) if i%2 else (),np.eye(9),None if i%3 else 4.,'measurement_updated')


def states(seed,count,voxels=1400,floor=5040,spread=8.,tracks=3,scale=1.):
    """Successive snapshots: most voxels stay, some move, vanish, appear, change by one bit or share a cell."""
    rng=np.random.default_rng(seed);base=(rng.uniform(-spread,spread,(voxels,3))*scale).astype(np.float32);flow=np.zeros((voxels,3),np.float32)
    grid=np.stack(np.meshgrid(np.arange(floor//63 if floor else 0),np.arange(63)),-1).reshape(-1,2)[:floor]*.25;floor=len(grid)
    for k in range(count):
        base=base.copy();flow=flow.copy()
        if voxels:
            moved=rng.integers(0,voxels,voxels//20+1);base[moved]=(rng.uniform(-spread,spread,(len(moved),3))*scale).astype(np.float32)
            nudged=rng.integers(0,voxels,3);flow[nudged,0]=np.nextafter(flow[nudged,0],np.float32(1));flow[nudged,1]=-0.
        keep=rng.random(voxels)>.03;colors=np.repeat(rng.random((1,3)),voxels,0) if k%4==0 else np.full((voxels,3),.5)
        risk=np.round(rng.random(floor),1)  # many ties: the first peak of a block counts
        yield TwinMasterFrameState(k,k*.1+.1,10.,np.eye(4),tuple(entity(rng,i,np.inf if i%2 else 1.5) for i in range(tracks)),base[keep],colors[keep],flow[keep],
            np.c_[grid,np.full(floor,.08)],risk,np.repeat(risk[:,None],3,1),rng.random((72,70)),(OrientedGeofence3D('Zone',np.zeros(3),np.eye(3),np.ones(3)),),
            rng.normal(size=(4,3)) if k%2 else None,rng.random((12000,6)) if k%3==0 else None,('[LOCALIZATION] é',),
            {'processing_ms':12.5,'nested':{'array':np.arange(6.).reshape(2,3),'none':None,'flag':np.bool_(True),'text':'ü'},'ages':[.5,np.float32(.1),float('inf')],'halo_options':{}},
            source_mode='replay',map_revision='a' if k<5 else 'b',processed_at_unix=1000.+k,validity={'observations':True})


CASES={'live':{},'empty':dict(voxels=0,floor=0,tracks=0),'one':dict(voxels=1,floor=63),'dense cells':dict(voxels=3000,spread=.8),'many tracks':dict(voxels=50,tracks=260),
       'sampled':dict(voxels=1400,floor=20160),'keys too far apart to pack':dict(voxels=300,scale=4e7)}


@pytest.mark.parametrize('case',CASES)
def test_packets_and_scenes_are_byte_for_byte_those_of_the_old_encoder(case,monkeypatch):
    monkeypatch.setattr(protocol.time,'time',lambda:1234.5)
    new=SceneEncoder(max_voxels=1000 if case=='sampled' else 20000,keyframe_interval=6);old=OldEncoder(max_voxels=new.max_voxels,keyframe_interval=6);old.stream_id=new.stream_id
    client=SceneAccumulator();deltas=0
    for state in states(len(case),9,**CASES[case]):
        a=new.encode(state);keyframe,incremental,scene=old.encode(state,1234.5)
        same=a.keyframe==keyframe and a.incremental==incremental;assert same,state.frame_id
        same=json.dumps(a.scene)==json.dumps(scene);assert same  # as a flag: pytest would diff megabytes of text
        assert a.scene is a.scene
        deltas+=incremental!=keyframe;client.apply(a.incremental)
    assert deltas>=5


def test_frame_message_is_unchanged_for_its_other_readers(monkeypatch):
    monkeypatch.setattr(protocol.time,'time',lambda:1234.5)  # the halo age reads the clock
    for state in states(3,4):
        same=json.dumps(frame_message(state))==json.dumps(old_frame_message(state));assert same,state.frame_id
    values=[np.array([1.,np.nan,-np.inf]),np.array(2.5),np.array(3),np.array([True]),np.array(['a']),np.zeros((0,3)),np.array([[None,1.]],object),np.float32(np.nan),(1,{2:np.arange(3)})]
    assert json.dumps([broadcaster._json_value(v) for v in values])==json.dumps([old_json_value(v) for v in values])


def test_encoding_a_live_sized_snapshot_runs_no_python_per_voxel():
    """Python calls made on the encoder thread are time taken from the frame loop. Before: about 106,000 a snapshot."""
    encoder=SceneEncoder();snapshots=list(states(1,3));encoder.encode(snapshots[0]);calls=[0]
    def count(frame,event,argument):calls[0]+=event=='call'
    encoded=[]
    sys.setprofile(count)
    try:
        for state in snapshots[1:]:encoded.append(encoder.encode(state))
    finally:sys.setprofile(None)
    assert calls[0]/2<4000,calls
    assert encoded[-1].incremental!=encoded[-1].keyframe
