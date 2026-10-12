import re
import fakeredis
import mongomock
import pytest
from redis.exceptions import ConnectionError
from mapgarage import create_app, socketio
from mapgarage.storage import Storage


@pytest.fixture
def context():
    store = Storage(mongomock.MongoClient().mapgarage, fakeredis.FakeRedis(decode_responses=True))
    app = create_app(store, testing=True)
    client = app.test_client()
    page = client.get("/")
    token = re.search(rb'name="csrf-token" content="([^"]+)"', page.data).group(1).decode()
    return app, client, store, {"X-CSRF-Token": token}


@pytest.fixture
def payload():
    return {"name": "Référence", "make": "VW", "model": "Golf", "year": 2020,
            "engine": "2.0 TSI", "version": "v1", "description": "Démo",
            "points": [{"rpm": 4000, "torque_nm": 300, "power_hp": 171},
                       {"rpm": 2000, "torque_nm": 250, "power_hp": 71}]}


def test_creation_persists_both_and_sorts_points(context, payload):
    _, client, store, headers = context
    response = client.post("/api/cartos", json=payload, headers=headers)
    assert response.status_code == 201
    carto = response.json
    assert store.get_carto(carto["id"])["redis_synced"] is True
    assert carto["points"][0]["rpm"] == 2000
    assert store.redis.xrange("mapgarage:events")[0][1]["carto_id"] == carto["id"]
    assert len(client.get("/api/cartos").json) == 1


def test_redis_outage_then_recovery_does_not_duplicate(context, payload, monkeypatch):
    _, client, store, headers = context
    original = store.sync_carto
    def fail(carto):
        raise ConnectionError("Redis indisponible")
    monkeypatch.setattr(store, "sync_carto", fail)
    response = client.post("/api/cartos", json=payload, headers=headers)
    assert response.status_code == 202
    assert response.json["pending"] is True
    assert len(store.pending_cartos()) == 1
    monkeypatch.setattr(store, "sync_carto", original)
    carto = store.pending_cartos()[0]
    store.sync_carto(carto)
    store.sync_carto(carto)
    assert store.pending_cartos() == []
    assert store.redis.xlen("mapgarage:events") == 1


def test_comment_persistence_and_socket_room(context, payload):
    app, client, store, headers = context
    carto = client.post("/api/cartos", json=payload, headers=headers).json
    watcher = socketio.test_client(app, flask_test_client=client)
    outsider = socketio.test_client(app)
    assert watcher.emit("watch_carto", {"id": carto["id"]}, callback=True) == {"ok": True}
    response = client.post(f"/api/cartos/{carto['id']}/comments", json={"author": "Sam", "body": "Courbe lisible"}, headers=headers)
    assert response.status_code == 201
    assert client.get(f"/api/cartos/{carto['id']}/comments").json[0]["body"] == "Courbe lisible"
    assert any(e["name"] == "comment_added" for e in watcher.get_received())
    assert not any(e["name"] == "comment_added" for e in outsider.get_received())
    assert store.redis.xlen("mapgarage:events") == 2
    watcher.disconnect()
    outsider.disconnect()


@pytest.mark.parametrize("field,value", [("year", True), ("points", []), ("name", ""), ("points", [{"rpm": 1, "torque_nm": -1, "power_hp": 5}, {"rpm": 2, "torque_nm": 1, "power_hp": 5}])])
def test_invalid_input_rejected_before_writes(context, payload, field, value):
    _, client, store, headers = context
    payload[field] = value
    assert client.post("/api/cartos", json=payload, headers=headers).status_code == 400
    assert store.db.cartos.count_documents({}) == 0
    assert store.redis.xlen("mapgarage:events") == 0


def test_csrf_and_unknown_carto(context, payload):
    _, client, _, headers = context
    assert client.post("/api/cartos", json=payload).status_code == 403
    assert client.post("/api/cartos/00000000-0000-0000-0000-000000000000/comments", json={"author": "Sam", "body": "test"}, headers=headers).status_code == 404
    assert client.get("/api/cartos/invalid/comments").status_code == 400

