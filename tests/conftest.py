import re

import fakeredis
import mongomock
import mongomock.gridfs
import pytest

from mapgarage import create_app
from mapgarage.storage import Storage

mongomock.gridfs.enable_gridfs_integration()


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
    return {
        "name": "Référence",
        "make": "VW",
        "model": "Golf",
        "year": 2020,
        "engine": "2.0 TSI",
        "version": "v1",
        "description": "Démo",
        "points": [
            {"rpm": 4000, "torque_nm": 300, "power_hp": 171},
            {"rpm": 2000, "torque_nm": 250, "power_hp": 71},
        ],
    }
