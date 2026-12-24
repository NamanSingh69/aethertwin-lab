"""SIMULATION groundwork: the pure command gate. No hardware is involved and no safety claim follows."""
from dataclasses import replace
import math
import pytest
from tracking_and_navigation.rover_gate import Limits,Memory,Request,State,free_distance,gate

L=Limits()
GOOD=State(time=0.,localization_valid=True,localization_age=0.,observation_age=0.,command_age=0.,clearance=3.,known_free=3.,
           person_distance=math.inf,geofence_ok=True,geofence_distance=3.,operator_stop=False)
GO=Request(.2,0.)


def drive(memory,state,request=GO,ticks=40):
    """Tick the gate with a constant state; returns the final memory and decision."""
    for _ in range(ticks):
        state=replace(state,time=memory.time+L.tick)
        memory,decision=gate(memory,request,state,L)
    return memory,decision


def armed(request=GO,ticks=40):
    memory,_=gate(Memory(),request,GOOD,L)
    memory,_=gate(memory,request,replace(GOOD,time=L.tick,reset=True),L)
    return drive(memory,GOOD,request,ticks)


def test_default_is_stopped_until_an_explicit_reset():
    memory,decision=gate(Memory(),GO,GOOD,L)
    assert (decision.speed,decision.turn,decision.reason,decision.latched)==(0.,0.,'startup',True)
    memory,decision=drive(memory,GOOD)
    assert decision.speed==0. and decision.latched
    memory,decision=gate(memory,GO,replace(GOOD,time=memory.time+L.tick,reset=True),L)
    assert (decision.speed,decision.reason,decision.latched)==(0.,'reset',False)   # the reset tick itself never moves
    memory,decision=drive(memory,GOOD)
    assert decision.speed==pytest.approx(.2) and decision.reason=='ok'


def test_a_reset_held_down_across_a_restart_does_not_count():
    memory=Memory()
    for k in range(10):
        memory,decision=gate(memory,GO,replace(GOOD,time=k*L.tick,reset=True),L)
        assert decision.latched and decision.speed==0.


@pytest.mark.parametrize('change,reason',[
    ({'command_age':L.command_timeout+.01},'command_stale'),({'command_age':None},'command_stale'),
    ({'localization_valid':False},'localization'),({'localization_valid':1},'localization'),
    ({'localization_age':L.localization_timeout+.01},'localization'),({'localization_age':None},'localization'),
    ({'operator_stop':True},'operator_stop'),({'geofence_ok':False},'geofence'),
    ({'operator_stop':None},'operator_stop'),({'geofence_ok':None},'geofence'),
])
def test_latching_stops_hold_until_reset(change,reason):
    memory,decision=armed()
    memory,decision=gate(memory,GO,replace(GOOD,time=memory.time+L.tick,**change),L)
    assert (decision.speed,decision.turn,decision.reason,decision.latched)==(0.,0.,reason,True)
    memory,decision=drive(memory,GOOD)
    assert decision.speed==0. and decision.reason==reason                       # condition gone, still stopped
    memory,_=gate(memory,GO,replace(GOOD,time=memory.time+L.tick,reset=True),L)
    memory,decision=drive(memory,GOOD)
    assert decision.speed==pytest.approx(.2)


def test_reset_is_refused_while_the_cause_is_still_there():
    memory,_=armed()
    memory,decision=drive(memory,replace(GOOD,operator_stop=True),ticks=1)
    for press in (True,False,True):
        memory,decision=gate(memory,GO,replace(GOOD,time=memory.time+L.tick,operator_stop=True,reset=press),L)
        assert decision.latched and decision.speed==0.


@pytest.mark.parametrize('field,value',[('time',math.nan),('time',math.inf),('time',None),('observation_age',math.nan),
    ('observation_age',-.1),('command_age',-.1),('localization_age',math.inf),('clearance',math.nan),('clearance',math.inf),
    ('known_free',-math.inf),('geofence_distance',math.nan),('person_distance',math.nan),('person_distance',-math.inf),('clearance','2')])
def test_non_finite_and_impossible_inputs_latch_a_stop(field,value):
    memory,_=armed()
    state=replace(GOOD,time=memory.time+L.tick)
    memory,decision=gate(memory,GO,replace(state,**{field:value}),L)
    assert (decision.speed,decision.turn,decision.reason,decision.latched)==(0.,0.,'bad_input',True)
    assert math.isfinite(memory.time)


@pytest.mark.parametrize('request_',[Request(math.nan,0.),Request(.1,math.inf),Request(None,0.),Request(.1,'left')])
def test_non_finite_requests_latch_a_stop(request_):
    memory,_=armed()
    memory,decision=gate(memory,request_,replace(GOOD,time=memory.time+L.tick),L)
    assert (decision.speed,decision.reason,decision.latched)==(0.,'bad_input',True)


def test_a_clock_going_backwards_latches_and_recovers_after_reset():
    memory,_=armed()
    memory,decision=gate(memory,GO,replace(GOOD,time=memory.time-1.),L)
    assert (decision.speed,decision.reason,decision.latched)==(0.,'clock_backwards',True)
    memory,_=gate(memory,GO,replace(GOOD,time=memory.time+L.tick,reset=True),L)
    memory,decision=drive(memory,GOOD)
    assert decision.speed==pytest.approx(.2)


@pytest.mark.parametrize('change,reason,turns',[
    ({'observation_age':L.observation_timeout+.01},'observation_stale',False),({'observation_age':None},'observation_stale',False),
    ({'person_distance':None},'person',False),({'person_distance':L.person_stop-.01},'person',False),
    ({'clearance':L.margin},'clearance',True),({'known_free':0.},'unknown_ahead',True),({'known_free':None},'unknown_ahead',True),
    ({'clearance':None},'unknown_ahead',True),({'geofence_distance':0.},'geofence',True),({'geofence_distance':None},'geofence',True),
])
def test_transient_stops_clear_by_themselves(change,reason,turns):
    memory,_=armed(Request(.2,.3))
    memory,decision=gate(memory,Request(.2,.3),replace(GOOD,time=memory.time+L.tick,**change),L)
    assert (decision.speed,decision.reason,decision.latched)==(0.,reason,False)
    assert (decision.turn!=0.)==turns     # a free-space stop may still turn in place; a data or person stop may not
    memory,decision=drive(memory,GOOD)
    assert decision.speed==pytest.approx(.2) and decision.reason=='ok'


def test_speed_turn_rate_and_acceleration_are_limited():
    memory,_=gate(Memory(),GO,GOOD,L)
    memory,_=gate(memory,GO,replace(GOOD,time=L.tick,reset=True),L)
    previous=(0.,0.)
    for _ in range(100):
        memory,decision=gate(memory,Request(9.,-9.),replace(GOOD,time=memory.time+L.tick),L)
        assert decision.speed-previous[0]<=L.max_acceleration*L.tick+1e-12
        assert abs(decision.turn)-abs(previous[1])<=L.max_turn_acceleration*L.tick+1e-12
        previous=(decision.speed,decision.turn)
    assert previous==(pytest.approx(L.max_speed),pytest.approx(-L.max_turn)) and decision.reason=='speed_limit'
    memory,decision=gate(memory,Request(.2,9.),replace(GOOD,time=memory.time+L.tick),L)
    assert decision.turn==pytest.approx(-L.max_turn+L.max_turn_acceleration*L.tick)   # a reversal ramps through zero


def test_no_reverse():
    memory,_=armed()
    memory,decision=gate(memory,Request(-.2,0.),replace(GOOD,time=memory.time+L.tick),L)
    assert decision.speed==0. and decision.reason=='speed_limit'


def test_a_command_flood_at_one_instant_cannot_accelerate():
    memory,decision=armed(ticks=2)
    speed=decision.speed;time=memory.time
    for _ in range(1000):
        memory,decision=gate(memory,Request(9.,0.),replace(GOOD,time=time),L)
    assert decision.speed==speed


def test_a_gap_longer_than_the_motor_watchdog_restarts_the_ramp_from_zero():
    memory,_=armed()
    memory,decision=gate(memory,GO,replace(GOOD,time=memory.time+L.motor_watchdog+.01),L)
    assert decision.speed<=L.max_acceleration*L.tick+1e-12


@pytest.mark.parametrize('distance',[.06,.1,.2,.35,.6,1.])
@pytest.mark.parametrize('turn',[0.,L.max_turn])
def test_it_can_stop_inside_the_free_space(distance,turn):
    memory,decision=armed(Request(L.max_speed,turn))
    age=.2
    memory,decision=drive(memory,replace(GOOD,known_free=distance,observation_age=age),Request(L.max_speed,turn))
    wheel=decision.speed+abs(decision.turn)*L.track/2
    if decision.speed>0:
        assert L.top_speed*age+L.stopping_distance(wheel)<=distance-L.margin+1e-9


def test_older_observations_allow_less_speed_and_a_person_nearby_slows():
    memory,_=armed(Request(.3,0.))
    memory,fresh=drive(memory,replace(GOOD,clearance=.2),Request(.3,0.))
    memory,old=drive(memory,replace(GOOD,clearance=.2,observation_age=.3),Request(.3,0.))
    assert old.speed<fresh.speed<.3 and fresh.reason=='clearance'
    memory,near=drive(memory,replace(GOOD,person_distance=L.person_slow-.1),Request(.3,0.))
    assert near.speed==pytest.approx(L.slow_speed) and near.reason=='person'


def test_the_gate_is_pure():
    memory,_=armed()
    state=replace(GOOD,time=memory.time+L.tick,clearance=.5)
    assert gate(memory,GO,state,L)==gate(memory,GO,state,L)


@pytest.mark.parametrize('field',['max_speed','max_turn','max_acceleration','brake','track','tick','motor_watchdog'])
def test_limits_reject_nonsense(field):
    for value in (0.,-1.,math.nan,math.inf):
        with pytest.raises(ValueError):replace(L,**{field:value})


def test_heading_bound_must_stay_below_a_quarter_turn():
    with pytest.raises(ValueError):replace(L,max_turn=3.)


def test_free_distance_covers_every_path_within_the_heading_bound():
    half=1.
    assert free_distance([],[],.2,half,5.)==5.
    assert free_distance([(1.,0.,.1)],[],.2,half,5.)==pytest.approx(.7)         # dead ahead
    assert free_distance([(-1.,0.,.1)],[],.2,half,5.)==5.                       # behind
    assert free_distance([(.25,0.,.1)],[],.2,half,5.)==0.                       # already touching
    assert free_distance([],[(1.,0.,1.)],.2,half,5.)==pytest.approx(.8)         # wall ahead
    assert free_distance([],[(0.,1.,.5)],.2,half,5.)==pytest.approx(.3/math.sin(half))   # wall alongside
    assert free_distance([],[(-1.,0.,1.)],.2,half,5.)==5.


def test_free_distance_is_never_longer_than_a_sampled_path_allows():
    import random
    rng=random.Random(3);half=.9
    for _ in range(3000):
        circle=(rng.uniform(-1.5,1.5),rng.uniform(-1.5,1.5),rng.uniform(.05,.3))
        heading=rng.uniform(-half,half);length=free_distance([circle],[],.17,half,3.)
        x,y=length*.999*math.cos(heading),length*.999*math.sin(heading)
        if length>0:assert math.hypot(x-circle[0],y-circle[1])>=.17+circle[2]-1e-9


def test_an_actuator_watchdog_shorter_than_two_gate_ticks_is_refused():
    with pytest.raises(ValueError):replace(L,motor_watchdog=L.tick)   # the motors would cut out between commands


def test_an_old_pose_allows_less_speed_like_an_old_sweep():
    # Found by the simulation (protected_live_scan_only seed 1667): a pose held 0.5 s overstated the room to a geofence.
    memory,_=armed(Request(.3,0.))
    memory,fresh=drive(memory,replace(GOOD,geofence_distance=.2),Request(.3,0.))
    memory,old=drive(memory,replace(GOOD,geofence_distance=.2,localization_age=.3),Request(.3,0.))
    assert old.speed<fresh.speed and old.reason=='geofence'
    assert replace(L,localization_timeout=.6).heading_bound>L.heading_bound


def test_the_turn_rate_changes_gradually_in_both_directions_while_driving():
    # Found by the simulation (protected seed 237): dropping the turn rate in one tick let the cart exceed 0.3 m/s by 1 %,
    # because the slower-braking wheel lagged behind the other one speeding up.
    memory,decision=armed(Request(.3,L.max_turn),ticks=60)
    for request in (Request(.3,0.),Request(.3,-L.max_turn),Request(.3,L.max_turn)):
        for _ in range(20):
            before=decision.turn
            memory,decision=gate(memory,request,replace(GOOD,time=memory.time+L.tick),L)
            assert abs(decision.turn-before)<=L.max_turn_acceleration*L.tick+1e-12


def test_a_number_too_large_for_a_float_stops_the_cart_instead_of_raising():
    memory,_=armed()
    memory,decision=gate(memory,Request(10**400,0.),replace(GOOD,time=memory.time+L.tick),L)
    assert (decision.speed,decision.reason,decision.latched)==(0.,'bad_input',True)
