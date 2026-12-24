"""Bad client input is refused as bad input, never a crash: overflowing numbers, binary frames, wrong content types."""
import pytest

from command_center.controls import ControlPlane

HUGE=10**400


@pytest.mark.parametrize('action,payload',[
    ('set_start_goal',{'start':[HUGE,0,0],'goal':[1,1,1]}),
    ('set_geofences',{'geofences':[{'name':'a','center':[0,0,0],'half_extents':[1,1,1],'yaw':HUGE}]}),
    ('set_geofences',{'geofences':[{'name':'a','center':[0,0,0],'half_extents':[1,HUGE,1]}]}),
])
def test_an_overflowing_number_is_rejected_not_raised(action,payload):
    controls=ControlPlane()
    ack=controls.submit({'request_id':'r','map_revision':'unversioned','expected_revision':0,'action':action,'payload':payload})
    assert ack['status']=='rejected' and controls.pending.qsize()==0


def test_a_binary_websocket_message_closes_the_stream_with_1003():
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from command_center.service import create_app
    with TestClient(create_app(),client=('127.0.0.1',50000),base_url='http://127.0.0.1') as client:
        with client.websocket_connect('ws://127.0.0.1/ws/v2/scene') as ws:
            ws.send_bytes(b'{"type":"resync"}')
            with pytest.raises(WebSocketDisconnect) as closed:ws.receive_bytes()
    assert closed.value.code==1003


@pytest.mark.parametrize('depth',[40,900,4000])
def test_a_deeply_nested_body_is_a_400(depth):
    from fastapi.testclient import TestClient
    from command_center.service import create_app
    body=('{"request_id":"r","map_revision":"unversioned","expected_revision":0,"action":"pause","payload":'
          +'{"a":'*depth+'1'+'}'*depth+'}')
    with TestClient(create_app(),client=('127.0.0.1',50000),base_url='http://127.0.0.1',raise_server_exceptions=False) as client:
        assert client.post('/api/v2/commands',content=body,headers={'content-type':'application/json'}).status_code==400
