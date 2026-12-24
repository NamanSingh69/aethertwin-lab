"""Multi-object tracking scores against known ground truth, on the ground plane (CLEAR MOT and IDF1).

A frame is (time_s, truth, tracks): truth [(walker id, x, y[, visible])], tracks [(track id, x, y[, predicted])].

  matching   per frame, a walker and a track can match within match_m. A pair matched before is kept while it stays
             within match_m (CLEAR MOT); the rest are assigned for the most matches, then the least distance.
  recall     matched walker-frames / walker-frames with the walker in the room (occluded walkers count as missed);
             recall_visible counts only the frames marked visible.
  MOTA       1 - (misses + false positives + identity switches) / walker-frames.
  id_switches  a walker matched to another track id than the last time, gap or not (also after leaving the room).
  fragments  times a walker who is in the room goes from unmatched back to matched after having been matched.
  IDF1       identity F1 under the one walker-to-track-id assignment that agrees in the most frames.
  false track  a track id matched to a walker in fewer than half of its frames; false_tracks_per_min per minute of run.
  position error  horizontal distance of the matched pairs.
  fp_predicted     false positives that are coasted positions (the track was not measured in that frame).
  fp_near_walker   false positives within match_m of a walker (a second track on somebody).
"""
from __future__ import annotations
import numpy as np
from scipy.optimize import linear_sum_assignment

MATCH_M=.5
_COUNTS=('frames','gt','gt_visible','tp','tp_visible','fp','fn','id_switches','fragments','idtp','track_positions','track_ids','false_tracks','walkers','matched_ids','fp_predicted','fp_near_walker')


def _ratios(m):
    ratio=lambda a,b:a/b if b else None
    errors=np.asarray(m['errors'],float);some=len(errors)>0
    m.update(recall=ratio(m['tp'],m['gt']),recall_visible=ratio(m['tp_visible'],m['gt_visible']),precision=ratio(m['tp'],m['tp']+m['fp']),
        mota=None if not m['gt'] else 1-(m['fn']+m['fp']+m['id_switches'])/m['gt'],
        idf1=ratio(2*m['idtp'],m['gt']+m['track_positions']),ids_per_walker=ratio(m['matched_ids'],m['walkers']),
        false_tracks_per_min=ratio(m['false_tracks'],m['duration_s']/60),false_positive_frames_per_min=ratio(m['fp'],m['duration_s']/60),
        position_error_mean_m=float(errors.mean()) if some else None,position_error_median_m=float(np.median(errors)) if some else None,
        position_error_p95_m=float(np.percentile(errors,95)) if some else None)
    return m


def score(frames,match_m=MATCH_M):
    m={key:0 for key in _COUNTS};errors=[];previous={};last={};lost=set();together={};lengths={};hits={};seen={};walkers=set()
    times=[f[0] for f in frames]
    for _,truth,tracks in frames:
        ids=[t[0] for t in tracks]
        if len(set(ids))!=len(ids) or len({g[0] for g in truth})!=len(truth):raise ValueError('An id is listed twice in one frame')
        m['frames']+=1;m['gt']+=len(truth);m['track_positions']+=len(tracks)
        distance=np.array([[np.hypot(g[1]-t[1],g[2]-t[2]) for t in tracks] for g in truth]).reshape(len(truth),len(tracks))
        for k,t in enumerate(tracks):lengths[t[0]]=lengths.get(t[0],0)+1
        for i,g in enumerate(truth):
            walkers.add(g[0])
            for k,t in enumerate(tracks):
                if distance[i,k]<=match_m:together[g[0],t[0]]=together.get((g[0],t[0]),0)+1
        pairs={}
        for i,g in enumerate(truth):
            k=next((k for k,t in enumerate(tracks) if t[0]==previous.get(g[0])),None)
            if k is not None and distance[i,k]<=match_m and k not in pairs.values():pairs[i]=k
        rows=[i for i in range(len(truth)) if i not in pairs];columns=[k for k in range(len(tracks)) if k not in pairs.values()]
        if rows and columns:
            sub=distance[np.ix_(rows,columns)]
            for r,c in zip(*linear_sum_assignment(np.where(sub<=match_m,sub,1e6))):
                if sub[r,c]<=match_m:pairs[rows[r]]=columns[c]
        for i,g in enumerate(truth):
            visible=len(g)<4 or bool(g[3]);m['gt_visible']+=visible
            if i not in pairs:
                m['fn']+=1
                if g[0] in last:lost.add(g[0])
                continue
            track=tracks[pairs[i]][0];m['tp']+=1;m['tp_visible']+=visible;errors.append(float(distance[i,pairs[i]]))
            hits[track]=hits.get(track,0)+1;seen.setdefault(g[0],set()).add(track)
            if g[0] in last and last[g[0]]!=track:m['id_switches']+=1
            if g[0] in lost:m['fragments']+=1;lost.discard(g[0])
            last[g[0]]=track
        previous={truth[i][0]:tracks[k][0] for i,k in pairs.items()}
        matched=set(pairs.values())
        for k,t in enumerate(tracks):
            if k in matched:continue
            m['fp']+=1;m['fp_predicted']+=len(t)>3 and bool(t[3]);m['fp_near_walker']+=bool((distance[:,k]<=match_m).any())
    gt_ids=sorted(walkers);track_ids=sorted(lengths)
    if gt_ids and track_ids:
        overlap=np.array([[together.get((g,t),0) for t in track_ids] for g in gt_ids])
        m['idtp']=int(overlap[linear_sum_assignment(overlap,maximize=True)].sum())
    m.update(track_ids=len(track_ids),false_tracks=sum(hits.get(t,0)*2<lengths[t] for t in track_ids),walkers=len(seen),
        matched_ids=sum(map(len,seen.values())),errors=errors,
        duration_s=float(times[-1]-times[0]+np.median(np.diff(times))) if len(times)>1 else 0.)
    return _ratios(m)


def pool(results):
    """One result over several runs: counts, durations and matched errors add; the ratios are recomputed."""
    m={key:sum(r[key] for r in results) for key in _COUNTS}
    m.update(duration_s=float(sum(r['duration_s'] for r in results)),errors=[e for r in results for e in r['errors']])
    return _ratios(m)
