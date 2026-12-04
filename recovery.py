"""Validate backups and recover isolated copies without overwriting the live collection."""
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import uuid
import zipfile
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from domain import Problem, now, postgres_environment

MAX_EXPANDED = 512*1024*1024

def inspect_archive(raw):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(entries)>10000 or len(names)!=len(set(names)) or sum(e.file_size for e in entries)>MAX_EXPANDED:
            raise ValueError()
        for entry in entries:
            name = entry.filename
            if name in {"collection.sql","RESTORE.txt","manifest.json"}:
                continue
            if not re.fullmatch(r"photos/[a-f0-9-]{36}\.(png|jpg|gif|webp)",name):
                raise ValueError()
        dump = archive.read("collection.sql")
        if b"PostgreSQL database dump" not in dump[:500]:
            raise ValueError()
        manifest = json.loads(archive.read("manifest.json")) if "manifest.json" in names else None
        if manifest:
            if manifest.get("format")!="shelf-life-postgresql" or manifest.get("version")!=2:
                raise ValueError()
            files = manifest.get("files",{})
            expected = {name for name in names if name=="collection.sql" or name.startswith("photos/")}
            if set(files)!=expected:
                raise ValueError()
            if any(hashlib.sha256(archive.read(name)).hexdigest()!=digest for name,digest in files.items()):
                raise ValueError()
        # psql meta commands can run local shell programs. Accept only pg_dump's
        # restricted-mode markers and COPY terminators, never executable meta commands.
        copying = False
        for line in dump.decode("utf-8").splitlines():
            value = line.strip()
            if copying:
                if value == r"\.":
                    copying = False
                continue
            if re.match(r"^COPY .* FROM stdin;$",value):
                copying = True
            elif value.startswith("\\") and not re.fullmatch(r"\\(?:un)?restrict [A-Za-z0-9]+",value):
                raise ValueError()
        if copying:
            raise ValueError()
        counts = manifest.get("counts",{}) if manifest else {}
        if any(key not in {"hauls","items","sessions","photos"} or type(value) is not int or value<0 for key,value in counts.items()):
            raise ValueError()
        images = {name.split("/",1)[1]:archive.read(name) for name in names if name.startswith("photos/")}
        return {"dump":dump,"images":images,"counts":counts,"created_at":manifest.get("created_at") if manifest else None}
    except (ValueError,KeyError,TypeError,UnicodeError,zipfile.BadZipFile,RuntimeError,OSError):
        raise Problem("This is not a valid Shelf Life PostgreSQL backup, or its contents have changed.",400,"invalid_backup") from None

class RecoveryManager:
    def __init__(self,directory,database_url,store_factory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True,exist_ok=True)
        self.original_url = database_url
        self.store_factory = store_factory
        self.lock = threading.RLock()
        self.path = self.directory/"collections.json"
        self.config = json.loads(self.path.read_text()) if self.path.is_file() else {"active":"original","copies":[]}
        self.active_id = self.config.get("active","original")

    def _copy(self,key):
        for copy in self.config["copies"]:
            if copy["id"]==key:
                return copy
        raise Problem("That recovered collection was not found.",404)

    def _location(self,key):
        if key=="original":
            return self.directory,self.original_url
        copy = self._copy(key)
        if not re.fullmatch(r"shelf_life_copy_[a-f0-9]{32}",copy["database_name"]):
            raise RuntimeError("Invalid recovered database name.")
        path=(self.directory/"restored"/copy["id"]).resolve()
        if self.directory not in path.parents:
            raise RuntimeError("Invalid recovered data directory.")
        return path,make_conninfo(self.original_url,dbname=copy["database_name"])

    def _save(self):
        temporary=self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.config,indent=2))
        temporary.replace(self.path)

    def open_active(self):
        directory,url=self._location(self.active_id)
        return self.store_factory(directory,database_url=url)

    def status(self):
        return {"collection_id":self.active_id,"copies":self.config["copies"]}

    def preview(self,raw):
        result=inspect_archive(raw)
        return {"counts":result["counts"],"photos":len(result["images"]),"created_at":result["created_at"],
                "separate_copy":True}

    def restore(self,raw,name=""):
        restored=inspect_archive(raw)
        key=uuid.uuid4().hex
        database="shelf_life_copy_"+key
        role="sl_restore_"+key
        password=secrets.token_hex(24)
        directory=self.directory/"restored"/key
        created=False
        role_created=False
        try:
            with self.lock,psycopg.connect(self.original_url,autocommit=True) as admin:
                owner=admin.execute("SELECT current_user").fetchone()[0]
                admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION").format(sql.Identifier(role),sql.Literal(password)))
                role_created=True
                admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database),sql.Identifier(role)))
                created=True
            url=make_conninfo(self.original_url,dbname=database,user=role,password=password)
            result=subprocess.run(["psql","--no-psqlrc","--set","ON_ERROR_STOP=1"],
                                  env=postgres_environment(url),input=restored["dump"],capture_output=True,timeout=120)
            if result.returncode:
                raise Problem("The backup could not be restored. Your current collection is unchanged.",400,"restore_failed")
            admin_url=make_conninfo(self.original_url,dbname=database)
            with psycopg.connect(admin_url,autocommit=True) as db:
                db.execute(sql.SQL("REASSIGN OWNED BY {} TO {}").format(sql.Identifier(role),sql.Identifier(owner)))
            with psycopg.connect(self.original_url,autocommit=True) as admin:
                admin.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(sql.Identifier(database),sql.Identifier(owner)))
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
                role_created=False
            images=directory/"photos"
            images.mkdir(parents=True,exist_ok=False)
            for filename,content in restored["images"].items():
                (images/filename).write_bytes(content)
            store=self.store_factory(directory,database_url=admin_url)
            with store.connect() as db:
                counts={table:db.execute(sql.SQL("SELECT count(*) AS total FROM {}").format(sql.Identifier(table))).fetchone()["total"]
                        for table in ("hauls","items","sessions","photos")}
                references=[row["filename"] for row in db.execute("SELECT filename FROM photos")]
            if restored["counts"] and counts!=restored["counts"]:
                raise Problem("The restored counts did not match the backup. Your current collection is unchanged.",400,"restore_failed")
            if set(references)!=set(restored["images"]):
                raise Problem("The backup is missing saved photos. Your current collection is unchanged.",400,"restore_failed")
            copy={"id":key,"name":str(name).strip()[:100] or "Recovered collection",
                  "database_name":database,"created_at":now(),"counts":counts}
            with self.lock:
                self.config["copies"].append(copy)
                self._save()
            return copy
        except Exception:
            if created:
                with psycopg.connect(self.original_url,autocommit=True) as db:
                    db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
            if role_created:
                with psycopg.connect(self.original_url,autocommit=True) as db:
                    db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
            if directory.is_dir():
                shutil.rmtree(directory)
            raise

    def activate(self,key):
        with self.lock:
            directory,url=self._location(key)
            store=self.store_factory(directory,database_url=url)
            old=self.config["active"]
            self.config["active"]=key
            try:
                self._save()
            except Exception:
                self.config["active"]=old
                raise
            self.active_id=key
            return store
