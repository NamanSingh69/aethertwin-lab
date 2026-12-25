"""The zone editor replaces the whole list, so it may only start from the zones that are really in force.

bootstrap gives them with the control revision they belong to; a list built on them is sent with that revision,
and the real ControlPlane refuses it when anything changed in between. No scene is published while paused.
"""
import threading
from types import SimpleNamespace

import pytest

from command_center.controls import ControlPlane
from command_center.runtime import BrowserRuntime
from command_center.service import create_app
from core.pipeline import LabPipeline

A={'name':'A','center':[1.,2.,.9],'half_extents':[.5,.6,.9],'yaw':.3,'severity_level':3}
B={'name':'B','center':[-1.,0.,.9],'half_extents':[1.,1.,.9],'yaw':0.,'severity_level':1}


def pipeline(zones=()):
    p=object.__new__(LabPipeline);p.lock=threading.RLock();p.last_state=None;p.frames=0;p.set_geofences(list(zones));return p


class Rig:
    """The real command path (service, ControlPlane, BrowserRuntime._apply, set_geofences) without sensors or frames."""
    def __init__(self,zones=()):
        from fastapi.testclient import TestClient
        r=object.__new__(BrowserRuntime)
        r.pipeline=pipeline(zones);r.controls=ControlPlane('map-1');r.halo=r.recorder=r.live_reopener=r.requested_twin=r.error=r.seek_target=None
        r.recordings={};r.mode='sim';r.paused=r.completed=False;r.source_active=True;r.frame_count=None;r.current_frame=-1
        r.session_id='run-1';r.recording_id='sample';r.frame_errors=SimpleNamespace(status=lambda:{})
        r.start=lambda hub,controls:None;r.close=lambda:None
        self.runtime=r;self.controls=r.controls;self.client=TestClient(create_app(r,controls=r.controls),base_url='http://127.0.0.1',client=('127.0.0.1',50000));self.sent=0
    def in_force(self):return self.client.get('/api/v2/bootstrap',params={'include_latest':'false'}).json()['zones_in_force']
    def send(self,action,payload,revision):
        self.sent+=1
        return self.client.post('/api/v2/commands',json={'request_id':f'r{self.sent}','map_revision':self.controls.map_revision,
            'expected_revision':revision,'action':action,'payload':payload})
    def drain(self):self.controls.drain(self.runtime._apply)
    def names(self):return [z.name for z in self.runtime.pipeline.geofences]


def test_a_second_zone_added_while_paused_keeps_the_first():
    rig=Rig()
    assert rig.send('pause',{},0).status_code==202;rig.drain()
    first=rig.in_force();assert first=={'revision':1,'zones':[]}
    assert rig.send('set_geofences',{'geofences':first['zones']+[A]},first['revision']).status_code==202
    assert rig.in_force() is None,'accepted but not applied yet: nobody may build on either list'
    rig.drain()
    again=rig.in_force();assert again['revision']==2 and again['zones']==[pytest.approx(A)]
    assert rig.runtime.pipeline.last_state is None,'no scene was published in between'
    assert rig.send('set_geofences',{'geofences':again['zones']+[B]},again['revision']).status_code==202
    rig.drain();assert rig.names()==['A','B'] and [z['name'] for z in rig.in_force()['zones']]==['A','B']


def test_a_list_built_before_another_operators_change_is_refused():
    rig=Rig([A]);mine=rig.in_force()
    assert rig.send('set_geofences',{'geofences':[A,B]},mine['revision']).status_code==202;rig.drain()
    late=rig.send('set_geofences',{'geofences':mine['zones']},mine['revision'])
    assert late.status_code==409 and 'revision' in late.json()['reason']
    rig.drain();assert rig.names()==['A','B']


def test_a_list_from_before_a_restart_is_refused_also_with_the_same_revision():
    rig=Rig([A,B]);rig.controls.session_id='run-2'                 # the service started again; it counts from zero again
    body={'request_id':'late','map_revision':'map-1','expected_revision':0,'action':'set_geofences','payload':{'geofences':[]}}
    late=rig.client.post('/api/v2/commands',json={**body,'session_id':'run-1'})
    assert late.status_code==409 and 'restarted' in late.json()['reason']
    rig.drain();assert rig.names()==['A','B']
    assert rig.client.post('/api/v2/commands',json={**body,'request_id':'now','session_id':'run-2'}).status_code==202


def test_the_control_plane_knows_the_session_from_the_start_of_the_runtime():
    r=object.__new__(BrowserRuntime);r._asset_map='map-1';r.session_id='run-7';r._thread=None;r._run=lambda:None;r._stop=threading.Event()
    controls=ControlPlane();r.start(None,controls);r._thread.join(5)
    assert (controls.session_id,controls.map_revision)==('run-7','map-1')


def test_a_source_switch_gives_the_new_sources_zones_and_refuses_the_old_list(monkeypatch):
    rig=Rig([A]);mine=rig.in_force()
    monkeypatch.setattr(rig.runtime,'_open',lambda *a:setattr(rig.runtime,'pipeline',pipeline([B])))
    assert rig.send('select_source',{'source':'replay'},mine['revision']).status_code==202
    assert rig.in_force() is None
    rig.drain();assert [z['name'] for z in rig.in_force()['zones']]==['B']
    assert rig.send('set_geofences',{'geofences':mine['zones']},mine['revision']).status_code==409


def test_a_change_during_the_read_gives_no_list():
    rig=Rig([A]);runtime=rig.runtime
    class Racing:
        last_state=None
        @property
        def geofences(self):
            rig.controls.submit({'request_id':'race','map_revision':'map-1','expected_revision':0,'action':'set_geofences','payload':{'geofences':[]}})
            return []
    runtime.pipeline=Racing()
    assert runtime.bootstrap()['zones_in_force'] is None


def test_removing_every_zone_stays_possible():
    rig=Rig([A]);mine=rig.in_force()
    assert rig.send('set_geofences',{'geofences':[]},mine['revision']).status_code==202;rig.drain()
    assert rig.in_force()=={'revision':1,'zones':[]} and rig.names()==[]


@pytest.mark.parametrize('connected,revision,reported',[(True,4,True),(True,5,False),(False,4,False)])
def test_the_gateway_passes_the_zones_on_only_while_they_are_current(tmp_path,connected,revision,reported):
    from command_center.gateway import GatewayRuntime
    runtime=GatewayRuntime('https://edge.local',token='u'*40,asset_root=tmp_path);zones={'revision':4,'zones':[A]}
    runtime._connected=connected;runtime._cache={'zones_in_force':zones,'control_revision':revision}
    assert runtime.bootstrap()['zones_in_force']==(zones if reported else None)


def test_the_gateway_does_not_invent_a_list_for_an_older_upstream(tmp_path):
    from command_center.gateway import GatewayRuntime
    runtime=GatewayRuntime('https://edge.local',token='u'*40,asset_root=tmp_path)
    runtime._connected=True;runtime._cache={'control_revision':0}
    assert 'zones_in_force' not in runtime.bootstrap()


@pytest.mark.parametrize('named',[True,False])
def test_the_gateway_hands_on_the_run_a_command_was_meant_for(named):
    from command_center.gateway import ForwardControlPlane
    sent=[]
    relay=SimpleNamespace(cached=lambda key,default=None:{'control_revision':3,'map_revision':'map-1'}.get(key,default),
        capabilities=lambda:{'pause':True},invoke=lambda what,data:sent.append(data) or {'status':'accepted'},safe_error=str)
    body={'request_id':'r','map_revision':'map-1','expected_revision':3,'action':'pause','payload':{}}
    if named:body['session_id']='run-1'
    assert ForwardControlPlane(relay).submit(body)=={'status':'accepted'} and sent==[body]
