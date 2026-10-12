import os
from pymongo import MongoClient, ASCENDING
from redis import Redis
from redis.exceptions import RedisError, WatchError
from pymongo.errors import PyMongoError


class Storage:
    def __init__(self, database, redis_client):
        self.db = database
        self.redis = redis_client

    @classmethod
    def from_env(cls):
        mongo = MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"),
                            serverSelectionTimeoutMS=2000, connectTimeoutMS=2000)
        redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"),
                               decode_responses=True, socket_timeout=2,
                               socket_connect_timeout=2)
        return cls(mongo["mapgarage"], redis)

    def ensure_indexes(self):
        self.db.cartos.create_index([("id", ASCENDING)], unique=True)
        self.db.cartos.create_index([("redis_synced", ASCENDING)])

    def health(self):
        status = {"mongodb": False, "redis": False}
        try:
            self.db.command("ping")
            status["mongodb"] = True
        except PyMongoError:
            pass
        try:
            status["redis"] = bool(self.redis.ping())
        except RedisError:
            pass
        return status

    def insert_carto(self, data):
        # UUID également utilisé comme _id : unicité garantie avant création des index.
        self.db.cartos.insert_one({**data, "_id": data["id"]})

    def list_cartos(self):
        return list(self.db.cartos.find({}, {"_id": 0}).sort("created_at", -1).limit(200))

    def get_carto(self, carto_id):
        return self.db.cartos.find_one({"id": carto_id}, {"_id": 0})

    def pending_cartos(self):
        return list(self.db.cartos.find({"redis_synced": False}, {"_id": 0}).limit(100))

    def sync_carto(self, carto):
        # WATCH + MULTI : événement et marqueur de déduplication écrits atomiquement.
        # Une panne après EXEC reste récupérable sans créer un second événement.
        marker = "mapgarage:carto:" + carto["id"] + ":created"
        for attempt in range(5):
            with self.redis.pipeline() as pipe:
                try:
                    pipe.watch(marker)
                    if not pipe.exists(marker):
                        pipe.multi()
                        pipe.xadd("mapgarage:events", {"type": "carto_created",
                                  "carto_id": carto["id"], "name": carto["name"],
                                  "created_at": carto["created_at"]})
                        pipe.set(marker, "1")
                        pipe.execute()
                    break
                except WatchError:
                    if attempt == 4:
                        raise RedisError("Synchronisation concurrente, nouvel essai nécessaire")
        self.db.cartos.update_one({"id": carto["id"]}, {"$set": {"redis_synced": True}})

    def comments(self, carto_id):
        records = self.redis.xrevrange("mapgarage:comments:" + carto_id, count=100)
        return [{"id": key, **fields} for key, fields in reversed(records)]

    def add_comment(self, carto_id, comment):
        with self.redis.pipeline(transaction=True) as pipe:
            pipe.xadd("mapgarage:comments:" + carto_id, comment)
            pipe.xadd("mapgarage:events", {"type": "comment_added", "carto_id": carto_id,
                      "author": comment["author"], "created_at": comment["created_at"]})
            return pipe.execute()[0]
