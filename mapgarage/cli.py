"""Commandes Flask pour importer et réindexer le catalogue local."""

import json
from pathlib import Path

import click
from flask import current_app
from redis.exceptions import RedisError

from .ecu import MAX_IMPORT_FILE, describe


def register_cli(app):
    @app.cli.command("identify-ecu")
    @click.option("--refresh", is_flag=True, help="Relire aussi les fiches déjà identifiées.")
    def identify_ecu(refresh):
        """Identifier les familles et références ECU par indices, sans modifier les contenus."""
        click.echo(
            json.dumps(current_app.extensions["storage"].identify_ecu(refresh), ensure_ascii=False)
        )

    @app.cli.command("index-ecu-formats")
    def index_ecu_formats():
        """Actualiser les indications de format sans modifier les contenus ni les événements."""
        click.echo(json.dumps({"indexed": current_app.extensions["storage"].index_ecu_formats()}))

    @app.cli.command("index-vehicles")
    def index_vehicles():
        """Indexer marque/modèle sans relire ni modifier les binaires."""
        store = current_app.extensions["storage"]
        count = store.index_vehicles()
        click.echo(json.dumps({"indexed": count, "inference": "filename/path"}))

    @app.cli.command("import-ecu")
    @click.option(
        "--manifest", "manifest_path", type=click.Path(exists=True, path_type=Path), required=True
    )
    @click.option("--limit", type=click.IntRange(min=1), default=None)
    def import_ecu(manifest_path, limit):
        """Importer les fichiers vérifiés d'un manifeste dans MongoDB/GridFS et Redis."""
        manifest_path = manifest_path.resolve()
        base = manifest_path.parent
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = manifest["files"][:limit] if limit else manifest["files"]
        store = current_app.extensions["storage"]
        store.ensure_indexes()
        created = duplicates = pending = 0
        for index, entry in enumerate(entries, 1):
            path = (base / entry["sample_path"]).resolve()
            if not path.is_relative_to(base):
                raise click.ClickException("Chemin de fichier hors du dossier du manifeste.")
            with path.open("rb") as stream:
                metadata = describe(
                    stream,
                    path.name,
                    entry["read_type"],
                    entry["source_group"],
                    entry["path"],
                    max_size=MAX_IMPORT_FILE,
                )
                if entry.get("source_archive"):
                    metadata["source_archive"] = entry["source_archive"]
                if (
                    metadata["sha256"] != entry["sha256"]
                    or metadata["size_bytes"] != entry["size_bytes"]
                ):
                    raise click.ClickException("Fichier différent du manifeste : " + entry["path"])
                is_new = store.insert_ecu(stream, metadata)
                created += int(is_new)
                duplicates += int(not is_new)
                try:
                    store.sync_ecu(store.get_ecu(metadata["id"]))
                except RedisError:
                    pending += 1
            if index % 250 == 0:
                click.echo(f"{index}/{len(entries)} fichiers traités")
        from . import socketio

        socketio.emit("ecu_imported", {"count": created})
        click.echo(
            json.dumps({"created": created, "duplicates": duplicates, "redis_pending": pending})
        )
