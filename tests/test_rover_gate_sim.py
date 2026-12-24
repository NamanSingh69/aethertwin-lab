"""SIMULATION only: the closed loop that tries to break the command gate. No result here is evidence about hardware."""
from dataclasses import replace
import sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import rover_gate_sim as sim
from tracking_and_navigation.rover_gate import Decision,Limits,gate

SEEDS=range(40)


@pytest.fixture(scope='module')
def protected():
    return sim.summarize(SEEDS,'protected')


def test_the_same_seed_gives_the_same_history():
    assert sim.run(5)==sim.run(5) and sim.run(5)!=sim.run(6)


def test_protected_runs_hold_every_property(protected):
    assert protected['failures']=={}
    assert protected['contact_runs']==0 and protected['geofence_runs']==0 and protected['unknown_runs']==0
    assert 0<protected['worst_stop_ratio']<=1 and protected['metres']>20 and 0<protected['closest']<.15   # it does go close


def test_clearance_from_the_live_sweep_alone_holds_too_and_age_compensation_is_what_holds_it():
    held=sim.summarize(SEEDS,'protected_live_scan_only')
    assert held['failures']=={} and held['stops']>100
    def assumes_fresh(memory,request,state,limits):
        if state.observation_age is not None and state.observation_age<=limits.observation_timeout:state=replace(state,observation_age=0.)
        return gate(memory,request,state,limits)
    assert 'headroom' in sim.summarize(SEEDS,'protected_live_scan_only',gate_fn=assumes_fresh)['failures']


def test_every_fault_and_every_stop_reason_really_occurred(protected):
    assert sorted(name for name in sim.FAULTS if not protected['faults'][name])==[]
    assert sorted(name for name in sim.REASONS if not protected['reasons'][name])==[]


def ignores_command_age(memory,request,state,limits):
    return gate(memory,request,replace(state,command_age=0.),limits)


def ignores_observation_age(memory,request,state,limits):
    return gate(memory,request,replace(state,observation_age=0.),limits)


def resets_itself(memory,request,state,limits):
    return gate(replace(memory,reset_held=False),request,replace(state,reset=True) if memory.latch else state,limits)


def forgets_the_free_space(memory,request,state,limits):
    return gate(memory,request,replace(state,clearance=50.),limits)


def ignores_acceleration(memory,request,state,limits):
    memory,decision=gate(memory,request,state,limits)
    if decision.speed>0:return memory,Decision(limits.max_speed,decision.turn,decision.reason)
    return memory,decision


@pytest.mark.parametrize('broken,kind',[(ignores_command_age,'stale'),(ignores_observation_age,'stale'),(resets_itself,'latch'),
    (forgets_the_free_space,'contact'),(ignores_acceleration,'limit')])
def test_the_checks_fail_on_a_broken_gate(broken,kind):
    result=sim.summarize(SEEDS,'protected',gate_fn=broken)
    assert kind in result['failures']


@pytest.mark.parametrize('wrong',[{'delay':.01,'motor_watchdog':.1,'margin':.001},{'brake':5.,'margin':.001}])
def test_the_checks_fail_on_optimistic_braking_or_a_forgotten_actuator_delay(wrong):
    result=sim.summarize(SEEDS,'protected',gate_limits=replace(Limits(),**wrong))
    assert 'headroom' in result['failures']


@pytest.mark.parametrize('case,column,touched',[('wrong_localization_map_only','contact_runs',{'obstacle','wall'}),
    ('wrong_localization_live_scan','geofence_runs',set()),('frozen_pose_fresh_stamp_map_only','contact_runs',{'obstacle','wall'}),
    ('low_obstacle','contact_runs',{'low obstacle'}),('person_inside_stopping_distance','contact_runs',{'person'}),
    ('weak_brakes','stopping_runs',{'obstacle','wall','person'}),('no_motor_watchdog','stale_runs',{'obstacle','wall','person'}),
    ('frozen_clock','stale_runs',{'obstacle','wall','person'}),('repeated_sweep_fresh_stamp','contact_runs',{'obstacle','wall','person'})])
def test_the_cases_it_cannot_protect_against_are_measured_not_hidden(case,column,touched):
    result=sim.summarize(SEEDS,case)
    assert result[column]>0 and set(result['contacts'])<=touched        # only what that case cannot see or control
    assert set(result['failures'])<=set(sim.CASES[case])


def test_a_failure_prints_its_seed_and_replays(capsys):
    code=sim.main(['--seeds','6','--cases','protected','--steps','600'],gate_fn=forgets_the_free_space)
    out=capsys.readouterr().out
    assert code==1 and 'SIMULATION' in out and 'replay: --cases protected --seed ' in out
    seed=out.split('replay: --cases protected --seed ')[1].split()[0]
    assert sim.main(['--seed',seed,'--cases','protected','--steps','600'],gate_fn=forgets_the_free_space)==1
    assert f'seed {seed}' in capsys.readouterr().out


def test_the_command_line_exits_clean_and_names_the_evidence_as_simulation(capsys):
    assert sim.main(['--seeds','2','--steps','400'])==0
    out=capsys.readouterr().out
    assert 'SIMULATION' in out and all(case in out for case in sim.CASES)


def test_a_clock_held_back_for_two_ticks_only_goes_backwards_once():
    # Seed 8013 of the 10,000-seed sweep: the second tick of an offset clock is not a step back, so a reset may clear it.
    assert sim.run(8013)['violations']=={}
