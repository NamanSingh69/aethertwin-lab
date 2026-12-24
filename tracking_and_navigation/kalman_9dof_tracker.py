"""CA/CV Kalman tracking with gated, multi-cue Hungarian association.

The CA model has nine states [position, velocity, acceleration]; its covariance
uses integrated continuous white jerk. CV uses six states and white acceleration.
Scene flow is a displacement in metres, divided by its measured dt exactly once.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from scipy.linalg import block_diag
from scipy.optimize import linear_sum_assignment
from scipy.stats import chi2
from core.contracts import Detection3D,TrackedEntity3D,SemanticClass
from .geometry import OBB,fit_box,generalized_iou_3d
from functools import lru_cache

PERSON=int(SemanticClass.HUMAN_PEDESTRIAN)
PERSON_HEIGHT_NOISE=.25   # m: scatter of a person detection's centre height, which follows the part of the body that was hit
PERSON_PART_DISTANCE=.3   # m on the ground plane: nearer person detections are parts of one body (bodies are wider apart)


@lru_cache(maxsize=64)
def _gate(probability,dimension):
    """Mahalanobis gate; chi2.ppf is slow and was recomputed for every track-detection pair."""
    return float(chi2.ppf(probability,dimension))


def transition_and_noise(dt,model="ca",spectral_density=.8):
    if not np.isfinite(dt) or dt<=0: raise ValueError("Kalman dt must be positive")
    I=np.eye(3)
    if model=="ca":
        F=np.eye(9); F[:3,3:6]=dt*I; F[:3,6:9]=.5*dt**2*I; F[3:6,6:9]=dt*I
        temporal=np.array([[dt**5/20,dt**4/8,dt**3/6],
                           [dt**4/8,dt**3/3,dt**2/2],
                           [dt**3/6,dt**2/2,dt]])
    elif model=="cv":
        F=np.eye(6); F[:3,3:6]=dt*I
        temporal=np.array([[dt**3/3,dt**2/2],[dt**2/2,dt]])
    else: raise ValueError("model must be 'ca' or 'cv'")
    return F,np.kron(temporal,I)*float(spectral_density)


def _measurement(detection,dt,state_dimension,position_noise):
    use_flow=bool(detection.flow_valid) and dt>0
    dimension=6 if use_flow else 3
    H=np.zeros((dimension,state_dimension)); H[:3,:3]=np.eye(3)
    z=np.asarray(detection.position,dtype=float)
    R=np.eye(dimension)*position_noise**2
    if use_flow:
        H[3:6,3:6]=np.eye(3)
        z=np.r_[z,np.asarray(detection.flow,dtype=float)/dt]
        # flow_variance is displacement variance [m^2].
        R[3:,3:]=np.eye(3)*max(float(detection.flow_variance)/dt**2,1e-6)
    return z,H,R


def _is_person(d): return int(np.argmax(d.class_probs))==PERSON


def join_person_parts(detections):
    """Person detections closer than PERSON_PART_DISTANCE on the ground plane (legs under a torso) become one detection
    with a box around all their points; every other detection is returned untouched."""
    groups=[]
    for d in detections:
        near,apart=[],[]
        for g in groups:
            (near if _is_person(d) and any(_is_person(o) and np.hypot(*(o.position-d.position)[:2])<=PERSON_PART_DISTANCE for o in g) else apart).append(g)
        groups=apart+[[*(o for g in near for o in g),d]]
    out=[]
    for g in groups:
        if len(g)==1: out.append(g[0]); continue
        points=np.concatenate([d.points for d in g]); share=np.array([len(d.points) for d in g],float); share/=share.sum()
        mean=lambda name:sum(w*getattr(d,name) for w,d in zip(share,g)); position,size,rotation=fit_box(points)
        out.append(Detection3D(position,size,rotation,mean('class_probs'),mean('flow'),mean('embedding'),points,mean('eigen'),
            all(d.flow_valid for d in g),float(mean('flow_variance'))))
    return out


@dataclass
class _Track:
    identifier: int
    x: np.ndarray
    covariance: np.ndarray
    detection: Detection3D
    probabilities: np.ndarray
    embedding: np.ndarray
    last_seen: float
    hits: int=1
    missed: int=0
    votes: tuple=()     # C47: per observed frame, the argmax of the smoothed probabilities (last n only)
    reported: int=-1    # C47: the persisted class reported for this track (-1 before the first report)


class KalmanMultiObjectTracker:
    def __init__(self,model="ca",max_age=1.,position_noise=.08,
                 process_noise=.8,gate_probability=.99,min_hits=1,
                 weights=(1.,2.,.5),person_confirm_frames=1,person_confirm_window=1,established_first=False,stable_people=False):
        if model not in ("ca","cv"): raise ValueError("Unknown motion model")
        if max_age<=0 or min_hits<1 or not 0<gate_probability<1:
            raise ValueError("Invalid tracker lifetime/gate")
        # C47 (opt-in, BEHAVIOUR-CHANGING when k>1, APPROXIMATE as a person filter): report HUMAN_PEDESTRIAN only after
        # it won >= k of the track's last n observed frames; before that the track keeps its previously reported class
        # (a new track: its most probable non-person class; SemanticClass has no "unknown"). k=1 is the code before C47.
        k,n=int(person_confirm_frames),int(person_confirm_window)
        if k<1 or n<1 or (k>1 and n<k): raise ValueError("person_confirm_frames must be >= 1 and <= person_confirm_window")
        self.person_confirm_frames=k; self.person_confirm_window=n
        # Opt-in, BEHAVIOUR-CHANGING (reports/tracking/README.md, SYNTHETIC evidence): tracks seen twice or more are
        # assigned before tracks seen once. A newborn has its covariance from broad priors, so it is near everything in
        # Mahalanobis terms and can take the identity of an established track after one detection outside the gate.
        self.established_first=bool(established_first)
        # Opt-in, BEHAVIOUR-CHANGING (reports/tracking/README.md, SYNTHETIC evidence): person detections that are parts of
        # one body are joined, their height is trusted to PERSON_HEIGHT_NOISE instead of position_noise, and established
        # tracks go first. Nothing is hidden: tracks seen once or unseen for up to max_age still reach every consumer.
        self.stable_people=bool(stable_people)
        self.model=model; self.dimension=9 if model=="ca" else 6
        self.max_age=float(max_age); self.position_noise=float(position_noise)
        self.process_noise=float(process_noise); self.gate_probability=gate_probability
        self.min_hits=int(min_hits); self.weights=np.asarray(weights)
        self.tracks=[]; self.next_id=1; self.timestamp=None

    def reset(self):
        self.tracks=[]; self.next_id=1; self.timestamp=None

    def _measure(self,d,dt):
        z,H,R=_measurement(d,dt,self.dimension,self.position_noise)
        if self.stable_people and _is_person(d): R[2,2]=PERSON_HEIGHT_NOISE**2
        return z,H,R

    def _create(self,d,timestamp,dt):
        x=np.zeros(self.dimension); x[:3]=d.position
        if d.flow_valid: x[3:6]=np.asarray(d.flow)/dt
        P=np.eye(self.dimension); P[:3,:3]*=self.position_noise**2
        if self.stable_people and _is_person(d): P[2,2]=PERSON_HEIGHT_NOISE**2
        if d.flow_valid: P[3:6,3:6]*=max(d.flow_variance/dt**2,.01)
        probabilities=np.maximum(np.asarray(d.class_probs,dtype=float),1e-8)
        probabilities/=probabilities.sum()
        t=_Track(self.next_id,x,P,d,probabilities,np.array(d.embedding,dtype=float),timestamp)
        self.next_id+=1; return t

    def _validate_detection(self,d):
        if np.asarray(d.position).shape!=(3,) or np.asarray(d.size).shape!=(3,):
            raise ValueError("Detection center and size must have shape (3,)")
        if np.asarray(d.class_probs).shape!=(7,) or np.any(np.asarray(d.class_probs)<0):
            raise ValueError("Detection probabilities must be seven nonnegative values")
        if np.sum(d.class_probs)<=0 or not np.isfinite(np.r_[d.position,d.size,d.class_probs,d.flow]).all():
            raise ValueError("Invalid detection values")
        OBB(d.position,np.asarray(d.size)/2,d.rotation)

    def update(self,detections,timestamp,dt=.1):
        detections=list(detections); timestamp=float(timestamp)
        if not np.isfinite(timestamp): raise ValueError("Invalid timestamp")
        if self.timestamp is not None:
            elapsed=timestamp-self.timestamp
            if elapsed<=0: raise ValueError("Tracker timestamps must strictly increase")
        else: elapsed=float(dt)
        if dt<=0: raise ValueError("Observation dt must be positive")
        for d in detections: self._validate_detection(d)
        if self.stable_people: detections=join_person_parts(detections)
        self.tracks=[t for t in self.tracks if timestamp-t.last_seen<=self.max_age]
        F,Q=transition_and_noise(elapsed,self.model,self.process_noise)
        for t in self.tracks:
            t.x=F@t.x; t.covariance=F@t.covariance@F.T+Q; t.missed+=1
        cost=np.full((len(self.tracks),len(detections)),1e9)
        for i,t in enumerate(self.tracks):
            a=OBB(t.x[:3],np.maximum(t.detection.size,.01)/2,t.detection.rotation)
            for j,d in enumerate(detections):
                z,H,R=self._measure(d,dt)
                residual=z-H@t.x; S=H@t.covariance@H.T+R
                mahal=float(residual@np.linalg.solve(S,residual))
                if mahal>_gate(float(self.gate_probability),len(z)): continue
                b=OBB(d.position,np.maximum(d.size,.01)/2,d.rotation)
                norm=np.linalg.norm(t.embedding)*np.linalg.norm(d.embedding)
                cosine=(1-float(t.embedding@d.embedding)/norm) if norm>1e-12 and len(t.embedding)==len(d.embedding) else 1.
                cost[i,j]=self.weights@[np.sqrt(max(mahal,0)),1-generalized_iou_3d(a,b),cosine]
        matched_detections=set()
        if cost.size:
            # established_first: the penalty on tracks seen once is above any sum of real costs and far below the gated
            # 1e9, so the number of matches stays the same and established tracks get theirs first.
            ranked=cost+1e4*np.array([t.hits<2 for t in self.tracks])[:,None] if self.established_first or self.stable_people else cost
            rows,columns=linear_sum_assignment(ranked)
            for i,j in zip(rows,columns):
                if cost[i,j]>=1e8: continue
                t=self.tracks[i]; d=detections[j]
                z,H,R=self._measure(d,dt)
                S=H@t.covariance@H.T+R
                K=np.linalg.solve(S,H@t.covariance).T
                t.x=t.x+K@(z-H@t.x)
                A=np.eye(self.dimension)-K@H
                # Joseph form preserves positive semidefiniteness under roundoff.
                t.covariance=A@t.covariance@A.T+K@R@K.T
                t.covariance=(t.covariance+t.covariance.T)/2
                p=np.asarray(d.class_probs,dtype=float); p=p/p.sum()
                t.probabilities=.75*t.probabilities+.25*p
                t.embedding=.75*t.embedding+.25*d.embedding if len(t.embedding)==len(d.embedding) else np.array(d.embedding)
                t.detection=d; t.last_seen=timestamp; t.hits+=1; t.missed=0
                matched_detections.add(j)
        self.tracks.extend(self._create(d,timestamp,dt) for j,d in enumerate(detections) if j not in matched_detections)
        self.timestamp=timestamp
        if self.person_confirm_frames>1:
            for t in self.tracks: self._persist_class(t)
        return [self._snapshot(t) for t in self.tracks if t.hits>=self.min_hits]

    def _persist_class(self,t):
        """C47: votes count observed frames only (created or matched now); a predicted frame adds no class evidence."""
        person=int(SemanticClass.HUMAN_PEDESTRIAN); raw=int(t.probabilities.argmax())
        if not t.missed: t.votes=(t.votes+(raw,))[-self.person_confirm_window:]
        if raw!=person or t.votes.count(person)>=self.person_confirm_frames: t.reported=raw
        elif t.reported<0: t.reported=int(np.where(np.arange(len(t.probabilities))==person,-np.inf,t.probabilities).argmax())

    def _snapshot(self,t):
        d=t.detection; position=t.x[:3].copy(); velocity=t.x[3:6].copy()
        acceleration=t.x[6:9].copy() if self.dimension==9 else np.zeros(3)
        obb=OBB(position,np.maximum(d.size,.01)/2,d.rotation)
        corners=obb.corners
        horizon=np.arange(0.,2.01,.2)
        trajectory=position+horizon[:,None]*velocity+.5*horizon[:,None]**2*acceleration
        shift=position-np.asarray(d.position)
        label=int(t.probabilities.argmax()) if self.person_confirm_frames==1 else t.reported
        return TrackedEntity3D(t.identifier,SemanticClass(label),
            t.probabilities.copy(),float(t.probabilities[label]),position,velocity,
            acceleration,np.asarray(d.flow).copy(),float(np.linalg.norm(velocity)),
            float(np.arctan2(velocity[1],velocity[0])),corners.min(0),corners.max(0),
            corners,np.asarray(d.points)+shift,np.asarray(d.eigen).copy(),float("inf"),
            trajectory,covariance=t.covariance.copy(),last_observed_timestamp=t.last_seen,
            state_kind='predicted' if t.missed else 'measurement_updated')


# Name retained for callers familiar with the original specification.
Kalman9DoFTracker=KalmanMultiObjectTracker
