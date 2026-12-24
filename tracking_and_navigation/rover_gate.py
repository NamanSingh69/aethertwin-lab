"""SIMULATION groundwork: a pure command gate for a possible future self-driving cart. It commands no hardware.

``gate(memory, request, state, limits) -> (memory, decision)`` reads no clock, does no I/O and keeps no hidden state, so the
same inputs give the same output. It starts stopped. docs/ROVER_GATE_SIM.md says what it cannot protect against.

The caller's contract for the three free-space distances (``clearance`` to a known obstacle, ``known_free`` to the edge of
observed space, ``geofence_distance`` to a forbidden boundary): metres the footprint can travel on ANY forward path whose
heading stays within ``limits.heading_bound`` of the heading at observation time. ``free_distance`` computes exactly that.
``person_distance`` is the gap from the footprint to the nearest person in any direction. ``observation_age`` is the age of
the OLDEST sensor data behind any of these distances, ``localization_age`` that of the pose they were looked up at.
"""
from __future__ import annotations
from dataclasses import dataclass,fields
import math
import numbers

LATCHING=('startup','bad_input','clock_backwards','operator_stop','geofence','localization','command_stale')


@dataclass(frozen=True)
class Limits:
    max_speed:float=.3;max_turn:float=.6              # m/s, rad/s
    max_acceleration:float=.25;max_turn_acceleration:float=1.5
    brake:float=.5                                    # least ground deceleration of a wheel that is ASSUMED, m/s^2
    track:float=.128                                  # wheel spacing from the v2 mount design (a guess from photos)
    delay:float=.15;motor_watchdog:float=.2;tick:float=.05   # command to wheel; actuator-side silence cut-off; gate period
    margin:float=.05
    command_timeout:float=.5;observation_timeout:float=.5;localization_timeout:float=.5
    person_stop:float=.8;person_slow:float=1.5;slow_speed:float=.1
    slip_turn:float=.3                                # extra yaw rate unequal wheel slip may add, rad/s

    def __post_init__(self):
        for field in fields(self):
            value=getattr(self,field.name)
            if not _number(value) or value<=0:raise ValueError(f"Gate limit {field.name} must be finite and positive")
        if self.motor_watchdog<2*self.tick:raise ValueError("The actuator watchdog must outlast two gate ticks")
        if self.heading_bound>=math.pi/2:raise ValueError("Heading can change a quarter turn while stopping: slow the turn rate")

    @property
    def reaction(self):
        """Seconds a wheel may keep its last command, worst case: the gate falls silent, then the actuator delay."""
        return max(self.tick,self.motor_watchdog)+self.delay

    @property
    def top_speed(self):
        """Fastest wheel speed the limits allow, m/s."""
        return self.max_speed+self.max_turn*self.track/2

    @property
    def heading_bound(self):
        return (self.max_turn+self.slip_turn)*(max(self.observation_timeout,self.localization_timeout)+self.reaction+self.top_speed/self.brake)

    def stopping_distance(self,speed):
        """Stated bound: metres travelled after the wheels' highest commanded or actual speed was ``speed``."""
        return speed*self.reaction+speed*speed/(2*self.brake)


@dataclass(frozen=True)
class Request:
    speed:float;turn:float


@dataclass(frozen=True)
class State:
    time:float
    localization_valid:bool;localization_age:float|None
    observation_age:float|None;command_age:float|None
    clearance:float|None;known_free:float|None
    person_distance:float|None                        # None = not known; math.inf = none seen
    geofence_ok:bool;geofence_distance:float|None
    operator_stop:bool
    reset:bool=False


@dataclass(frozen=True)
class Memory:
    time:float|None=None;speed:float=0.;turn:float=0.
    latch:str|None='startup';reset_held:bool=True     # held: a reset input stuck high across a restart is not a press


@dataclass(frozen=True)
class Decision:
    speed:float;turn:float;reason:str;latched:bool=False


def _number(value):
    try:return isinstance(value,numbers.Real) and not isinstance(value,bool) and math.isfinite(value)
    except OverflowError:return False                 # an integer too large for a float


def _bad(request,state):
    if not (_number(request.speed) and _number(request.turn) and _number(state.time)):return True
    for name in ('localization_age','observation_age','command_age','clearance','known_free','geofence_distance','person_distance'):
        value=getattr(state,name)
        if value is None or (name=='person_distance' and _number_or_inf(value)):continue
        if not _number(value) or (name.endswith('_age') and value<0):return True
    return False


def _number_or_inf(value):
    return isinstance(value,numbers.Real) and value==math.inf


def _latching_cause(memory,request,state,limits):
    """The first condition present NOW that must latch, or None."""
    if _bad(request,state):return 'bad_input'
    if memory.time is not None and state.time<memory.time:return 'clock_backwards'
    if state.operator_stop is not False:return 'operator_stop'
    if state.geofence_ok is not True:return 'geofence'
    if state.localization_valid is not True or state.localization_age is None or state.localization_age>limits.localization_timeout:return 'localization'
    if state.command_age is None or state.command_age>limits.command_timeout:return 'command_stale'
    return None


def gate(memory:Memory,request:Request,state:State,limits:Limits):
    cause=_latching_cause(memory,request,state,limits)
    time=state.time if _number(state.time) else memory.time
    held=state.reset is not False;pressed=state.reset is True and not memory.reset_held
    latch=memory.latch or cause
    if latch is not None:
        if pressed and cause is None:                 # the reset tick itself never moves
            return Memory(time,0.,0.,None,held),Decision(0.,0.,'reset')
        return Memory(time,0.,0.,latch,held),Decision(0.,0.,latch,True)
    def stop(reason):return Memory(time,0.,0.,None,held),Decision(0.,0.,reason)
    if state.observation_age is None or state.observation_age>limits.observation_timeout:return stop('observation_stale')
    if state.person_distance is None or state.person_distance<limits.person_stop:return stop('person')

    # After a silence longer than the actuator watchdog the wheels are stopped, so the ramp starts again from zero.
    gap=0. if memory.time is None else state.time-memory.time
    previous_speed,previous_turn=(0.,0.) if gap>limits.motor_watchdog else (memory.speed,memory.turn)
    dt=min(gap,limits.tick)

    # Limited in BOTH directions while driving: an instant drop makes one wheel speed up before the other has slowed.
    step=limits.max_turn_acceleration*dt
    turn=min(max(float(request.turn),-limits.max_turn),limits.max_turn)
    turn=min(max(turn,previous_turn-step),previous_turn+step)

    speed=min(max(float(request.speed),0.),limits.max_speed)
    reason='speed_limit' if speed!=request.speed or abs(request.turn)>limits.max_turn else 'ok'
    if state.person_distance<limits.person_slow and speed>limits.slow_speed:speed,reason=limits.slow_speed,'person'

    # Stop within the nearest boundary: take off the margin and what may have been travelled since the sweep or the pose.
    travelled=limits.top_speed*max(state.observation_age,state.localization_age)
    spaces=((state.known_free,'unknown_ahead'),(state.clearance,'clearance'),(state.geofence_distance,'geofence'))
    missing=next((name for value,name in spaces if value is None),None)
    if missing is not None:room,boundary=0.,'geofence' if missing=='geofence' else 'unknown_ahead'
    else:room,boundary=min(spaces,key=lambda item:item[0])
    room-=limits.margin+travelled
    wheel=0.
    if room>0:wheel=limits.brake*(-limits.reaction+math.sqrt(limits.reaction**2+2*room/limits.brake))
    allowed=max(0.,wheel-abs(turn)*limits.track/2)
    if room<=0:speed,reason=0.,boundary
    elif speed>allowed:speed,reason=allowed,boundary

    ramp=previous_speed+limits.max_acceleration*dt
    if speed>ramp:speed=ramp;reason='acceleration' if reason in ('ok','speed_limit') else reason
    return Memory(time,speed,turn,None,held),Decision(speed,turn,reason)


def free_distance(circles,walls,radius,half_angle,limit):
    """Metres a disc of ``radius`` can travel on any path whose heading stays within +/-``half_angle`` of +X.

    Cart frame. ``circles`` are (x, y, r); ``walls`` are half-planes (nx, ny, gap): unit normal from the cart toward the
    boundary and the distance from the cart centre to it. Exact for the circular sector that contains every such path.
    """
    best=float(limit)
    for x,y,r in circles:
        reach=radius+r;distance=math.hypot(x,y)
        if distance<=reach:return 0.
        angle=math.atan2(y,x)
        if abs(angle)<=half_angle:best=min(best,distance-reach);continue
        edge=math.copysign(half_angle,angle);along=x*math.cos(edge)+y*math.sin(edge);across=abs(y*math.cos(edge)-x*math.sin(edge))
        if along>0 and across<reach:best=min(best,max(0.,along-math.sqrt(reach*reach-across*across)))
    for nx,ny,gap in walls:
        if gap<=radius:return 0.
        toward=math.cos(max(0.,abs(math.atan2(ny,nx))-half_angle))
        if toward>1e-9:best=min(best,(gap-radius)/toward)
    return best
