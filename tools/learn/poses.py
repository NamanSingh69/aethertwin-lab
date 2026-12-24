"""Lesson 1 (docs/learn/01-poses-and-frames.md): poses and frames, with the project's own SE(3) functions.

    python tools/learn/poses.py
    python tools/learn/poses.py --turn-deg 180
"""
import _common
import numpy as np
from core.se3_math import interpolate,inverse,se3_exp,transform_points


def pose(x,y,z,heading_deg):
    """T_parent_child of a frame at (x, y, z) turned heading_deg about z: the twist's rotation part builds the matrix."""
    T=se3_exp(np.array([0,0,np.radians(heading_deg),0,0,0.]));T[:3,3]=(x,y,z);return T


def show(v):return '('+', '.join(f'{0. if abs(a)<5e-7 else a:.3f}' for a in v)+')'


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--turn-deg',type=float,default=90.,help='turn in part 3 (default 90)')
    args=p.parse_args(argv)

    T_world_cart=pose(2,1,0,90)
    ahead=transform_points(T_world_cart,[[1.,0,0]])[0]
    back=transform_points(inverse(T_world_cart),[ahead])[0]
    print('LOOK AT 1: the same point, two sets of numbers. The cart is at (2, 1) in the world, turned 90 degrees.')
    print(f'  1 m ahead of the cart, in the cart frame      : (1.000, 0.000, 0.000)')
    print(f'  the same point in the world frame             : {show(ahead)}')
    print(f'  back again with the inverse pose              : {show(back)}')

    # The camera sits 21 cm in front of the LiDAR and 2.5 cm higher (reports/lab/README.md); "front" is taken as +x
    # here, and the rotation between the two is left out: the real calibration has not been measured yet.
    T_cart_camera=pose(.21,0,.025,0);point=[[1.,0,0]]
    right=transform_points(T_world_cart@T_cart_camera,point)[0]
    wrong=transform_points(T_cart_camera@T_world_cart,point)[0]
    error=float(np.linalg.norm(right-wrong))
    print('LOOK AT 2: chaining frames. A point 1 m ahead of the camera, in the world:')
    print(f'  T_world_cart @ T_cart_camera (names meet)     : {show(right)}')
    print(f'  T_cart_camera @ T_world_cart (names do not)   : {show(wrong)}   off by {error:.3f} m')

    twist=np.array([0,0,np.radians(args.turn_deg),1.,0,0])  # [rotation, translation], core/se3_math.py
    T=se3_exp(twist);half=interpolate(np.eye(4),T,.5)[:3,3]
    print(f'LOOK AT 3: drive 1 m while turning {args.turn_deg:g} degrees, both at a steady rate (one twist).')
    print(f'  se3_exp(twist) ends at                        : {show(T[:3,3])}   not at (1, 0, 0): the path is an arc')
    print(f'  interpolate(..., 0.5), halfway along the path : {show(half)}')
    print(f'  straight-line midpoint of the two ends        : {show(T[:3,3]/2)}')
    _common.finish(args,{'world_point':ahead[:2].round(9).tolist(),'back_in_cart':back[:2].round(9).tolist(),
        'wrong_order_error_m':error,'arc_end':T[:2,3].round(9).tolist()})


if __name__=='__main__':main()
