"""Browser controls connected to the ordinary observation-only lab pipeline."""
from __future__ import annotations
import copy
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import threading
import time
import uuid
import numpy as np

from core.resources import resource_root
from .assets import export_twin_assets,file_revision


class FrameErrorPolicy:
    """Live runs skip a failing frame (localization lost, a bad sweep, a transient acquisition error) and stop only
    after max_consecutive failures in a row; replay and simulation keep stopping at the first error."""
    def __init__(self,max_consecutive=20):
        self.max_consecutive=int(max_consecutive);self.consecutive=0;self.total=0;self.last=None
    def failed(self,exc):
        self.consecutive+=1;self.total+=1;self.last=f'{type(exc).__name__}: {exc}';return self.consecutive>=self.max_consecutive
    def succeeded(self):self.consecutive=0
    def status(self):
        return {'total_frame_errors':self.total,'consecutive_frame_errors':self.consecutive,'last_frame_error':self.last,
                'stop_after_consecutive':self.max_consecutive}


def write_progress(path,progress):
    """Write progress.json atomically (temporary file + os.replace); a failure (e.g. a Windows lock held by an
    antivirus or indexer) returns False instead of turning into a frame error."""
    path=Path(path);temporary=path.with_name(path.name+'.tmp')
    try:
        temporary.write_bytes(json.dumps(progress,indent=2).encode('utf-8'));os.replace(temporary,path);return True
    except OSError:
        try:temporary.unlink()
        except OSError:pass
        return False


class LiveSourceReopener:
    """Reopen a live acquisition that has gone terminal (e.g. a Wi-Fi outage longer than capture_max_outage_seconds),
    at most max_reopens times, waiting backoff_seconds after a failed open. The pipeline re-seeds deskew itself.
    The budget comes back after healthy_reset_seconds of good frames with no terminal source in between."""
    def __init__(self,open_source,max_reopens=20,backoff_seconds=5.,healthy_reset_seconds=300.):
        self.open_source=open_source;self.max_reopens=int(max_reopens);self.backoff=float(backoff_seconds)
        self.reset_after=float(healthy_reset_seconds);self.healthy_since=None;self.spent=0
        self.reopens=0;self.failures=0;self.next_attempt=0.;self.last_error=None
    @property
    def exhausted(self):return self.spent>=self.max_reopens
    def renew(self):
        """An operator asked for the source again: a fresh budget, and try at once."""
        self.spent=0;self.next_attempt=0.
    def healthy(self,now):
        if self.healthy_since is None:self.healthy_since=now
        elif now-self.healthy_since>=self.reset_after:self.spent=0;self.healthy_since=now
    def maybe_reopen(self,source,now):
        if source is not None and getattr(source,'terminal',False):self.healthy_since=None
        if source is None or not getattr(source,'terminal',False) or self.exhausted or now<self.next_attempt:return None
        try:source.close()
        except Exception:pass
        try:fresh=self.open_source()
        except Exception as exc:
            self.failures+=1;self.last_error=f'{type(exc).__name__}: {exc}';self.next_attempt=now+self.backoff;return None
        self.reopens+=1;self.spent+=1;self.next_attempt=now;return fresh
    def status(self):
        return {'live_source_reopens':self.reopens,'failed_reopens':self.failures,'last_reopen_error':self.last_error,'max_source_reopens':self.max_reopens}


class LostLiveSource:
    """Stands in for a live source that was closed and could not be reopened: terminal, so LiveSourceReopener retries."""
    terminal=True
    def __iter__(self):return self
    def __next__(self):raise RuntimeError('Live source is not open')
    def close(self):pass


def live_twin_acceptable(provenance,cfg):
    """A calibrated live run needs a twin built with a measured camera calibration. An explicitly uncalibrated run
    (live.capture_bringup, command_center --lidar-only: the camera is not fused) may also use a real LiDAR-only twin."""
    if provenance.get('live_reference_eligible',False):return True
    return bool((cfg.get('live') or {}).get('capture_bringup')) and bool(provenance.get('lidar_only_reference_eligible',False))


def live_motion(cfg):
    """True (mobile odometry) unless live.parked: a parked live run localizes once against the twin and then holds
    its station every sweep (core/pipeline.py _relocalize_parked). Sets live.parked_relocalize for the pipeline."""
    parked=bool((cfg.get('live') or {}).get('parked',False))
    if parked:cfg['live']['parked_relocalize']=True
    return not parked


class BrowserRuntime:
    operator_paused=False  # the operator's own pause, which a recovered source must not clear
    def __init__(self,config,*,root=None,mode='sim',recording=None,twin=None,output='artifacts/browser',
                 checkpoint=None,max_frames=None,record=None,duration=None):
        if mode not in ('sim','replay','live'):raise ValueError('Unknown browser source')
        if max_frames is not None and max_frames<1:raise ValueError('max_frames must be positive')
        if duration is not None and not 0<duration<float('inf'):raise ValueError('duration must be positive and finite')
        self.root=Path(root or resource_root()).resolve();self.output=Path(output).resolve();self.output.mkdir(parents=True,exist_ok=True)
        self.asset_root=self.output/'assets';self.asset_root.mkdir(exist_ok=True)
        self.original_config=copy.deepcopy(config);self.checkpoint=Path(checkpoint).resolve() if checkpoint else self.root/config['perception']['checkpoint']
        self.requested_twin=None if twin is None else Path(twin).resolve();self.max_frames=max_frames
        self.duration=duration;self._started=None
        self.recordings={}
        sample=self.root/'assets/sample_recording'
        if (sample/'manifest.json').exists():self.recordings['sample']=sample
        if recording is not None:self.recordings['input']=Path(recording).resolve()
        self.recording_id='input' if recording is not None else 'sample'
        self.mode=mode;self.source=None;self.pipeline=None;self.iterator=None;self.hub=None;self.controls=None
        self.paused=False;self.completed=False;self.error=None;self.current_frame=-1;self.frame_count=None
        self.frame_errors=FrameErrorPolicy((config.get('live') or {}).get('max_consecutive_frame_errors',20));self.live_reopener=None
        self.seek_target=None;self.steps=0;self.session_id=uuid.uuid4().hex;self.source_active=False
        self._stop=threading.Event();self._thread=None;self._status_lock=threading.Lock();self._asset_map=None
        self.halo=None
        self.recorder=None;self._record_segment=0
        self.record_root=None if record is None else Path(record).resolve()/self.session_id
        self._open(mode,self.recording_id)
        from hardware_halo import HaloController
        try:self.halo=HaloController(config.get('hardware_halo',{}))
        except BaseException:self.close();raise

    def _open(self,mode,recording_id=None):
        from core.pipeline import LabPipeline,load_commissioned_assets,build_commissioned_assets,read_commissioning_provenance
        from ingestion.recorder_replayer import ReplaySource
        cfg=copy.deepcopy(self.original_config);cfg['input_mode']=mode
        if not self.checkpoint.is_file():raise FileNotFoundError(f'Trained checkpoint missing: {self.checkpoint}')
        if mode=='sim':
            from ingestion.synthetic_lab_simulator import SyntheticLabSimulator
            candidate=SyntheticLabSimulator(cfg['seed'],cfg,cfg['simulation'].get('mobile',False))
            twin_path=self.requested_twin or self.root/f'assets/twin_seed{cfg["seed"]}'
            if not (twin_path/'planning_grid.npz').is_file():
                twin_path=self.output/f'twin_seed{cfg["seed"]}'
                if not (twin_path/'planning_grid.npz').is_file():build_commissioned_assets(candidate.commissioning_frames(),twin_path,cfg)
            count=None;mobile=bool(cfg['simulation'].get('mobile',False))
        elif mode=='replay':
            if recording_id not in self.recordings:raise ValueError('Recording is not in the configured source registry')
            candidate=ReplaySource(self.recordings[recording_id]);twin_path=self.requested_twin or candidate.path/'twin'
            count=len(candidate);mobile=candidate.manifest.get('metadata',{}).get('motion_mode')=='mobile'
        else:
            if self.requested_twin is None:raise ValueError('Live mode requires an explicit measured commissioned twin')
            twin_path=self.requested_twin;candidate=None;count=None;mobile=live_motion(cfg)
            if not live_twin_acceptable(read_commissioning_provenance(twin_path),cfg):
                raise ValueError('Live mode rejects synthetic/unknown commissioning provenance (a LiDAR-only twin needs --lidar-only)')
        twin=static=pipeline=recorder=live=reopen_previous=reopener=None
        try:
            twin,static,grid=load_commissioned_assets(twin_path)
            revision=file_revision(twin_path/('bundle_manifest.json' if (twin_path/'bundle_manifest.json').is_file() else 'measured_map.npz'))
            cfg.setdefault('identity',{}).update(map_revision=revision)
            cfg['planning']['bounds']=[grid.origin[0],grid.upper[0],grid.origin[1],grid.upper[1],grid.origin[2],grid.upper[2]]
            cfg['simulation']['mobile']=mobile
            if mode=='live':
                cfg['planning']['start']=None;cfg['planning']['goal']=None;cfg['geofences']=cfg.get('geofences',[])
                # A last-station pose is a visible initialization prior only;
                # constrained measured-map ICP must still validate its overlap.
                from slam_and_twin.global_relocalization import parked_prior
                cfg['live'].setdefault('initial_pose_world',parked_prior(twin).tolist())
            cfg['mapping']['runtime_cache_root']=str(self.output/'.runtime_cache')
            pipeline=LabPipeline(cfg,self.checkpoint,twin,static,grid,mobile)
            from core.resources import freeze_startup_heap
            freeze_startup_heap()
            folder=self.asset_root/revision
            manifest=export_twin_assets(twin,folder,revision,url_prefix=f'/api/v2/assets/{revision}/')
            if mode=='live':
                from ingestion.live_source import open_live_source
                from core.bounded_acquisition import BufferedAcquisition
                budgets=cfg.get('acquisition',{});live_config=cfg['live']
                def buffered(live,sink):
                    try:
                        return BufferedAcquisition(live,max_frames=budgets.get('max_frames',2),max_bytes=budgets.get('max_bytes',64*1024*1024),
                            max_age_seconds=budgets.get('max_age_seconds',.5),imu_history_seconds=budgets.get('imu_history_seconds',5),
                            max_imu_samples=budgets.get('max_imu_samples',8192),raw_sink=sink).start()
                    except BaseException:
                        live.close();raise
                # Everything else opens before the old source is touched. An old live source is the exception: the capture
                # node holds one session (local devices likewise), so it has to close first and is reopened on failure.
                if self._unstopped is not None:
                    try:self._unstopped.close()
                    except Exception as exc:raise RuntimeError(f'An earlier live source has not stopped ({exc}); try again or restart the service') from exc
                    self._unstopped=self.close_warning=None
                if self.mode=='live' and self.source is not None:
                    try:self.source.close()
                    except Exception as exc:
                        # Its thread may still run and write: no second source beside it (and the same recorder).
                        self.source_active=False;self.error=f'The old live source did not stop ({exc}); select Live again or restart'
                        raise
                    reopen_previous=self.live_reopener.open_source;self.source=None;self.source_active=False
                live=open_live_source(live_config,self.root)
            # The source is open first: a source that does not answer must not leave a copy of the twin behind.
            if self.record_root is not None:
                from core.recording import start_raw_recording,tree_bytes
                options=cfg.get('recording',{})
                remaining=int(options.get('max_disk_bytes',16*1024**3))-tree_bytes(self.record_root)
                segment=self._record_segment;self._record_segment+=1  # first: a half-made segment folder is never reused
                recorder=start_raw_recording(self.record_root/f'{segment:04d}-{mode}',twin_path,mobile,
                    {'source_mode':mode,'map_revision':revision},options=options,remaining_bytes=remaining)
            if mode=='live':
                def open_acquisition(sink=recorder):return buffered(open_live_source(live_config,self.root),sink)
                reopener=LiveSourceReopener(open_acquisition,live_config.get('max_source_reopens',20),live_config.get('source_reopen_backoff_seconds',5.),
                    live_config.get('source_reopen_reset_seconds',300.))
                opened,live=live,None;candidate=buffered(opened,recorder)  # buffered() closes it if it cannot start
        except BaseException as exc:
            extra_live=live if candidate is None else None
            resources=(candidate,extra_live,recorder,pipeline) if pipeline is not None else (candidate,extra_live,recorder,static,twin)
            for resource in resources:
                try:
                    if hasattr(resource,'close'):resource.close()
                except Exception:pass
            if reopen_previous is None or self._stop.is_set() or not isinstance(exc,Exception):raise  # shutting down: no second open
            raise RuntimeError(f'Source selection failed ({type(exc).__name__}: {exc}); {self._restore_live(reopen_previous,exc)}') from exc
        if reopener is not None:self.live_reopener=reopener
        previous=self.source;previous_pipeline=self.pipeline;previous_recorder=self.recorder
        was_live=self.mode=='live'
        self.source=candidate;self.pipeline=pipeline;self.iterator=iter(candidate);self.mode=mode
        self.twin_path=twin_path
        self.recorder=recorder
        self._finish_switch(previous,previous_recorder,previous_pipeline,was_live)
        temporary=self.asset_root/'manifest.tmp';temporary.write_text(json.dumps(manifest,indent=2),encoding='utf-8');temporary.replace(self.asset_root/'manifest.json')
        self._asset_map=revision;self.recording_id=recording_id;self.frame_count=count;self.current_frame=-1
        self.paused=self.operator_paused=False;self.completed=False;self.error=None;self.source_active=True;self.steps=0
        self.frame_errors.succeeded()
        self.session_id=uuid.uuid4().hex;self.seek_target=None
        if self.halo is not None:self.halo.publish(None)
        if self.controls is not None:self.controls.map_revision=revision;self.controls.session_id=self.session_id

    close_warning=None;_unstopped=None  # _unstopped: a live source left behind that did not stop; no other opens before it does
    def _finish_switch(self,previous,previous_recorder,previous_pipeline,was_live=False):
        """Close what the new source replaced. A part that does not stop is reported; it no longer leaves the switch half done."""
        failed=[] if self._unstopped is None else ['an earlier live source has not stopped']
        for name,resource in (('source',previous),('recorder',previous_recorder),('pipeline',previous_pipeline)):
            try:
                if resource is not None:resource.close()
            except Exception as exc:
                failed.append(f'previous {name}: {type(exc).__name__}: {exc}')
                if name=='source' and was_live:self._unstopped=previous
        self.close_warning='; '.join(failed) or None

    def _restore_live(self,reopen,cause):
        """After a failed live re-select: reopen what was running and describe what happened. If that fails too, the
        error stays visible while the run loop keeps retrying, until a source is open."""
        self.live_reopener.renew()
        try:
            self.source=reopen();self.source_active=True;outcome='the previous live source was reopened'
            if self.error:self.error=None;self.paused=self.operator_paused
        except Exception as exc:
            self.source=LostLiveSource();self.source_active=False
            then='retrying' if not self.live_reopener.exhausted else 'automatic reopening is off (max_source_reopens 0), select Live again'
            outcome=f'the previous live source could not be reopened ({type(exc).__name__}: {exc}); {then}'
            self.error=self.error or f'{type(cause).__name__}: {cause}; {outcome}'
        self.iterator=iter(self.source);self.frame_errors.succeeded()
        if self.completed:self.completed=False;self.paused=self.operator_paused  # the source had ended: consume (or retry) again
        return outcome

    def start(self,hub,controls):
        if self._thread is not None:raise RuntimeError('Browser runtime already started')
        self.hub=hub;self.controls=controls;controls.map_revision=self._asset_map;controls.session_id=self.session_id
        self._started=time.monotonic()
        self._thread=threading.Thread(target=self._run,name='lab-browser-pipeline',daemon=False);self._thread.start()

    def _apply(self,command):
        action=command.action;p=command.payload
        if action=='pause':self.paused=self.operator_paused=True
        elif action=='resume':
            if self.completed:raise ValueError('Source ended; seek or select a source before resuming')
            self.paused=self.operator_paused=False
        elif action=='step':
            if self.mode=='live':raise ValueError('Live acquisition cannot be frame stepped')
            if self.completed:raise ValueError('Source ended; seek before stepping')
            self.paused=True;self.steps+=1
        elif action=='set_start_goal':self.pipeline.set_start_goal(p['start'],p['goal'])
        elif action=='set_geofences':self.pipeline.set_geofences(p['geofences'])
        elif action=='seek':
            if self.mode!='replay':raise ValueError('Seek is available only for recorded replay')
            target=p['frame_index']
            if target>=self.frame_count:raise ValueError('Requested frame lies outside the recording')
            self._open('replay',self.recording_id);self.seek_target=target
        elif action=='select_source':
            # A run past its duration or frame limit would consume nothing from a reopened source: say so, change nothing.
            if p['source']=='live' and ((self.duration is not None and time.monotonic()-self._started>=self.duration) or
                    (self.mode=='live' and self.max_frames is not None and self.pipeline.frames>=self.max_frames)):
                raise ValueError('The run reached its duration or frame limit; restart the service for a new live run')
            if (p['source']=='live' and self.mode=='live' and self.source is not None and not getattr(self.source,'terminal',False)
                    and not self.error and not self.completed):
                # The same healthy source: never close the link (the node holds one session). A parked run localizes again.
                if not (self.original_config.get('live') or {}).get('parked'):raise ValueError('Live source is already selected; nothing changed')
                self.pipeline.restart_parked_localization();return
            self._open(p['source'],p.get('recording_id',self.recording_id))
        else:raise ValueError('Unsupported runtime action')

    def _run(self):
        try:
            while not self._stop.is_set():
                try:
                    self.controls.drain(self._apply)
                    if self.duration is not None and time.monotonic()-self._started>=self.duration:
                        self.completed=True;self.paused=True
                    retrying=isinstance(self.source,LostLiveSource) and not self.live_reopener.exhausted
                    if (self.error and not retrying) or self.completed or (self.paused and not self.steps and self.mode!='live'):
                        self._stop.wait(.03);continue
                    if self.max_frames is not None and self.pipeline.frames>=self.max_frames:
                        self.completed=True;self.paused=True;continue
                    started=time.monotonic()
                    try:frame=next(self.iterator)
                    except StopIteration:
                        self.completed=True;self.paused=True;self.source_active=False;continue
                    if self.recorder is not None and self.mode!='live':self.recorder.write(frame)
                    frame=replace(frame,diagnostics={**frame.diagnostics,'source_mode':self.mode,'runtime_session_id':self.session_id,
                        'recording':None if self.recorder is None else self.recorder.status()})
                    state=self.pipeline.process(frame);self.current_frame+=1
                    state=replace(state,diagnostics={**state.diagnostics,'controls':self.controls.status(),
                        'playback':{'paused':self.paused,'frame_index':self.current_frame,'frame_count':self.frame_count,
                                    'seeking':self.seek_target is not None,'target_frame':self.seek_target},
                        'presentation_prediction_horizon_seconds':.25})
                    self.pipeline.last_state=state
                    if self.pipeline.frames%10==0:
                        progress=self.pipeline.report();progress['telemetry']=self.hub.status()
                        if not write_progress(self.output/'progress.json',progress):self.progress_write_failures=getattr(self,'progress_write_failures',0)+1
                    if self.halo is not None:self.halo.publish(state)
                    if self.seek_target is not None:
                        if self.current_frame>=self.seek_target:self.seek_target=None;self.paused=True;self.hub.publish(state)
                    elif not self.paused or self.steps:self.hub.publish(state)
                    if self.steps:self.steps-=1
                    if self.mode=='live':
                        self.frame_errors.succeeded()
                        if self.live_reopener is not None:self.live_reopener.healthy(time.monotonic())
                    if self.mode=='sim':self._stop.wait(max(0,frame.sweep_duration-(time.monotonic()-started)))
                except Exception as exc:
                    if self.mode=='live' and self.live_reopener is not None:
                        # Say the source is down while it is (still a recoverable outage, not a stop).
                        if getattr(self.source,'terminal',False):self.source_active=False
                        fresh=self.live_reopener.maybe_reopen(self.source,time.monotonic())
                        if fresh is not None:
                            self.source=fresh;self.iterator=iter(fresh);self.frame_errors.succeeded();self.source_active=True
                            if self.error:self.error=None;self.paused=self.operator_paused
                            continue
                        if getattr(self.source,'terminal',False) and not self.live_reopener.exhausted:
                            self._stop.wait(.5);continue  # backing off between reopen attempts
                    if self.mode=='live' and not self.frame_errors.failed(exc):
                        self._stop.wait(.05);continue
                    self.error=f'{type(exc).__name__}: {exc}';self.paused=True;self.source_active=False
        finally:
            try:
                if self.source is not None:self.source.close()
                if self.recorder is not None:self.recorder.close()
                if self.pipeline is not None:
                    report=self.pipeline.report();report['browser_runtime']=self.bootstrap()
                    (self.output/'benchmark.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                    self.pipeline.occupancy.save(self.output/'occupancy_latest.npz')
                    self.pipeline.heatmap.save(self.output/'traffic_latest.npz')
                    np.savez_compressed(self.output/'performance_samples.npz',
                        frame_ids=np.arange(self.pipeline.frames-len(self.pipeline.processing_ms),self.pipeline.frames),
                        processing_ms=np.asarray(self.pipeline.processing_ms),rss_mb=np.asarray(self.pipeline.memory_mb))
            except Exception as exc:self.error=f'Finalization failed: {exc}'
            finally:
                if self.pipeline is not None:self.pipeline.close()

    def zones_in_force(self):
        """The protected zones the pipeline uses now, in the form set_geofences takes, with the control revision they
        belong to; None while a command is still queued or running. An editor replaces the whole list, and no scene is
        published while paused, so the last scene is not a safe start. Zones change only inside a queued command:
        the same settled revision before and after the read means nothing moved."""
        if self.controls is None:return None
        before=self.controls.status();fences=getattr(self.pipeline,'geofences',None);after=self.controls.status()
        if fences is None or not before['revision']==before['applied_revision']==after['revision']:return None
        return {'revision':before['revision'],'zones':[{'name':z.name,'center':z.center.tolist(),'half_extents':z.half_extents.tolist(),
            'yaw':float(np.arctan2(z.rotation_matrix[1,0],z.rotation_matrix[0,0])),'severity_level':int(z.severity_level)} for z in fences]}

    def bootstrap(self):
        pipeline=self.pipeline;latest=None if pipeline is None else pipeline.last_state
        halo_status=None if self.halo is None else self.halo.status()
        available=[{'id':'simulation','source':'sim','label':'Simulation'}]
        available.extend({'id':key,'source':'replay','recording_id':key,'label':'Sample recording' if key=='sample' else 'Input recording'} for key in self.recordings)
        if self.requested_twin is not None:available.append({'id':'live','source':'live','label':'Live rig (requires connected devices)'})
        return {'identity':{} if latest is None else {'lab_id':latest.lab_id,'rig_id':latest.rig_id,
                    'map_revision':latest.map_revision,'calibration_id':latest.calibration_id},
                'source_mode':self.mode,'paused':self.paused,'completed':self.completed,'error':self.error,
                'source_active':self.source_active,'available_sources':available,
                'capabilities':{'pause':True,'resume':True,'step':self.mode!='live','seek':self.mode=='replay',
                                'set_start_goal':True,'set_geofences':True,'select_source':True},
                'replay':{'frame_count':self.frame_count,'current_frame':self.current_frame,
                          'current_time':None if latest is None else latest.timestamp,'seeking':self.seek_target is not None},
                'session_id':self.session_id,'hardware_verified':False,'zones_in_force':self.zones_in_force(),
                'halo':None if halo_status is None else halo_status['virtual'],'halo_transport':halo_status,
                'recording':None if self.recorder is None else self.recorder.status(),'frame_errors':self.frame_errors.status(),
                'close_warning':self.close_warning,
                'live_source':None if self.live_reopener is None else self.live_reopener.status()}

    def trajectory_csv(self):
        if self.pipeline is None:raise ValueError('Pipeline is not ready')
        with self.pipeline.lock:
            if self.pipeline.trajectory.status!='ok':raise ValueError('No validated trajectory is available')
            points,times=self.pipeline._remaining_trajectory()
            stream=io.StringIO();np.savetxt(stream,np.c_[times,points],delimiter=',',header='time_s,x_m,y_m,z_m',comments='')
            return stream.getvalue()

    def close(self):
        self._stop.set()
        # Only live blocking acquisition needs an early close to unblock next().
        # A simulation step must finish before its MuJoCo data is released.
        try:
            if self.source is not None and self.mode=='live':self.source.close();self.source=None
            if self._thread:
                self._thread.join(timeout=90)  # one parked-start attempt has held the loop for 34 s
                if self._thread.is_alive():raise RuntimeError('Browser perception pipeline failed to stop')
            else:
                try:
                    if self.source is not None:self.source.close();self.source=None
                    if self.recorder is not None:self.recorder.close()
                finally:
                    if self.pipeline is not None:self.pipeline.close()
        finally:
            if self.halo is not None:self.halo.close()
