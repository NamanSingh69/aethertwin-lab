"""Build the room's twin from parked stops instead of a pushed scan: the fallback when pushing fails.

    python tools/join_stops.py REC1 REC2 REC3 ... --lidar-height 0.09 --output C:/new_twin [--config config/profiles/hotspot_build.yaml]
    python tools/join_stops.py BROKEN_PUSH --lidar-height 0.09 --output C:/new_twin     # its still moments become the stops

Every recording is cut into the stretches in which the cart stood still (a parked recording is one). Each stretch is a stop;
the stops are joined by what they see (slam_and_twin/stop_join.py) and the usual builder makes the map with the cart placed
there. Make the LAST stop on the start mark: the live run looks for the cart near the last pose.
A stop that fits nowhere or in two places is left out and named. Exit code 2: REFUSED, no map is written.
"""
import argparse,json,sys
from dataclasses import replace
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ingestion.background_io import read_ahead
from ingestion.recorder_replayer import ReplaySource
from slam_and_twin.stop_join import join_stops

STILL_GYRO=.1;STILL_ACCEL=.6    # rad/s peak and m/s2 spread within one sweep's IMU samples; the cart at rest shows .24-.39 m/s2
STILL_DRIFT=.25                 # m/s2, the mean acceleration of a sweep may differ this much from the stretch's own mean
SETTLE_S=.5                     # left out at both ends of a stretch: the cart may still rock
SHORTEST_S=5.                   # of standing still, before it counts as a stop
USED_S=10.                      # of each stop go into the map: more only repeats the same view
LOOKED_S=30.                    # of a longer stretch, only this much is looked at
PART_S=1.;REST_M=.03;REST_DEG=1. # the room may shift by this much between two such parts of a stop
JOIN_POINTS=60000               # returns of a stop used for joining


def _rows(source):
    """(timestamp, sweep end, IMU rows) of every frame; neither the LiDAR nor the camera is read."""
    for chunk in source.manifest['chunks']:
        with np.load(source.path/chunk['file'],allow_pickle=False) as data:
            for j,m in enumerate(json.loads(str(data['metadata_json']))):yield m['timestamp'],m['timestamp']+m['sweep_duration'],data[f'{j}_imu']


def still_stretches(rows,shortest=SHORTEST_S):
    """[(start s, end s)] in the recording's own clock in which the cart did not move, by the IMU alone."""
    out=[];start=end=None;mean=None;count=0
    def finish():
        if start is not None and end-start-2*SETTLE_S>=shortest:out.append((start+SETTLE_S,end-SETTLE_S))
    for begin,stop,imu in rows:
        quiet=len(imu)>=4 and np.linalg.norm(imu[:,1:4],axis=1).max()<STILL_GYRO and np.linalg.norm(imu[:,4:7].std(0))<STILL_ACCEL
        level=imu[:,4:7].mean(0) if len(imu) else None
        if quiet and start is not None and begin-end<.5 and np.linalg.norm(level-mean)<STILL_DRIFT:end=stop;count+=1;mean=mean+(level-mean)/min(count,50);continue
        finish();start,end,mean,count=(begin,stop,level,1) if quiet else (None,None,None,0)
    finish();return out


def _parts(frames):
    """Consecutive frames in groups of about PART_S: [(frames, their returns together)]."""
    groups=[]
    for frame in frames:
        if not groups or frame.timestamp-groups[-1][0].timestamp>=PART_S:groups.append([])
        groups[-1].append(frame)
    return [(g,np.concatenate([f.lidar_points[:,:3] for f in g]).astype(float)) for g in groups]


def at_rest(frames,shortest):
    """The longest run of these frames in which the LiDAR saw the room stay put, or []. The IMU alone cannot tell a cart that rolls
    evenly from one that stands."""
    from slam_and_twin.icp_pose_graph import point_to_plane_icp,prepare_reference
    parts=_parts(frames);best=run=[];reference=None
    for group,cloud in parts:
        try:source=prepare_reference(cloud[::max(1,len(cloud)//12000)],.1)
        except ValueError:run=[];reference=None;continue
        still=False
        if reference is not None:
            try:
                T,found=point_to_plane_icp(None,None,np.eye(4),max_distance=.5,voxel=.1,reference=reference,source_reference=source)
                still=found['fitness']>.6 and np.linalg.norm(T[:3,3])<REST_M and np.degrees(np.arccos(np.clip((np.trace(T[:3,:3])-1)/2,-1,1)))<REST_DEG
            except ValueError:pass
        if still:run=run+group
        else:run=list(group);reference=source
        if len(run)>len(best):best=run
    return best if best and best[-1].timestamp+best[-1].sweep_duration-best[0].timestamp>=min(shortest,USED_S)-PART_S else []


def load_stops(paths,shortest=SHORTEST_S):
    """[{'name','path','span' (first and last frame time that go into the map),'cloud','up'}] in the order given and recorded. Camera images stay on disk."""
    stops=[]
    for path in paths:
        source=ReplaySource(path);source.skip=('rgb','depth');begin=next(iter(_rows(source)),(0.,))[0];stretches=still_stretches(_rows(source),shortest);groups=[[] for _ in stretches]
        frames=read_ahead(source) if stretches else iter(())
        def finish(k):
            rest=at_rest(groups[k],shortest);groups[k]=None
            if not rest:print(f'  {Path(path).name}: from {stretches[k][0]-begin:.0f} s the cart was rolling evenly, not standing: not used',flush=True);return
            rest=[f for f in rest if f.timestamp+f.sweep_duration<=rest[0].timestamp+USED_S]
            cloud=np.concatenate([f.lidar_points[:,:3] for f in rest]).astype(float);cloud=cloud[::max(1,int(np.ceil(len(cloud)/JOIN_POINTS)))]
            up=rest[0].imu_to_lidar[:3,:3]@np.mean([s.accel for f in rest for s in f.imu_samples],0)
            stops.append({'name':f'{Path(path).name} at {rest[0].timestamp-begin:.0f} s','path':path,'span':(rest[0].timestamp,rest[-1].timestamp),'cloud':cloud,'up':up})
        k=0
        try:
            for frame in frames:
                while k<len(stretches) and frame.timestamp+frame.sweep_duration>min(stretches[k][1],stretches[k][0]+LOOKED_S):finish(k);k+=1
                if k==len(stretches):break
                if frame.timestamp>=stretches[k][0]:groups[k].append(frame)
            while k<len(stretches):finish(k);k+=1
        finally:
            if stretches:frames.close()
        if not any(s['path']==path for s in stops):print(f'  {Path(path).name}: the cart never stood still for {shortest:g} s, nothing used',flush=True)
    return stops


def placed_frames(stops,poses):
    """The frames of the joined stops, stop after stop, each with its final place in the floor frame; read from disk a second time, now with the images."""
    number=0
    for k in sorted(poses):
        first,last=stops[k]['span'];frames=read_ahead(ReplaySource(stops[k]['path']))
        try:
            for frame in frames:
                if frame.timestamp>last:break
                if frame.timestamp<first:continue
                yield replace(frame,frame_id=number,sensor_pose_world=poses[k],diagnostics={**frame.diagnostics,'station_id':stops[k]['name'],'commissioning_stationary':True,'pose_is_final':True,
                    'pose_prior_valid':True,'pose_prior_source':'joined parked stops','segment_start':False});number+=1
        finally:frames.close()


def stop(why):
    """A wrong command, exit 3: 2 is kept for REFUSED stops."""
    print(f'join_stops.py: {why}',file=sys.stderr);raise SystemExit(3)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('recordings',type=Path,nargs='+');p.add_argument('--lidar-height',type=float,required=True,help='m, taped: LiDAR window centre above the floor')
    p.add_argument('--output',type=Path,required=True);p.add_argument('--config',type=Path,default=Path(__file__).resolve().parents[1]/'config/profiles/hotspot_build.yaml')
    p.add_argument('--shortest',type=float,default=SHORTEST_S,help='s of standing still that make a stop');p.add_argument('--check-only',action='store_true',help='join and report, build no map');a=p.parse_args(argv)
    if not .05<=a.lidar_height<=3.:stop('--lidar-height must lie in 0.05..3 m')
    for path in a.recordings:
        if not (path/'manifest.json').is_file():stop(f'{path} is not a recording (no manifest.json)')
    if a.output.exists() and not a.check_only:stop(f'{a.output} exists; choose a new name')
    stops=load_stops(a.recordings,a.shortest);print(f'{len(stops)} stops found. Joining them (up to about 10 s each)...',flush=True)
    found=join_stops([(s['cloud'],s['up']) for s in stops],a.lidar_height);poses=found['poses']
    for k,s in enumerate(stops):
        print(f"  {s['name']}: "+(f'at x {poses[k][0,3]:+.2f} m, y {poses[k][1,3]:+.2f} m from the first stop' if k in poses else f"LEFT OUT: {found['left_out'].get(k,'the stops were refused')}"),flush=True)
    if not found['accepted']:print(f"REFUSED: {found['reason']}. No map is written.");return 2
    if len(stops)-1 not in poses:print('WARNING: the last stop was left out, so the live run would look for the cart at another stop. Record the last one again on the start mark.')
    print('Check the distances above against the tape between the floor marks.')
    if a.check_only:return 0
    from core.configuration import load_config
    from core.pipeline import build_commissioned_assets
    from slam_and_twin.change_report import bend_line
    from slam_and_twin.static_twin_builder import level_line
    config=load_config(a.config);config['mapping'].update(commissioning_mode='stations',lidar_height_m=a.lidar_height,commissioning_path_refine=False,commissioning_max_step_m=50.)
    twin=build_commissioned_assets(placed_frames(stops,poses),a.output,config)[0]
    for line in filter(None,[level_line(twin.report),bend_line(twin.report)]):print(line,flush=True)
    print(f'Map of {len(poses)} stops written to {a.output}');return 0


if __name__=='__main__':raise SystemExit(main())
