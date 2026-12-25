"""Versioned, bounded NPZ chunks. JSON metadata; never pickle sensor recordings."""
from dataclasses import asdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,os
import hashlib
import numpy as np
from core.contracts import MultiModalSensorFrame,IMUSample,SensorCapabilities,CameraCalibration
from dataclasses import replace
from collections.abc import Sequence
from pathlib import PureWindowsPath
import zipfile


def validate_manifest(manifest):
    if not isinstance(manifest,dict) or manifest.get('schema_version')!=1:
        raise ValueError('Unsupported recording version')
    count=manifest.get('frame_count');chunks=manifest.get('chunks')
    if type(count) is not int or count<0 or not isinstance(chunks,list):
        raise ValueError('Invalid recording frame/chunk count')
    names=set();total=0
    for chunk in chunks:
        if not isinstance(chunk,dict):raise ValueError('Invalid recording chunk entry')
        name=chunk.get('file');size=chunk.get('frames')
        if (not isinstance(name,str) or not name or Path(name).name!=name
            or PureWindowsPath(name).name!=name or PureWindowsPath(name).drive
            or name in ('.','..') or not name.endswith('.npz')):
            raise ValueError('Unsafe recording chunk path')
        if name in names:raise ValueError('Duplicate recording chunk')
        if type(size) is not int or size<1:raise ValueError('Invalid recording chunk frame count')
        if 'bytes' in chunk and (type(chunk['bytes']) is not int or chunk['bytes']<1):
            raise ValueError('Invalid recording chunk byte count')
        digest=chunk.get('sha256')
        if digest is not None and (not isinstance(digest,str) or len(digest)!=64
            or any(c not in '0123456789abcdef' for c in digest)):
            raise ValueError('Invalid recording checksum')
        names.add(name);total+=size
    if total!=count:raise ValueError('Recording frame count mismatch in manifest')
    return manifest


def save_npz(stream,arrays,compression_level=None):
    """NumPy's own compressed NPZ when level is None (unchanged bytes); else deflate at that level (0 stores).

    Level 1 writes full-resolution RGB-D about 2.5x faster than the default at ~30 % more disk, which a 10 Hz
    raw capture needs; np.load reads both identically."""
    if compression_level is None:np.savez_compressed(stream,**arrays);return
    level=int(compression_level)
    if not 0<=level<=9:raise ValueError('Recording compression level must be 0..9')
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED,compresslevel=level or None,allowZip64=True) as archive:
        for name,value in arrays.items():
            with archive.open(name+'.npy','w',force_zip64=True) as entry:np.lib.format.write_array(entry,np.asanyarray(value),allow_pickle=False)


def frame_nbytes(frame):
    return sum(value.nbytes for value in vars(frame).values() if isinstance(value,np.ndarray))+len(frame.imu_samples)*56


class FrameRecorder:
    def __init__(self,path,chunk_size=16,metadata=None,*,max_buffer_bytes=64*1024**2,max_disk_bytes=64*1024**3,compression_level=None,workers=1):
        """workers: chunks compressed at the same time (zlib runs outside the interpreter lock). Files, their order and their bytes stay
        the same. One frame of the rig takes about 65 ms on a busy laptop and a new one comes every 84 ms: one core has no reserve."""
        self.path=Path(path);self.path.mkdir(parents=True,exist_ok=True)
        if (self.path/'manifest.json').exists():raise FileExistsError(f"Recording already exists: {self.path}")
        if next(self.path.glob('chunk_*.npz'),None) is not None or next(self.path.glob('chunk_*.npz.tmp'),None) is not None or (self.path/'manifest.json.tmp').exists():
            raise FileExistsError(f'Partial recording exists and is preserved for recovery: {self.path}; use a new directory')
        self.chunk_size=int(chunk_size);self.buffer=[];self.chunks=[];self.count=0;self.closed=False;self.compression_level=compression_level
        if self.chunk_size<1:raise ValueError('Recording chunk_size must be positive')
        self.metadata={} if metadata is None else dict(metadata)
        self.max_buffer_bytes=int(max_buffer_bytes);self.max_disk_bytes=int(max_disk_bytes)
        if min(self.max_buffer_bytes,self.max_disk_bytes)<1:raise ValueError('Recording budgets must be positive')
        self.buffer_bytes=0;self.peak_buffer_bytes=0;self.disk_bytes=0;self.workers=int(workers);self._packing=[]
        if self.workers<1:raise ValueError('Recording workers must be positive')
        self._pool=ThreadPoolExecutor(self.workers,thread_name_prefix='pack-chunk') if self.workers>1 else None
        self.lock_path=self.path/'.recording.lock'
        try:
            descriptor=os.open(self.lock_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError as exc:raise FileExistsError(f'Recording is active or interrupted; existing data is preserved: {self.path}') from exc
        with os.fdopen(descriptor,'w') as stream:stream.write(json.dumps({'pid':os.getpid(),'format':'lidar-lab-npz'}))
        # A preceding writer may have completed between our initial inspection
        # and lease acquisition. Recheck while holding this exclusive lease.
        if (self.path/'manifest.json').exists() or next(self.path.glob('chunk_*.npz'),None) is not None or next(self.path.glob('chunk_*.npz.tmp'),None) is not None or (self.path/'manifest.json.tmp').exists():
            self.lock_path.unlink();raise FileExistsError(f'Existing or partial recording is preserved: {self.path}; use a new directory')
    def write(self,frame):
        if self.closed:raise RuntimeError("Recorder is closed")
        size=frame_nbytes(frame)
        if size>self.max_buffer_bytes:raise ValueError('One sensor frame exceeds recording buffer budget; adjust source profile or budget')
        if self.buffer and self.buffer_bytes+size>self.max_buffer_bytes:self.flush()
        self.buffer.append(frame);self.buffer_bytes+=size;self.peak_buffer_bytes=max(self.peak_buffer_bytes,self.buffer_bytes)
        if len(self.buffer)>=self.chunk_size:self.flush()
    def flush(self):
        if not self.buffer:return
        arrays={};metadata=[]
        for j,f in enumerate(self.buffer):
            fields={"frame_id":f.frame_id,"timestamp":f.timestamp,"camera_timestamp":f.camera_timestamp,"sweep_duration":f.sweep_duration,
                    "return_metadata_valid":f.return_metadata_valid,"raw_timestamps":f.raw_timestamps,"diagnostics":f.diagnostics,"capabilities":asdict(f.capabilities),"rplidar_timestamp":f.rplidar_timestamp}
            for name in ('lidar_points','sensor_pose_world','rgb','depth','beam_ids','painted_features','gemini_rgbd_cloud','rplidar_s2_points','imu_to_lidar','rplidar_origin_lidar','lidar_origins','camera_pose_in_lidar'):
                value=getattr(f,name)
                if value is not None:arrays[f'{j}_{name}']=value
            arrays[f'{j}_imu']=np.array([[s.timestamp,*s.gyro,*s.accel] for s in f.imu_samples],np.float64).reshape(-1,7)
            if f.calibration is not None:
                c=f.calibration;fields['calibration']={'K':c.K.tolist(),'T_lidar_camera':c.T_lidar_camera.tolist(),'distortion':c.distortion.tolist(),
                    'calibration_id':c.calibration_id,'measured':c.measured}
            metadata.append(fields)
        arrays['metadata_json']=np.array(json.dumps(metadata))
        name=f'chunk_{len(self.chunks)+len(self._packing):06d}.npz';frames=len(self.buffer)
        if self._pool is None:self._keep(name,frames,*self._pack(name,arrays));self.buffer.clear();self.buffer_bytes=0;return
        self._packing.append((name,frames,self._pool.submit(self._pack,name,arrays)));self.buffer.clear();self.buffer_bytes=0
        while len(self._packing)>self.workers:self._keep_oldest()
    def _pack(self,name,arrays):
        temporary=self.path/(name+'.tmp')
        with temporary.open('wb') as stream:save_npz(stream,arrays,self.compression_level)
        digest=hashlib.sha256()
        with temporary.open('rb') as stream:
            for block in iter(lambda:stream.read(1024**2),b''):digest.update(block)
        return temporary.stat().st_size,digest.hexdigest()
    def _keep(self,name,frames,size,digest):
        temporary=self.path/(name+'.tmp')
        if self.disk_bytes+size>self.max_disk_bytes:
            temporary.unlink();raise RuntimeError('Recording disk budget exhausted')
        temporary.replace(self.path/name);self.disk_bytes+=size
        self.count+=frames;self.chunks.append({'file':name,'frames':frames,'sha256':digest,'bytes':size});self._manifest()
    def _keep_oldest(self):
        """In order: a chunk counts only when every chunk before it is whole. After a failure the later ones are dropped."""
        name,frames,work=self._packing.pop(0)
        try:self._keep(name,frames,*work.result())
        except BaseException:
            for later,_,other in self._packing:
                other.exception();(self.path/(later+'.tmp')).unlink(missing_ok=True)
            self._packing.clear();raise
    def _manifest(self):
        content={'schema_version':1,'format':'lidar-lab-npz','frame_count':self.count,'chunks':self.chunks,'units':'SI','time_domain':'common_monotonic_seconds','metadata':self.metadata,
                 'storage_budgets':{'max_buffer_bytes':self.max_buffer_bytes,'peak_buffer_bytes':self.peak_buffer_bytes,'max_disk_bytes':self.max_disk_bytes,'compressed_chunk_bytes':self.disk_bytes}}
        temporary=self.path/'manifest.json.tmp';temporary.write_text(json.dumps(content,indent=2),encoding='utf-8');temporary.replace(self.path/'manifest.json')
    def close(self):
        if not self.closed:
            try:
                self.flush()
                while self._packing:self._keep_oldest()
                self._manifest()
            finally:
                self.closed=True
                if self._pool is not None:self._pool.shutdown()
                self.lock_path.unlink(missing_ok=True)
    def __enter__(self):return self
    def __exit__(self,*args):self.close()


class ReplaySource:
    def __init__(self,path,*,allow_incomplete=False,max_chunk_bytes=512*1024**2):
        self.path=Path(path)
        if type(max_chunk_bytes) is not int or max_chunk_bytes<1:raise ValueError('Invalid replay chunk memory budget')
        self.max_chunk_bytes=max_chunk_bytes
        manifest_path=self.path/'manifest.json'
        if manifest_path.stat().st_size>32*1024**2:raise ValueError('Recording manifest exceeds 32MiB limit')
        self.manifest=validate_manifest(json.loads(manifest_path.read_text(encoding='utf-8')))
        status=self.path/'recording_status.json'
        if not allow_incomplete and (self.path/'.recording.lock').exists():
            raise ValueError('Recording is still active, or its program crashed. If nothing writes to it any more, delete .recording.lock in its folder: '
                f'the {self.manifest["frame_count"]} frames saved before the crash then replay')
        if not allow_incomplete and status.is_file() and not json.loads(status.read_text(encoding='utf-8')).get('complete',False):
            raise ValueError('Recording is incomplete: recording_status.json says what was lost. tools/recording_qa.py can still inspect it')
    def __len__(self):return self.manifest['frame_count']
    def __iter__(self):
        count=0
        for chunk in self.manifest['chunks']:
            name=Path(chunk['file'])
            if name.is_absolute() or '..' in name.parts:raise ValueError("Unsafe recording chunk path")
            target=(self.path/name).resolve()
            if not target.is_relative_to(self.path.resolve()):raise ValueError('Recording chunk escapes its bundle')
            if 'bytes' in chunk and target.stat().st_size!=chunk['bytes']:raise ValueError('Recording chunk byte count mismatch')
            if 'sha256' in chunk:
                with target.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                if digest!=chunk['sha256']:raise ValueError('Recording chunk checksum mismatch')
            with zipfile.ZipFile(target) as archive:
                entries=archive.infolist()
                if len(entries)>65536 or sum(item.file_size for item in entries)>getattr(self,'max_chunk_bytes',512*1024**2):
                    raise ValueError('Recording decompression exceeds replay memory budget')
                if len({item.filename for item in entries})!=len(entries):raise ValueError('Duplicate recording array member')
            with np.load(target,allow_pickle=False) as data:
                metadata=json.loads(str(data['metadata_json']))
                if len(metadata)!=int(chunk['frames']):raise ValueError('Recording frame count mismatch inside chunk')
                for j,fields in enumerate(metadata):
                    fields=dict(fields);c=fields.pop('calibration',None)
                    fields['capabilities']=SensorCapabilities(**fields['capabilities'])
                    if c:fields['calibration']=CameraCalibration(**c)
                    for key in ('lidar_points','sensor_pose_world','rgb','depth','beam_ids','painted_features','gemini_rgbd_cloud','rplidar_s2_points','imu_to_lidar','rplidar_origin_lidar','lidar_origins','camera_pose_in_lidar'):
                        name=f'{j}_{key}'
                        if key in getattr(self,'skip',()):continue
                        if name in data:fields[key]=data[name].copy()
                    fields['imu_samples']=tuple(IMUSample(float(a[0]),a[1:4],a[4:7]) for a in data[f'{j}_imu'])
                    count+=1;yield MultiModalSensorFrame(**fields)
        if count!=len(self):raise ValueError('Recording frame count mismatch at end of stream')
    def close(self):return None


def first_seconds(frames,seconds):
    """The frames whose sweep ends within the first `seconds` of the recording."""
    start=None
    for frame in frames:
        if start is None:start=frame.timestamp
        if frame.timestamp+frame.sweep_duration-start>seconds:return
        yield frame


class FrameReplaySequence(Sequence):
    """Restartable disk-backed frame sequence, optionally re-anchored by poses.

    No RGB-D frame cache is retained. Indexed access reads one containing chunk;
    normal iteration decompresses each frame once. Pose metadata is small and
    independently bounded by the commissioning frame-count budget.
    """
    def __init__(self,path,poses=None):
        self.path=Path(path);self.source=ReplaySource(path);self.poses=poses
        self.chunk_ends=np.cumsum([int(chunk['frames']) for chunk in self.source.manifest['chunks']],dtype=np.int64)
    def __len__(self):return len(self.source)
    def __iter__(self):
        for index,frame in enumerate(self.source):
            yield frame if self.poses is None else replace(frame,sensor_pose_world=self.poses[index])
    def without_images(self):
        """The same frames with rgb and depth left packed: for steps that only read the LiDAR."""
        view=FrameReplaySequence(self.path,self.poses);view.source.skip=('rgb','depth');return view
    def __getitem__(self,index):
        if isinstance(index,slice):return [self[i] for i in range(*index.indices(len(self)))]
        if index<0:index+=len(self)
        if not 0<=index<len(self):raise IndexError(index)
        from itertools import islice
        # Skip whole chunks without decompressing unrelated RGB-D arrays.
        chunk_index=int(np.searchsorted(self.chunk_ends,index,side='right'))
        chunk=self.source.manifest['chunks'][chunk_index];size=int(chunk['frames'])
        offset=0 if chunk_index==0 else int(self.chunk_ends[chunk_index-1])
        source=ReplaySource.__new__(ReplaySource);source.path=self.path
        source.max_chunk_bytes=self.source.max_chunk_bytes;source.skip=getattr(self.source,'skip',())
        source.manifest={**self.source.manifest,'frame_count':size,'chunks':[chunk]}
        frame=next(islice(iter(source),index-offset,None))
        return frame if self.poses is None else replace(frame,sensor_pose_world=self.poses[index])
