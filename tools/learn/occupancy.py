"""Lesson 4 (docs/learn/04-occupancy-and-unseen.md): evidence per cell, and why "unseen" is not "empty".

    python tools/learn/occupancy.py
    python tools/learn/occupancy.py --decay 0.96

All geometry is SYNTHETIC. Voxel size and decay are read from config/system_config.yaml.
"""
import _common
import numpy as np
from core.configuration import load_config
from relocalization_trials import cast,sweep
from slam_and_twin.change_report import change_report
from slam_and_twin.log_odds_octomap import SparseMultiReturnVoxelMap
from tracking_and_navigation.safe_corridor_planner import PlannerGrid,SafeCorridorPlanner

MAPPING=load_config(_common.ROOT/'config/system_config.yaml')['mapping']


def returns(xyz):
    """(N,7) sensor returns; only x, y, z matter to the map here."""
    return np.c_[xyz,np.ones((len(xyz),4))]


def one_cell(decay):
    """One cell 1 m ahead: a beam stops in it, then three beams pass through it, 0.1 s apart."""
    voxels=SparseMultiReturnVoxelMap(MAPPING['voxel_size'],decay,ray_backend='reference')
    sensor=[.09,.09,.09];here=[1.,.09,.09];values=[]
    for step,end in enumerate([here]+[[2.,.09,.09]]*3):
        voxels.voxelize_and_update(returns([end]),timestamp=step*.1,origin=sensor,return_state=False)
        values.append(float(voxels.query([here])[0]))
    return values


def word(value):return 'occupied' if value>.4 else 'free' if value<-.2 else 'undecided'


def forgotten_after(decay,passes):
    """Seconds without a new look until a cell crossed by `passes` beams no longer counts as free (value >= -0.2)."""
    voxels=SparseMultiReturnVoxelMap(.2,decay,ray_backend='reference')
    for step in range(passes):voxels.voxelize_and_update(returns([[2.,.1,.1]]),timestamp=step*.1,origin=[.1,.1,.1],return_state=False)
    last=voxels.timestamp
    for step in range(1,3000):
        voxels.timestamp=last+step*.1  # the map's clock moves on and nothing looks at the cell
        if voxels.query([[1.,.1,.1]])[0]>=-.2:return round(step*.1,1)


def top_view(decay):
    """One sweep in a 3.9 x 2.9 m room with a box in front of the sensor, drawn from above."""
    size=np.array([3.9,2.9,2.]);box=np.array([[1.5,1.1,0,1.7,1.9,1.]]);sensor=np.array([.5,1.5,.1])
    angle=np.linspace(-np.pi,np.pi,1440,endpoint=False);rays=np.c_[np.cos(angle),np.sin(angle),0*angle]
    voxels=SparseMultiReturnVoxelMap(.2,decay,ray_backend='reference')
    voxels.voxelize_and_update(returns(sensor+rays*cast(sensor,rays,size,box)[:,None]),timestamp=0.,origin=sensor,return_state=False)
    rows=[]
    for j in range(14,-1,-1):
        centres=np.c_[(np.arange(20)+.5)*.2,np.full(20,(j+.5)*.2),np.full(20,.1)]
        value,known=voxels.query(centres,return_known=True)
        row=['?' if not k else {'occupied':'#','free':'.','undecided':'+'}[word(v)] for v,k in zip(value,known)]
        if j==7:row[2]='S'
        rows.append('    '+''.join(row))
    grid=PlannerGrid.from_voxel_map(voxels,bounds=(0,4,0,3,0,.2),resolution=.2)
    planner=SafeCorridorPlanner(grid,radius=.05)
    behind=[2.3,1.5,.1];ahead=[1.1,1.5,.1]
    known=bool(voxels.query([behind],return_known=True)[1][0])
    return rows,known,float(voxels.query([behind])[0]),planner.segment_clear(behind,behind),planner.segment_clear(ahead,ahead)


def changes():
    """Scan, remove a box, scan again: once from the same spot, once with a screen standing in the way."""
    size=np.array([6.,4.,2.5]);place=np.array([1.,2.,.2]);thing=[3.,1.7,0,3.5,2.3,.8];screen=[2.,1.2,0,2.1,2.8,2.]
    def scan(boxes,seed):
        rng=np.random.default_rng(seed)
        points=np.concatenate([sweep(rng,place,np.eye(3),size,np.array(boxes).reshape(-1,6)) for _ in range(4)])
        return [(points+place,place)]
    before=scan([thing],1)
    def summary(report):return {'disappeared':len(report['disappeared']),'appeared':len(report['appeared']),'unseen_share':report['unseen_share']}
    return summary(change_report(before,scan([],2))),summary(change_report(before,scan([screen],3)))


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--decay',type=float,default=MAPPING['decay_rate'],help='per 0.1 s (default from the config)')
    args=p.parse_args(argv)
    values=one_cell(args.decay)
    print(f"LOOK AT 1: one cell, decay {args.decay:g} per 0.1 s. A hit adds 0.85; a beam passing through takes 0.4 away.")
    for label,value in zip(('a beam stops here','one beam passes','a second passes','a third passes'),values):
        print(f'  {label:20s} value {value:+.3f}  {word(value)}')

    rows,known,value,behind,ahead=top_view(args.decay)
    print('LOOK AT 2: one sweep seen from above. S sensor, # occupied, . free, ? never observed, + seen but undecided.')
    print('\n'.join(rows))
    print(f'  behind the box: known={known}, value {value:+.3f}. The planner may stand there: {behind}; in front of the box: {ahead}')

    once,most=forgotten_after(args.decay,1),forgotten_after(args.decay,40)
    print('LOOK AT 3: with nothing looking at it, a free cell stops counting as free')
    print(f'  after {once:.1f} s if one beam crossed it, after {most:.1f} s if 40 did.')

    removed,hidden=changes()
    print('LOOK AT 4: change report after a box was taken away (slam_and_twin/change_report.py).')
    for label,r in (('same view',removed),('screen in the way',hidden)):
        print(f"  {label:18s} disappeared {r['disappeared']}, appeared {r['appeared']}, share of the old surface not seen again {r['unseen_share']:.3f}")
    _common.finish(args,{'cell_values':values,'behind_wall_known':known,'planner_blocks_unseen':not behind and ahead,
        'free_forgotten_after_s':once,'removed':removed,'hidden':hidden})


if __name__=='__main__':main()
