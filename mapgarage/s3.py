"""Stockage privé S3 et lecture seekable pour les fichiers ECU immuables."""

import base64
import hashlib
import io
import operator
import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

CHUNK_BYTES = 1024 * 1024


class BlobStorageError(RuntimeError):
    """Erreur de stockage externe présentable sans divulguer les identifiants AWS."""


def call(client, operation, **parameters):
    try:
        return getattr(client, operation)(**parameters)
    except (BotoCoreError, ClientError, OSError) as error:
        raise BlobStorageError("Le stockage S3 est indisponible.") from error


def verify_stream(stream, digest, size):
    checksum = hashlib.sha256()
    total = 0
    for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
        checksum.update(chunk)
        total += len(chunk)
    if total != size or checksum.hexdigest() != digest:
        raise BlobStorageError("Le fichier stocké ne correspond pas au SHA-256 attendu.")


class S3Reader(io.RawIOBase):
    """Réutilise une réponse HTTP en lecture séquentielle et Range après un seek."""

    def __init__(self, client, location):
        super().__init__()
        self.client = client
        self.location = location
        self.size = location["size_bytes"]
        self.position = 0
        self.body = None

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        if self.closed:
            raise ValueError("Lecture d'un flux fermé.")
        return self.position

    def _disconnect(self):
        if self.body is not None:
            self.body.close()
            self.body = None

    def _connect(self):
        if self.body is not None or self.position >= self.size:
            return
        parameters = {"Bucket": self.location["bucket"], "Key": self.location["key"]}
        if self.position:
            parameters["Range"] = f"bytes={self.position}-"
        if self.location.get("version_id"):
            parameters["VersionId"] = self.location["version_id"]
        if self.location.get("etag"):
            parameters["IfMatch"] = self.location["etag"]
        response = call(self.client, "get_object", **parameters)
        self.body = response["Body"]
        if response["ContentLength"] != self.size - self.position:
            self._disconnect()
            raise BlobStorageError("La taille du fichier S3 a changé.")

    def seek(self, offset, whence=io.SEEK_SET):
        self.tell()
        offset = operator.index(offset)
        if whence not in (io.SEEK_SET, io.SEEK_CUR, io.SEEK_END):
            raise ValueError("Origine de déplacement invalide.")
        position = (
            offset + {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.size}[whence]
        )
        if position < 0:
            raise ValueError("Position négative dans le fichier.")
        if position != self.position:
            self._disconnect()
            self.position = position
        return self.position

    def read(self, size=-1):
        self.tell()
        if size == 0 or self.position >= self.size:
            return b""
        count = self.size - self.position
        if size is not None and size >= 0:
            count = min(count, size)
        self._connect()
        try:
            data = self.body.read(count)
        except (BotoCoreError, OSError) as error:
            self._disconnect()
            raise BlobStorageError("La lecture du fichier S3 a échoué.") from error
        if len(data) != count:
            self._disconnect()
            raise BlobStorageError("Le fichier S3 reçu est incomplet.")
        self.position += len(data)
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def close(self):
        self._disconnect()
        super().close()


class S3Blobs:
    def __init__(self, client, bucket, prefix="cartos", *, health_client=None):
        if not bucket:
            raise ValueError("S3_BUCKET doit être renseigné.")
        self.client = client
        self.health_client = health_client or client
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self._health = None
        self._health_until = 0

    @classmethod
    def from_env(cls):
        bucket = os.getenv("S3_BUCKET", "").strip()
        if not bucket:
            raise ValueError("S3_BUCKET doit être renseigné.")
        endpoint = os.getenv("S3_ENDPOINT_URL") or None
        session = boto3.Session(
            region_name=os.getenv("S3_REGION") or os.getenv("AWS_DEFAULT_REGION")
        )
        common = {
            "signature_version": "s3v4",
            "s3": {"addressing_style": "path" if endpoint else "auto"},
        }
        client = session.client(
            "s3",
            endpoint_url=endpoint,
            config=Config(
                connect_timeout=3,
                read_timeout=15,
                retries={"mode": "standard", "total_max_attempts": 3},
                **common,
            ),
        )
        health_client = session.client(
            "s3",
            endpoint_url=endpoint,
            config=Config(
                connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}, **common
            ),
        )
        return cls(client, bucket, os.getenv("S3_PREFIX", "cartos"), health_client=health_client)

    def health(self):
        now = time.monotonic()
        if now < self._health_until:
            return self._health
        try:
            call(self.health_client, "head_bucket", Bucket=self.bucket)
            self._health = True
        except BlobStorageError:
            self._health = False
        self._health_until = now + (30 if self._health else 5)
        return self._health

    def _location(self, key, digest, size, response):
        location = {
            "backend": "s3",
            "bucket": self.bucket,
            "key": key,
            "sha256": digest,
            "size_bytes": size,
        }
        if response.get("ETag"):
            location["etag"] = response["ETag"]
        if response.get("VersionId"):
            location["version_id"] = response["VersionId"]
        return location

    def put(self, stream, metadata):
        digest, size = metadata["sha256"], metadata["size_bytes"]
        key = "/".join(part for part in (self.prefix, digest) if part)
        checksum = base64.b64encode(bytes.fromhex(digest)).decode()
        position = stream.tell()
        try:
            for attempt in range(3):
                stream.seek(position)
                try:
                    response = self.client.put_object(
                        Bucket=self.bucket,
                        Key=key,
                        Body=stream,
                        ContentLength=size,
                        ContentType="application/octet-stream",
                        Metadata={"sha256": digest},
                        ChecksumSHA256=checksum,
                        IfNoneMatch="*",
                    )
                    return self._location(key, digest, size, response)
                except ClientError as error:
                    code = error.response.get("Error", {}).get("Code", "")
                    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                    if code == "ConditionalRequestConflict" or status == 409:
                        if attempt < 2:
                            continue
                    if code == "PreconditionFailed" or status == 412:
                        head = call(
                            self.client,
                            "head_object",
                            Bucket=self.bucket,
                            Key=key,
                            ChecksumMode="ENABLED",
                        )
                        if head["ContentLength"] != size:
                            raise BlobStorageError(
                                "Un objet S3 différent occupe cette clé."
                            ) from error
                        location = self._location(key, digest, size, head)
                        actual = head.get("ChecksumSHA256")
                        if actual and actual != checksum:
                            raise BlobStorageError(
                                "Un objet S3 différent occupe cette clé."
                            ) from error
                        if not actual:
                            self.verify(location)
                        return location
                    raise BlobStorageError("L'écriture du fichier S3 a échoué.") from error
                except (BotoCoreError, OSError) as error:
                    raise BlobStorageError("L'écriture du fichier S3 a échoué.") from error
        finally:
            stream.seek(position)

    def open(self, location):
        if location["bucket"] != self.bucket:
            raise BlobStorageError("Le bucket configuré ne correspond pas à ce fichier.")
        reader = S3Reader(self.client, location)
        try:
            reader._connect()
        except Exception:
            reader.close()
            raise
        return reader

    def verify(self, location):
        with self.open(location) as stream:
            verify_stream(stream, location["sha256"], location["size_bytes"])
