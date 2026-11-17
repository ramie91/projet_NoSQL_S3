import os
import re
from collections import Counter

import gridfs
from pymongo import ASCENDING, MongoClient
from pymongo.errors import PyMongoError
from redis import Redis
from redis.exceptions import RedisError, WatchError

from .assets import classify_asset
from .identification import VERSION as IDENTITY_VERSION
from .identification import identify
from .performance import estimate
from .s3 import BlobStorageError, S3Blobs, verify_stream
from .vehicles import VERSION as VEHICLE_VERSION
from .vehicles import infer_vehicle

CATALOG_PAGE_SIZE = 50
SYNC_ATTEMPTS = 5
PUBLIC_ECU_FIELDS = {"_id": 0, "file_id": 0, "blob_storage": 0}


class Storage:
    def __init__(self, database, redis_client, *, s3=None, blob_backend="gridfs"):
        if blob_backend not in {"gridfs", "s3"}:
            raise ValueError("ECU_STORAGE_BACKEND doit être gridfs ou s3.")
        if blob_backend == "s3" and s3 is None:
            raise ValueError("Le stockage S3 doit être configuré.")
        self.db = database
        self.redis = redis_client
        self.files = gridfs.GridFS(database, collection="ecu_blobs")
        self.s3 = s3
        self.blob_backend = blob_backend

    @classmethod
    def from_env(cls):
        mongo = MongoClient(
            os.getenv("MONGO_URL", "mongodb://localhost:27017"),
            serverSelectionTimeoutMS=2000,
            connectTimeoutMS=2000,
        )
        redis = Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            decode_responses=True,
            socket_timeout=2,
            socket_connect_timeout=2,
        )
        backend = os.getenv("ECU_STORAGE_BACKEND", "gridfs").strip().lower()
        s3 = S3Blobs.from_env() if backend == "s3" or os.getenv("S3_BUCKET", "").strip() else None
        return cls(mongo["mapgarage"], redis, s3=s3, blob_backend=backend)

    def ensure_indexes(self):
        self.db.cartos.create_index([("id", ASCENDING)], unique=True)
        self.db.cartos.create_index([("redis_synced", ASCENDING)])
        self.db.ecu_maps.create_index([("redis_synced", ASCENDING)])
        self.db.ecu_maps.create_index([("blob_storage.backend", ASCENDING)])
        self.db.ecu_calibration_links.create_index([("firmware_id", ASCENDING), ("created_at", -1)])
        self.db.ecu_maps.create_index([("read_type", ASCENDING), ("filename", ASCENDING)])
        self.db.ecu_maps.create_index([("vehicle_make", ASCENDING), ("vehicle_model", ASCENDING)])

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
        if self.s3 is not None:
            status["s3"] = self.s3.health()
        elif status["mongodb"] and self.db.ecu_maps.count_documents(
            {"blob_storage.backend": "s3"}, limit=1
        ):
            status["s3"] = False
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

    def _publish_once(self, marker, event, conflict_message):
        # WATCH + MULTI : événement et marqueur de déduplication écrits atomiquement.
        # Une panne après EXEC reste récupérable sans créer un second événement.
        for attempt in range(SYNC_ATTEMPTS):
            with self.redis.pipeline() as pipe:
                try:
                    pipe.watch(marker)
                    if not pipe.exists(marker):
                        pipe.multi()
                        pipe.xadd("mapgarage:events", event)
                        pipe.set(marker, "1")
                        pipe.execute()
                    break
                except WatchError:
                    if attempt == SYNC_ATTEMPTS - 1:
                        raise RedisError(conflict_message)

    def sync_carto(self, carto):
        self._publish_once(
            "mapgarage:carto:" + carto["id"] + ":created",
            {
                "type": "carto_created",
                "carto_id": carto["id"],
                "name": carto["name"],
                "created_at": carto["created_at"],
            },
            "Synchronisation concurrente, nouvel essai nécessaire",
        )
        self.db.cartos.update_one({"id": carto["id"]}, {"$set": {"redis_synced": True}})

    def comments(self, carto_id):
        records = self.redis.xrevrange("mapgarage:comments:" + carto_id, count=100)
        return [{"id": key, **fields} for key, fields in reversed(records)]

    def add_comment(self, carto_id, comment):
        with self.redis.pipeline(transaction=True) as pipe:
            pipe.xadd("mapgarage:comments:" + carto_id, comment)
            pipe.xadd(
                "mapgarage:events",
                {
                    "type": "comment_added",
                    "carto_id": carto_id,
                    "author": comment["author"],
                    "created_at": comment["created_at"],
                },
            )
            return pipe.execute()[0]

    def insert_ecu(self, stream, metadata):
        digest = metadata["id"]
        if self.db.ecu_maps.find_one({"_id": digest}):
            return False
        blob_id = None
        if self.blob_backend == "s3":
            pointer = {"blob_storage": self.s3.put(stream, metadata)}
        else:
            blob_id = self.files.put(
                stream, filename=metadata["filename"], metadata={"sha256": digest}
            )
            pointer = {"file_id": blob_id}
        try:
            result = self.db.ecu_maps.update_one(
                {"_id": digest}, {"$setOnInsert": {**metadata, **pointer}}, upsert=True
            )
        except Exception:
            if blob_id is not None:
                self.files.delete(blob_id)
            raise
        if result.upserted_id is None:
            if blob_id is not None:
                self.files.delete(blob_id)
            return False
        return True

    def get_ecu(self, digest):
        return self.db.ecu_maps.find_one({"_id": digest}, PUBLIC_ECU_FIELDS)

    def _open_record(self, record):
        location = record.get("blob_storage", {})
        if location.get("backend") == "s3":
            if self.s3 is None:
                raise BlobStorageError("Le stockage S3 de ce fichier doit être configuré.")
            return self.s3.open(location)
        return self.files.get(record["file_id"])

    def open_ecu(self, digest):
        record = self.db.ecu_maps.find_one({"_id": digest})
        return self._open_record(record) if record else None

    def migrate_ecu_to_s3(self, *, limit=None, dry_run=False, progress=None):
        if self.s3 is None:
            raise ValueError("Renseignez S3_BUCKET avant la migration.")
        query = {"blob_storage.backend": {"$ne": "s3"}, "file_id": {"$exists": True}}
        records = self.db.ecu_maps.find(query).sort("_id", 1)
        if limit is not None:
            records = records.limit(limit)
        result = {
            "migrated": 0,
            "eligible": 0,
            "bytes": 0,
            "dry_run": dry_run,
            "gridfs_copies_retained": True,
        }
        for record in records:
            result["eligible"] += 1
            result["bytes"] += record["size_bytes"]
            if dry_run:
                continue
            with self.files.get(record["file_id"]) as source:
                location = self.s3.put(source, record)
            self.s3.verify(location)
            changed = self.db.ecu_maps.update_one(
                {
                    "_id": record["_id"],
                    "file_id": record["file_id"],
                    "blob_storage.backend": {"$ne": "s3"},
                },
                {"$set": {"blob_storage": location}},
            )
            result["migrated"] += changed.modified_count
            if progress:
                progress(result["migrated"])
        return result

    def restore_gridfs_copies(self, *, dry_run=False):
        query = {"blob_storage.backend": "s3", "file_id": {"$exists": True}}
        result = {"restored": 0, "eligible": 0, "dry_run": dry_run}
        for record in self.db.ecu_maps.find(query):
            result["eligible"] += 1
            if dry_run:
                continue
            with self.files.get(record["file_id"]) as source:
                verify_stream(source, record["sha256"], record["size_bytes"])
            changed = self.db.ecu_maps.update_one(
                {
                    "_id": record["_id"],
                    "file_id": record["file_id"],
                    "blob_storage": record["blob_storage"],
                },
                {"$unset": {"blob_storage": ""}},
            )
            result["restored"] += changed.modified_count
        return result

    def list_ecu(self, query="", read_type="", page=1, make="", model=""):
        filters = {}
        if query:
            pattern = {"$regex": re.escape(query), "$options": "i"}
            filters["$or"] = [
                {"filename": pattern},
                {"source_group": pattern},
                {"source_path": pattern},
            ]
        if read_type:
            filters["read_type"] = read_type
        if make:
            filters["vehicle_make"] = make
        if model:
            filters["vehicle_model"] = model
        total = self.db.ecu_maps.count_documents(filters)
        records = list(
            self.db.ecu_maps.find(filters, PUBLIC_ECU_FIELDS)
            .sort("filename", 1)
            .skip((page - 1) * CATALOG_PAGE_SIZE)
            .limit(CATALOG_PAGE_SIZE)
        )
        return {"items": records, "total": total, "page": page, "page_size": CATALOG_PAGE_SIZE}

    def ecu_stats(self):
        groups = list(
            self.db.ecu_maps.aggregate(
                [
                    {
                        "$group": {
                            "_id": "$read_type",
                            "count": {"$sum": 1},
                            "bytes": {"$sum": "$size_bytes"},
                        }
                    }
                ]
            )
        )
        return {
            "count": sum(g["count"] for g in groups),
            "total_bytes": sum(g["bytes"] for g in groups),
            "read_types": {g["_id"]: g["count"] for g in groups},
        }

    def pending_ecu(self):
        return list(self.db.ecu_maps.find({"redis_synced": False}, PUBLIC_ECU_FIELDS).limit(100))

    def sync_ecu(self, record):
        self._publish_once(
            "mapgarage:ecu:" + record["id"] + ":imported",
            {
                "type": "ecu_imported",
                "ecu_id": record["id"],
                "filename": record["filename"],
                "read_type": record["read_type"],
                "size_bytes": str(record["size_bytes"]),
                "created_at": record["created_at"],
            },
            "Import concurrent, réessayer",
        )
        self.db.ecu_maps.update_one({"_id": record["id"]}, {"$set": {"redis_synced": True}})

    def index_vehicles(self):
        count = 0
        for record in self.db.ecu_maps.find({"vehicle_index_version": {"$ne": VEHICLE_VERSION}}):
            self.db.ecu_maps.update_one({"_id": record["_id"]}, {"$set": infer_vehicle(record)})
            count += 1
        return count

    def index_ecu_formats(self):
        count = 0
        for record in self.db.ecu_maps.find({}):
            stream = self._open_record(record)
            try:
                fields = classify_asset(record["filename"], stream.read(64), record["size_bytes"])
            finally:
                stream.close()
            if any(record.get(key) != value for key, value in fields.items()):
                self.db.ecu_maps.update_one({"_id": record["_id"]}, {"$set": fields})
                count += 1
        return count

    def identify_ecu(self, refresh=False):
        query = {} if refresh else {"ecu_identity.version": {"$ne": IDENTITY_VERSION}}
        count = 0
        for record in self.db.ecu_maps.find(query):
            stream = self._open_record(record)
            try:
                identity = identify(stream, record)
            finally:
                stream.close()
            self.db.ecu_maps.update_one(
                {"_id": record["_id"]}, {"$set": {"ecu_identity": identity}}
            )
            count += 1
        records = list(self.db.ecu_maps.find({}, {"file_id": 0}))
        return {
            "indexed": count,
            "statuses": dict(Counter(r["ecu_identity"]["status"] for r in records)),
            "families_found": sum(bool(r["ecu_identity"]["family"]) for r in records),
            "with_references": sum(bool(r["ecu_identity"]["references"]) for r in records),
            "theoretical_curves": sum(estimate(r) is not None for r in records),
        }

    def related_ecu_definitions(self, record):
        values = {
            item["value"]
            for item in record.get("ecu_identity", {}).get("references", [])
            if item["kind"]
            in {
                "software_reference",
                "software_declared",
                "bosch_reference",
                "vag_reference",
                "a2l_epk",
            }
        }
        if not values:
            return []
        records = self.db.ecu_maps.find(
            {
                "_id": {"$ne": record["id"]},
                "asset_type": "definition",
                "ecu_identity.references.value": {"$in": sorted(values)},
            },
            {"file_id": 0},
        ).limit(10)
        return [
            {
                "id": r["id"],
                "filename": r["filename"],
                "shared_references": sorted(
                    values & {item["value"] for item in r["ecu_identity"]["references"]}
                ),
                "compatibility_verified": False,
            }
            for r in records
        ]

    def vehicle_options(self, make=""):
        field = "vehicle_model" if make else "vehicle_make"
        match = {"vehicle_make": make} if make else {"vehicle_make": {"$exists": True}}
        groups = self.db.ecu_maps.aggregate(
            [
                {"$match": match},
                {"$group": {"_id": "$" + field, "count": {"$sum": 1}}},
                {"$sort": {"_id": 1}},
            ]
        )
        return [{"name": item["_id"], "count": item["count"]} for item in groups if item["_id"]]

    def calibration_catalog(self, kind="firmware", query="", page=1):
        filters = {}
        if kind == "a2l":
            filters["filename"] = {"$regex": r"\.a2l$", "$options": "i"}
        elif kind == "odx":
            filters["filename"] = {"$regex": r"\.odx(?:-[a-z])?$", "$options": "i"}
        elif kind == "firmware":
            filters["asset_type"] = {"$in": ["binary", "firmware_text"]}
        else:
            raise ValueError("Type de catalogue de calibration invalide.")
        if query:
            filters = {
                "$and": [filters, {"filename": {"$regex": re.escape(query), "$options": "i"}}]
            }
        fields = {
            key: 1
            for key in (
                "id",
                "filename",
                "size_bytes",
                "asset_type",
                "vehicle_make",
                "vehicle_model",
            )
        }
        fields["_id"] = 0
        records = list(
            self.db.ecu_maps.find(filters, fields)
            .sort([("filename", 1), ("id", 1)])
            .skip((page - 1) * 100)
            .limit(100)
        )
        return {
            "items": records,
            "total": self.db.ecu_maps.count_documents(filters),
            "page": page,
            "page_size": 100,
        }

    def calibration_link(self, digest):
        return self.db.ecu_calibration_links.find_one(
            {"firmware_id": digest}, {"_id": 0}, sort=[("created_at", -1)]
        )

    def save_calibration_link(self, link):
        self.db.ecu_calibration_links.insert_one({**link, "_id": link["id"]})
        return link
