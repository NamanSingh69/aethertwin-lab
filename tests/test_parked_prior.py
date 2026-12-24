"""Where the live run first looks for the parked cart."""
from types import SimpleNamespace
import numpy as np
from slam_and_twin.global_relocalization import parked_prior


def test_a_map_of_the_first_stretch_expects_the_cart_on_the_mark_it_began_on():
    first,last=np.eye(4),np.eye(4);last[0,3]=5.;twin=lambda report:SimpleNamespace(poses=[first,last],report=report)
    assert parked_prior(twin({'commissioning':{'until_s':200.}}))[0,3]==0. and parked_prior(twin({'commissioning':{'until_s':None}}))[0,3]==5.
    assert parked_prior(twin({}))[0,3]==5. and parked_prior(SimpleNamespace(poses=[first,last]))[0,3]==5.
