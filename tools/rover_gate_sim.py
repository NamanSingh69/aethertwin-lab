"""SIMULATION ONLY: a seeded closed loop that tries to break tracking_and_navigation.rover_gate.

    python tools/rover_gate_sim.py --seeds 200                          # every case
    python tools/rover_gate_sim.py --cases protected --seed 17          # replay one history

A flat room, a differential-drive disc with command delay, wheel slip, finite braking and an actuator watchdog; sweeps,
localization and commands arrive late, stop arriving or lie. Sensing is ideal geometry plus small noise, not a LiDAR model.
Nothing opens a port or a socket. Results say nothing about the real cart. docs/ROVER_GATE_SIM.md explains the cases.
"""
import argparse,math,random,sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tracking_and_navigation.rover_gate import Limits,Memory,Request,State,free_distance,gate

L=Limits();DT=L.tick
RADIUS=.17;PERSON_RADIUS=.2;HALF=(3.,2.5);SENSOR_RANGE=4.;MAX_SLIP=.12;MOVING=.003
DELAY_TICKS=round(L.delay/DT);WATCHDOG_TICKS=round(L.motor_watchdog/DT)
STOP_TICKS=math.ceil((L.reaction+L.top_speed/L.brake)/DT)+1
# A person stepping in at least this far from the footprint can still be stopped for, even if the next sweeps are lost.
# Headings the cart can still take while stopping from now; narrower than the gate's cone, which also covers the sweep's age.
STOP_CONE=(L.max_turn+L.slip_turn)*(L.reaction+L.top_speed/L.brake)
PERSON_NEEDS=L.top_speed*L.observation_timeout+L.stopping_distance(L.top_speed)+L.margin
WALLS=((1.,0.,HALF[0]),(-1.,0.,HALF[0]),(0.,1.,HALF[1]),(0.,-1.,HALF[1]))
# name: (shortest, longest) window in ticks
FAULTS={'dropped_sweeps':(5,40),'late_sweeps':(10,60),'frozen_localization':(5,40),'lost_link':(5,40),'command_flood':(5,20),
        'person_steps_in':(40,120),'restart':(2,80),'restart_reset_stuck':(2,80),'operator_stop':(2,40),'clock_backwards':(1,1),
        'bad_input':(1,1),'zone_added':(10,40)}
# case: the properties that case is allowed to break, because the gate cannot know better
CASES={'protected':(),'protected_live_scan_only':(),
       'wrong_localization_map_only':('contact','headroom','geofence','unknown'),'wrong_localization_live_scan':('headroom','geofence','unknown'),
       'frozen_pose_fresh_stamp_map_only':('contact','headroom','geofence','unknown'),'low_obstacle':('contact',),
       'person_inside_stopping_distance':('contact',),'weak_brakes':('contact','stopping','stale','geofence','unknown'),
       'no_motor_watchdog':('contact','headroom','stopping','stale','geofence','unknown'),     # it may coast into forbidden ground
       'frozen_clock':('contact','headroom','stopping','stale','latch','geofence','unknown'),
       'repeated_sweep_fresh_stamp':('contact','headroom')}
REASONS=('startup*','reset','ok','speed_limit','acceleration','bad_input*','clock_backwards*','operator_stop*','geofence*','geofence',
         'localization*','command_stale*','observation_stale','person','unknown_ahead','clearance')
BLOCKED=('clearance','unknown_ahead','geofence','person')


def seen(pose,circles,walls=(),cone=L.heading_bound):
    """Free distance the sensor or the map would report from ``pose`` for these world-frame obstacles."""
    x,y,h=pose;c,s=math.cos(h),math.sin(h)
    local=[((ox-x)*c+(oy-y)*s,(oy-y)*c-(ox-x)*s,r) for ox,oy,r in circles]
    turned=[(nx*c+ny*s,ny*c-nx*s,offset-nx*x-ny*y) for nx,ny,offset in walls]
    return free_distance(local,turned,RADIUS,cone,SENSOR_RANGE)


def gap(pose,circle):
    return math.hypot(circle[0]-pose[0],circle[1]-pose[1])-circle[2]-RADIUS


def run(seed,case='protected',steps=1200,gate_fn=gate,gate_limits=None):
    """One history. Returns plain data; the same arguments give the same result."""
    rng=random.Random(f'{case}:{seed}');limits=gate_limits or L
    def place(radius):
        while True:
            x=rng.uniform(radius-HALF[0]+.1,HALF[0]-radius-.1);y=rng.uniform(radius-HALF[1]+.1,HALF[1]-radius-.1)
            if math.hypot(x,y)>radius+.8:return (x,y,radius)
    tall=[place(rng.uniform(.08,.3)) for _ in range(5)];low=[place(.1) for _ in range(8)] if case=='low_obstacle' else []
    unknown=[place(.35)];zones=[place(.35)]

    windows=[]                                        # [name, start, end]
    for name,(shortest,longest) in FAULTS.items():
        count=rng.choice((0,1,1,2))
        if (name,case) in (('person_steps_in','person_inside_stopping_distance'),('restart','no_motor_watchdog')):count=4
        for _ in range(count):
            start=rng.randrange(steps//10,steps*9//10);windows.append([name,start,start+rng.randint(shortest,longest)])
    fired=set()

    pose=[0.,0.,rng.uniform(-math.pi,math.pi)];wheels=[0.,0.];target=(0.,0.);queue={};arrived=-10**9
    brake=L.brake*(.35 if case=='weak_brakes' else 1.)*rng.uniform(1.,1.6)
    brakes=(brake*rng.uniform(1.,1.1),brake*rng.uniform(1.,1.1));slip=[0.,0.]
    offset=(0.,0.,0.)
    if case.startswith('wrong_localization'):
        size,way=rng.uniform(.3,1.),rng.uniform(-math.pi,math.pi)
        offset=(size*math.cos(way),size*math.sin(way),rng.uniform(-.3,.3))
    lie_from=rng.randrange(steps//10,steps//2) if case=='frozen_pose_fresh_stamp_map_only' else None
    map_only=case.endswith('map_only');live_only=case in ('protected_live_scan_only','repeated_sweep_fresh_stamp')
    stuck_from=rng.randrange(steps//10,steps//2) if case in ('frozen_clock','repeated_sweep_fresh_stamp') else None;frozen=None

    memory=Memory();sweeps=[];observation=None;estimate=None;estimate_stamp=None;command=Request(0.,0.);command_stamp=None
    person=None;person_window=None;reason='startup';previous_key=None;side=1;wander=0.;decision_latched=True
    pressed_before=False;must_hold=True;stale_since=None;last_output=(0.,0.);measuring=None
    reasons=Counter();violations={};metres=0.;worst=0.;closest=math.inf;stops=0;contact=None;k=0

    def broke(kind,detail):violations.setdefault(kind,(k,detail))

    for k in range(steps):
        now=k*DT;active={}
        for index,(name,start,end) in enumerate(windows):
            if start<=k<end:active[name]=index
        def fire(name):fired.add((name,active[name]))
        down=False
        for name in ('restart','restart_reset_stuck'):
            if name in active:fire(name);down=True
        if k%20==0:slip=[rng.uniform(0.,MAX_SLIP),rng.uniform(0.,MAX_SLIP)]

        # A person steps into the cart's way, and leaves when the window ends.
        if 'person_steps_in' in active:
            if person_window!=active['person_steps_in'] and abs(sum(wheels))/2>.1:
                inside=case=='person_inside_stopping_distance'
                space=rng.uniform(0.,.1) if inside else rng.uniform(PERSON_NEEDS,1.4)
                angle=pose[2]+rng.uniform(-.3,.3);reach=RADIUS+PERSON_RADIUS+space
                person=(pose[0]+reach*math.cos(angle),pose[1]+reach*math.sin(angle),PERSON_RADIUS)
                person_window=active['person_steps_in'];fire('person_steps_in')
        else:person=None
        added=[]
        if 'zone_added' in active:fire('zone_added');added=[((estimate or pose)[0],(estimate or pose)[1],.3)]   # drawn where the map shows the cart

        # Sweeps at 10 Hz reach the gate 50-150 ms later, unless dropped or late.
        if k%2==0:
            if 'dropped_sweeps' in active:fire('dropped_sweeps')
            else:
                latency=rng.randint(1,3)
                if 'late_sweeps' in active:fire('late_sweeps');latency=rng.randint(6,20)
                noise=rng.uniform(-.02,.02);present=tall+([person] if person else [])
                distance=math.inf if person is None else max(0.,gap(pose,person))
                sweeps.append((k+latency,k,max(0.,seen(pose,present,WALLS)+noise),distance))
        for sweep in [s for s in sweeps if s[0]<=k]:
            sweeps.remove(sweep)
            if observation is None or sweep[1]>observation[1]:observation=sweep
        if case=='repeated_sweep_fresh_stamp' and k>stuck_from and observation is not None:     # an old sweep, stamped as new
            frozen=frozen or observation;observation=(k,k-2,*frozen[2:])

        if 'frozen_localization' in active and estimate is not None:fire('frozen_localization')
        else:
            estimate_stamp=k
            if lie_from is None or k<=lie_from:
                estimate=(pose[0]+offset[0]+rng.uniform(-.01,.01),pose[1]+offset[1]+rng.uniform(-.01,.01),pose[2]+offset[2]+rng.uniform(-.005,.005))

        # The operator: a command at 10 Hz, mostly straight ahead, turning on the spot when the gate holds the cart.
        if k%2==0:
            if 'lost_link' in active:fire('lost_link')
            else:
                if reason in BLOCKED:command=Request(.3,side*L.max_turn)
                else:
                    if rng.random()<.04:wander=rng.choice((0.,0.,.2,-.2,.6,-2.))
                    side=rng.choice((1,-1))
                    command=Request(rng.choice((.3,.3,.3,.3,.3,2.,.1,0.,-.3)),wander)
                command_stamp=k

        press='restart_reset_stuck' in active or any(name=='restart_reset_stuck' and end<=k<end+40 for name,start,end in windows)
        if not press:press=decision_latched and not pressed_before and rng.random()<.08
        if press and not pressed_before:must_hold=False
        pressed_before=press

        age=lambda stamp:None if stamp is None else (k-stamp)*DT
        observation_age=age(None if observation is None else observation[1])
        stale=(observation_age is None or observation_age>L.observation_timeout or command_stamp is None
               or age(command_stamp)>L.command_timeout or age(estimate_stamp)>L.localization_timeout or down)
        if stale and stale_since is None:stale_since=k
        if not stale:stale_since=None
        if down or added or (command_stamp is not None and age(command_stamp)>L.command_timeout) or age(estimate_stamp)>L.localization_timeout:must_hold=True

        output=(0.,0.)
        if down:memory=Memory();decision_latched=True;reason='startup';previous_key=None
        else:
            known=seen(estimate,unknown);clear=seen(estimate,tall,WALLS)     # unknown space and zones live in the map only
            if observation is not None and not map_only:clear=observation[2] if live_only else min(clear,observation[2])
            state=dict(time=now,localization_valid=True,localization_age=age(estimate_stamp),observation_age=observation_age,
                       command_age=age(command_stamp),clearance=clear,known_free=known,
                       person_distance=None if observation is None else observation[3],
                       geofence_ok=all(gap(estimate,zone)>0 for zone in zones+added),geofence_distance=seen(estimate,zones+added),
                       operator_stop=False,reset=press)
            if case=='frozen_clock' and k>stuck_from:        # the clock and every age derived from it stop advancing
                frozen=frozen or state;state={**frozen,'operator_stop':False,'reset':press}
            request=command;calls=1
            if 'operator_stop' in active:fire('operator_stop');state['operator_stop']=True;must_hold=True
            if 'clock_backwards' in active and memory.time is not None:
                state['time']=now-1.
                if state['time']<memory.time:fire('clock_backwards');must_hold=True     # a clock that stays behind steps back once
            if 'bad_input' in active:
                fire('bad_input');must_hold=True;broken=rng.choice(('time','observation_age','clearance','speed'))
                if broken=='speed':request=Request(math.nan,command.turn)
                else:state[broken]=math.inf if broken=='clearance' else math.nan
            if 'command_flood' in active:fire('command_flood');calls=30;request=Request(5.,5.) if 'bad_input' not in active else request
            for _ in range(calls):memory,decision=gate_fn(memory,request,State(**state),limits)
            output=(decision.speed,decision.turn);reason=decision.reason;decision_latched=decision.latched
            key=reason+('*' if decision.latched else '')
            if key!=previous_key:reasons[key]+=1;previous_key=key
            # Properties of the command itself.
            if not (0<=output[0]<=L.max_speed+1e-9 and abs(output[1])<=L.max_turn+1e-9):broke('limit',f'command {output}')
            if output[0]-last_output[0]>L.max_acceleration*DT+1e-9:broke('limit',f'speed rose {last_output[0]:.3f} -> {output[0]:.3f} in one tick')
            if abs(output[1])-abs(last_output[1])>L.max_turn_acceleration*DT+1e-9:broke('limit',f'turn rose {last_output[1]:.3f} -> {output[1]:.3f}')
            if stale and output!=(0.,0.):broke('stale',f'command {output} on stale data')
            if must_hold and output!=(0.,0.):broke('latch',f'command {output} after a latching fault without a reset')
            if output[0]>0:                                  # truth, not what the gate was told: could it stop from this?
                room=min(seen(pose,tall,WALLS,STOP_CONE),seen(pose,unknown,cone=STOP_CONE),seen(pose,zones,cone=STOP_CONE))
                need=L.stopping_distance(output[0]+abs(output[1])*L.track/2)
                if need>room+1e-9:broke('headroom',f'commanded {output[0]:.3f} m/s needs {need:.3f} m, {room:.3f} m is free')

        # Stated stopping bound, measured from the tick the translation command goes to zero (or the gate falls silent).
        fastest=max(abs(v) for v in (*wheels,*target,*(v for pair in queue.values() for v in pair)))
        if output[0]>0:measuring=None
        elif last_output[0]>0 and measuring is None:measuring=[0.,L.stopping_distance(fastest),fastest]
        last_output=output

        if not down:queue[k+DELAY_TICKS]=(output[0]-output[1]*L.track/2,output[0]+output[1]*L.track/2)
        if k in queue:target=queue.pop(k);arrived=k
        elif k-arrived>=WATCHDOG_TICKS and case!='no_motor_watchdog':target=(0.,0.)
        for i in (0,1):
            goal=target[i]*(1-slip[i])
            rate=brakes[i] if abs(goal)<abs(wheels[i]) or goal*wheels[i]<0 else 1.
            wheels[i]+=min(max(goal-wheels[i],-rate*DT),rate*DT)
        speed=(wheels[0]+wheels[1])/2;rotation=(wheels[1]-wheels[0])/L.track
        pose[2]+=rotation*DT/2
        pose[0]+=speed*math.cos(pose[2])*DT;pose[1]+=speed*math.sin(pose[2])*DT
        pose[2]+=rotation*DT/2
        metres+=abs(speed)*DT;moving=abs(speed)>MOVING

        if moving and abs(speed)>L.max_speed+1e-9:broke('limit',f'ground speed {speed:.3f}')
        if stale_since is not None and k-stale_since>STOP_TICKS and moving:broke('stale',f'still moving at {speed:.3f} m/s')
        if measuring is not None:
            measuring[0]+=abs(speed)*DT
            if not moving:
                distance,bound,start_speed=measuring;measuring=None
                stops+=1
                if start_speed>.05:worst=max(worst,distance/bound)
                if distance>bound+(1e-9 if start_speed>.05 else .001):broke('stopping',f'{distance:.3f} m from {start_speed:.3f} m/s, bound {bound:.3f} m')
        for name,circles in (('unknown',unknown),('geofence',zones)):
            if moving and any(gap(pose,c)<0 for c in circles):broke(name,f'footprint in {name} space')
        inside=[('obstacle',gap(pose,c)) for c in tall]
        inside+=[('wall',HALF[0]-RADIUS-abs(pose[0])),('wall',HALF[1]-RADIUS-abs(pose[1]))]
        if moving:closest=min(closest,min(depth for _,depth in inside))
        inside+=[('low obstacle',gap(pose,c)) for c in low]
        if person:inside.append(('person',gap(pose,person)))
        what,depth=min(inside,key=lambda item:item[1])
        if depth<0 and (moving or depth<-.02):                 # physics after a contact means nothing: the run ends
            contact=what;broke('contact',f'{what} at {speed:.3f} m/s');break
    return {'seed':seed,'case':case,'steps':k+1,'metres':metres,'contact':contact,'faults':dict(Counter(name for name,_ in fired)),
            'reasons':dict(reasons),'violations':violations,'worst_stop_ratio':worst,'closest':closest,'stops':stops}


def summarize(seeds,case,steps=1200,gate_fn=gate,gate_limits=None):
    faults=Counter();reasons=Counter();failures={};contacts=Counter();total_steps=0;metres=0.;worst=0.;closest=math.inf;first={};count=0;stops=0
    for seed in seeds:
        result=run(seed,case,steps,gate_fn,gate_limits);count+=1
        faults.update(result['faults']);reasons.update(result['reasons']);total_steps+=result['steps'];metres+=result['metres']
        worst=max(worst,result['worst_stop_ratio']);closest=min(closest,result['closest']);stops+=result['stops']
        if result['contact']:contacts[result['contact']]+=1
        for kind,found in result['violations'].items():
            failures.setdefault(kind,[]).append(seed);first.setdefault(kind,(seed,*found))
    return {'case':case,'seeds':count,'steps':total_steps,'metres':metres,'contacts':dict(contacts),'faults':faults,'reasons':reasons,
            'failures':failures,'first':first,'worst_stop_ratio':worst,'closest':closest,'stops':stops,
            **{f'{kind}_runs':len(failures.get(kind,())) for kind in ('contact','headroom','geofence','unknown','stopping','stale','limit','latch')}}


def report(summary,steps):
    case=summary['case'];allowed=CASES[case];broken=[kind for kind in summary['failures'] if kind not in allowed]
    print(f"[{case}] seeds={summary['seeds']} steps={summary['steps']} metres={summary['metres']:.0f} "
          f"contact_runs={summary['contact_runs']} {summary['contacts']} geofence_runs={summary['geofence_runs']} "
          f"headroom_runs={summary['headroom_runs']} unknown_runs={summary['unknown_runs']} stopping_runs={summary['stopping_runs']} "
          f"stale_runs={summary['stale_runs']} closest_m={summary['closest']:.3f} stops_measured={summary['stops']} worst_stop_ratio={summary['worst_stop_ratio']:.2f} {'FAIL' if broken else 'cannot protect: measured' if allowed else 'ok'}")
    print('  faults: '+' '.join(f'{name}={summary["faults"][name]}' for name in FAULTS))
    print('  reasons (episodes, * latched): '+' '.join(f'{name}={summary["reasons"][name]}' for name in REASONS))
    for kind in broken:
        seed,step,detail=summary['first'][kind]
        print(f"  FAIL {kind} in {len(summary['failures'][kind])} seeds; first seed {seed} step {step}: {detail} "
              f"| replay: --cases {case} --seed {seed} --steps {steps}")
    return bool(broken)


def main(argv=None,gate_fn=gate):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--seeds',type=int,default=200)
    parser.add_argument('--start',type=int,default=0);parser.add_argument('--seed',type=int,help='replay this one seed')
    parser.add_argument('--cases',nargs='+',choices=CASES,default=list(CASES));parser.add_argument('--steps',type=int,default=1200)
    args=parser.parse_args(argv)
    seeds=[args.seed] if args.seed is not None else range(args.start,args.start+args.seeds)
    print(f'SIMULATION ONLY: not evidence about any real cart. seeds={seeds[0]}..{seeds[-1]} steps_per_run={args.steps} tick={DT} s')
    failed=False
    for case in args.cases:
        failed|=report(summarize(seeds,case,args.steps,gate_fn),args.steps)
        if args.seed is not None:
            for kind,(step,detail) in run(args.seed,case,args.steps,gate_fn)['violations'].items():
                print(f'  seed {args.seed} step {step} {kind}: {detail}')
    return int(failed)


if __name__=='__main__':sys.exit(main())
