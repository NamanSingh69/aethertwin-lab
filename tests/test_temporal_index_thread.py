"""The search in the previous frame runs on a side thread while the calling thread builds the current frame's indices: the
interpreter lock is free during a cKDTree query. The indices must equal the verbatim copy of the old code."""
import threading
import numpy as np
import pytest
import torch
import perception_ml.spatial_indices as module
from test_aide2_perception_exact import old_build_spatial_index_pack,same_pack


def clouds(n,m,seed=0):
    rng=np.random.default_rng(seed);a=rng.normal(0,2,(n,3)).astype(np.float32);return a,(np.floor(a[rng.integers(0,n,m)]/.18)*.18).astype(np.float32)


@pytest.mark.parametrize('n,m',[(1400,1380),(module.SIDE_THREAD_MIN if hasattr(module,'SIDE_THREAD_MIN') else 512,5),(511,700),(1400,1),(3,2),(1400,0),(0,10)])
def test_the_indices_are_identical(n,m):
    a,b=clouds(max(n,1),m);a=a[:n]
    for kwargs in (dict(),dict(neighbors=8,temporal_neighbors=5)):
        for previous in (b,torch.as_tensor(b),None):same_pack(module.build_spatial_index_pack(a,previous_coords=previous,**kwargs),old_build_spatial_index_pack(a,previous_coords=previous,**kwargs))


def test_only_the_temporal_search_leaves_the_calling_thread_and_the_thread_ends(monkeypatch):
    a,b=clouds(1400,1390);made=[];tree=module.cKDTree
    monkeypatch.setattr(module,'cKDTree',lambda points:(made.append((len(points),threading.get_ident())),tree(points))[1])
    before=set(threading.enumerate());module.build_spatial_index_pack(a,previous_coords=b);me=threading.get_ident()
    assert sorted((n,ident==me) for n,ident in made)==[(256,True),(1390,False),(1400,True)] and set(threading.enumerate())==before


def test_a_failure_of_the_side_search_reaches_the_caller(monkeypatch):
    a,b=clouds(1400,1390);tree=module.cKDTree
    def broken(points):
        if len(points)==1390:raise RuntimeError('no tree')
        return tree(points)
    monkeypatch.setattr(module,'cKDTree',broken)
    with pytest.raises(RuntimeError,match='no tree'):module.build_spatial_index_pack(a,previous_coords=b)
    monkeypatch.undo();bad=b.copy();bad[0,0]=np.nan
    with pytest.raises(ValueError,match='finite'):module.build_spatial_index_pack(a,previous_coords=bad)
