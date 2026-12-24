"""How well do parked stops join? SYNTHETIC rooms: an upright L2 pattern, no people, 30 s of returns thinned to a few sweeps per stop.

    python tools/stop_trials.py --seeds 600 601 602 --out rows.jsonl
    python tools/stop_trials.py --table rows.jsonl

Per room 9 stops on a round through it, about 1.5 m apart, each with its own heading and 0.3 deg of tilt error in gravity.
--foreign puts one stop from another room among them: it must be left out. Seeds below 620 were used for tuning."""
import argparse,json,sys,time
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.path.insert(0,str(Path(__file__).resolve().parent))
from core.se3_math import inverse
from relocalization_trials import make_room,open_floor,pose_error,sweep
from slam_and_twin.stop_join import join_stops

HEIGHT=.09


def stops_in(rng,size,boxes,count=9):
    """Places on a round through the free floor, not nearer than 0.8 m and not farther than 2.4 m from the one before."""
    angles=np.linspace(0,2*np.pi,count,endpoint=False)+rng.uniform(0,2*np.pi);places=[]
    for a in angles:
        for _ in range(400):
            p=np.array([size[0]*(.5+.33*np.cos(a)),size[1]*(.5+.33*np.sin(a)),HEIGHT])+np.r_[rng.normal(0,.25,2),0]
            if open_floor(p,size,boxes):places.append(p);break
    return places


def view(rng,place,size,boxes,sweeps=30):
    """(cloud in the LiDAR frame, up as the resting IMU would give it, true pose)."""
    T=np.eye(4);T[:3,:3]=Rotation.from_euler('z',rng.uniform(-np.pi,np.pi)).as_matrix();T[:3,3]=place
    cloud=np.concatenate([sweep(rng,place,T[:3,:3],size,boxes) for _ in range(sweeps)]);up=Rotation.from_rotvec(np.radians(rng.normal(0,.3,3))).apply([0,0,1.]);return cloud,up,T


def trial(seed,foreign=False):
    rng=np.random.default_rng([seed,71]);size,boxes=make_room(seed);made=[view(rng,p,size,boxes) for p in stops_in(rng,size,boxes)]
    if foreign:other=make_room(seed+5000);made[4]=view(rng,stops_in(rng,*other)[0],*other)
    began=time.perf_counter();found=join_stops([(c,u) for c,u,_ in made],HEIGHT);row={'seed':seed,'foreign':foreign,'stops':len(made),'accepted':found['accepted'],'reason':found['reason'],
        'left_out':sorted(found['left_out']),'pairs':found['pairs'],'seconds':round(time.perf_counter()-began,1)}
    if found['accepted']:
        fix=made[0][2]@inverse(found['poses'][0]);errors=[pose_error(fix@T,made[k][2]) for k,T in found['poses'].items() if not (foreign and k==4)]
        row.update(worst_m=round(max(e[0] for e in errors),3),worst_deg=round(max(e[1] for e in errors),2),foreign_joined=bool(foreign and 4 in found['poses']))
    return row


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seeds',type=int,nargs='+',default=[]);p.add_argument('--foreign',action='store_true');p.add_argument('--out',type=Path);p.add_argument('--table',type=Path,nargs='+');a=p.parse_args()
    rows=[json.loads(line) for file in a.table or [] for line in file.read_text(encoding='utf-8').splitlines()]
    for seed in a.seeds:
        row=trial(seed,a.foreign);rows.append(row);print(json.dumps(row),flush=True)
        if a.out:
            with a.out.open('a',encoding='utf-8') as f:f.write(json.dumps(row)+'\n')
    print('SYNTHETIC')
    for kind in (False,True):
        group=[r for r in rows if r['foreign']==kind];ok=[r for r in group if r['accepted']]
        if group:print({'foreign stop':kind,'rooms':len(group),'joined':len(ok),'within 5 cm':sum(r['worst_m']<=.05 for r in ok),'worst m':max((r['worst_m'] for r in ok),default=None),
            'worst deg':max((r['worst_deg'] for r in ok),default=None),'stops left out':sum(len(r['left_out']) for r in ok),'foreign stop joined':sum(r.get('foreign_joined',False) for r in ok)})


if __name__=='__main__':main()
