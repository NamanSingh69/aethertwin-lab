"""Survey a saved twin: one printable page (survey.html) and survey.json. The twin is only read.

    python tools/room_survey.py <twin folder> --out <folder outside the twin> [--title "Lab 2"]

Free floor needs to know where each return was measured from: the twin's prepared_frames, or, without them, a twin
recorded from one spot. Method and limits: slam_and_twin/room_survey.py.
"""
import argparse,json,sys
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.se3_math import transform_points
from slam_and_twin.change_report import readable,scan_around
from slam_and_twin.room_survey import LABELS,NAMES,render_page,survey_room

MAX_RAYS=600000


def load_twin(path):
    """(points, sensors, rays or None, floor report, voxel size, notes), all in the twin's floor frame."""
    path=Path(path)
    with readable(path.resolve().name):return _load_twin(path)


def _load_twin(path):
    notes=[]
    with np.load(path/'measured_map.npz',allow_pickle=False) as z:
        points=z['points'];floor_transform=z['floor_transform'];poses=z['poses'];voxel=float(z['voxel_size'])
    report=json.loads((path/'reconstruction.json').read_text(encoding='utf-8'))
    if not report.get('preview_complete',True):
        notes.append('The twin keeps more points than its preview; only the preview points were surveyed.')
    sensors=transform_points(floor_transform,poses[:,:3,3]);rays=None
    if (path/'prepared_frames/manifest.json').exists():
        from ingestion.recorder_replayer import FrameReplaySequence
        frames=FrameReplaySequence(path/'prepared_frames',list(poses));share=max(1,MAX_RAYS//max(1,len(frames)));rays=[]
        for frame in frames:
            hits=frame.lidar_points[:,:3];step=max(1,int(np.ceil(len(hits)/share)));T=floor_transform@frame.sensor_pose_world
            origins=np.zeros_like(hits) if frame.lidar_origins is None else frame.lidar_origins
            rays.append((transform_points(T,origins[::step]).astype(np.float32),transform_points(T,hits[::step]).astype(np.float32)))
    elif len(sensors) and np.linalg.norm(sensors-sensors[0],axis=1).max()<.2:
        rays=[(sensors.mean(0).astype(np.float32),points.astype(np.float32))]
        notes.append('Free floor is read from the map points, taken as seen from the one recording spot.')
    return points,sensors,rays,report.get('floor_fit',{}),voxel,notes


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__.splitlines()[0]);ap.add_argument('twin');ap.add_argument('--out',required=True)
    ap.add_argument('--title',default='Room survey');args=ap.parse_args(argv)
    twin=Path(args.twin).resolve();out=Path(args.out).resolve()
    if out==twin or twin in out.parents:ap.error('--out must be outside the twin folder: the twin is only read')
    if scan_around(out):ap.error(f'--out must be outside the scan folder {scan_around(out).name}: scans are only read')
    try:points,sensors,rays,floor,voxel,notes=load_twin(twin)
    except ValueError as error:raise SystemExit(f'room survey: {error}')
    report,plan=survey_room(points,sensors,rays,floor=floor,voxel=voxel,max_rays=MAX_RAYS);report['notes']+=notes
    out.mkdir(parents=True,exist_ok=True)
    (out/'survey.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (out/'survey.html').write_text(render_page(report,plan,args.title,f'From the twin folder {twin.name}'),encoding='utf-8')
    for name in NAMES:
        entry=report['results'][name]
        value=f"not known: {entry['reason']}" if entry['value'] is None else f"{entry['value']:.2f} +/- {entry['uncertainty']:.2f}"
        extra=f" ({entry['note']})" if 'note' in entry else ''
        if 'not_seen_m2' in entry:  # what was seen free is only the least there is
            value='at least '+value;extra=f", at most {entry['at_most_m2']:.2f} (occupied {entry['occupied_m2']:.2f}, not seen {entry['not_seen_m2']:.2f})"
        print(f"{LABELS[name][0].lower()}: {value}{extra}")
    for wall in report['walls']:
        length='length not given' if wall['length_m'] is None else f"{wall['length_m']:.2f} m between corners"
        print(f"wall {wall['name']}: {length}, {wall['seen_length_fraction']:.0%} of length seen, {wall['seen_surface_fraction']:.0%} of surface")
    print(f'wrote {out/"survey.html"} and survey.json')


if __name__=='__main__':main()
