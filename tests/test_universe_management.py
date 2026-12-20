from dashboard.app import create_app
from dashboard.jobs import ConversionJobManager
from output_management import OutputManager
from source_management import DataSourceManager
from universe_management import UniverseManager
from fastapi.testclient import TestClient


def make_client(tmp_path):
    sources=DataSourceManager(store_path=tmp_path/'sources.json',bootstrap=False)
    outputs=OutputManager(store_path=tmp_path/'outputs.json',output_root=tmp_path/'exports')
    jobs=ConversionJobManager(store_path=tmp_path/'jobs.json')
    universes=UniverseManager(store_path=tmp_path/'universes.json')
    return TestClient(create_app(source_manager=sources,output_manager=outputs,job_manager=jobs,universe_manager=universes)),universes


def test_custom_universe_crud_and_persistence(tmp_path):
    manager=UniverseManager(tmp_path/'universes.json')
    created=manager.create_custom('核心池',['000001','600000','000001'])
    assert created['count']==2
    manager2=UniverseManager(tmp_path/'universes.json')
    catalog=manager2.catalog()
    assert catalog['custom'][0]['pool_id']==created['pool_id']
    updated=manager2.update_custom(created['pool_id'],name='新核心池',symbols=['300750'])
    assert updated['name']=='新核心池' and updated['count']==1
    manager2.delete_custom(created['pool_id'])
    assert manager2.catalog()['custom']==[]


def test_universe_preview_snapshot_is_persisted(tmp_path,monkeypatch):
    import universe_management
    monkeypatch.setattr(universe_management.legacy_universe,'get_current_all',lambda:[{'symbol':'000001','name':'平安银行','exchange':'SZSE'}])
    manager=UniverseManager(tmp_path/'universes.json')
    snapshot=manager.resolve('current_all')
    assert snapshot['symbols_count']==1
    restored=UniverseManager(tmp_path/'universes.json').get_snapshot(snapshot['snapshot_id'])
    assert restored['symbols'][0]['symbol']=='000001'
    assert restored['provider']=='configured_universe_provider'


def test_dashboard_custom_universe_endpoints(tmp_path):
    client,_=make_client(tmp_path)
    created=client.post('/api/universes/custom',json={'name':'测试池','symbols':['000001','600000']})
    assert created.status_code==201,created.text
    pool_id=created.json()['pool_id']
    listed=client.get('/api/universes').json()
    assert any(x['pool_id']==pool_id for x in listed['custom'])
    updated=client.patch(f'/api/universes/custom/{pool_id}',json={'name':'更新池'})
    assert updated.status_code==200 and updated.json()['name']=='更新池'
    assert client.delete(f'/api/universes/custom/{pool_id}').status_code==204


def test_invalid_custom_universe_rejected(tmp_path):
    client,_=make_client(tmp_path)
    response=client.post('/api/universes/custom',json={'name':'坏池','symbols':['not-a-symbol']})
    assert response.status_code==400
