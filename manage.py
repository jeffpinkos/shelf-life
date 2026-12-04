#!/usr/bin/env python3
"""Manage the local Docker stack using the Mac's standard Python."""
import argparse
import os
import secrets
import shutil
import subprocess
import sys
import uuid
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parent


def configuration():
    path = ROOT / ".env"
    if not path.exists():
        values = {
            "POSTGRES_PASSWORD": secrets.token_hex(24),
            "POSTGRES_PORT": "5438", "APP_PORT": "4317",
            "LOCAL_UID": str(os.getuid()), "LOCAL_GID": str(os.getgid()),
            "POSTICO_CONNECTION_ID": str(uuid.uuid4()),
        }
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as output:
            output.write("".join(key + "=" + value + "\n" for key, value in values.items()))
    values = {}
    for line in path.read_text().splitlines():
        if line and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    if not values.get("POSTGRES_PASSWORD") or values["POSTGRES_PASSWORD"] == "replace-with-a-random-password":
        raise RuntimeError("Set a generated POSTGRES_PASSWORD in .env before starting.")
    for name, default in (("APP_PORT", "4317"), ("POSTGRES_PORT", "5438")):
        values.setdefault(name, default)
        if not values[name].isdigit() or not 1024 <= int(values[name]) <= 65535:
            raise RuntimeError(name + " must be a port between 1024 and 65535.")
    return values


def compose(*arguments):
    if not shutil.which("docker"):
        raise RuntimeError("Docker Desktop is required. Install it and start Docker first.")
    subprocess.run(["docker", "compose", *arguments], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status", "test", "postico"))
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    try:
        settings = configuration()
        if args.action == "start":
            compose("up", "-d", "--build", "--wait", "--wait-timeout", "120", "app")
            url = "http://127.0.0.1:" + settings["APP_PORT"]
            print("Shelf Life is ready at " + url)
            if args.open:
                webbrowser.open(url)
        elif args.action == "stop":
            compose("stop", "app", "db")
            print("Shelf Life stopped. PostgreSQL data and photos are saved.")
        elif args.action == "status":
            compose("ps")
        elif args.action == "test":
            try:
                compose("--profile", "test", "run", "--build", "--rm", "test")
            finally:
                compose("--profile", "test", "stop", "test-db")
        else:
            compose("up", "-d", "--wait", "db")
            query = {"nickname": "Shelf Life"}
            if settings.get("POSTICO_CONNECTION_ID"):
                query["uuid"] = settings["POSTICO_CONNECTION_ID"]
            url = ("postico://shelf_life:" + quote(settings["POSTGRES_PASSWORD"], safe="") +
                   "@127.0.0.1:" + settings["POSTGRES_PORT"] + "/shelf_life?" + urlencode(query))
            subprocess.run(["/usr/bin/open", "-b", "at.eggerapps.Postico", url], check=True)
            print("Opened the Shelf Life connection in Postico.")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            print("The command did not complete. Check Docker Desktop and the details above.", file=sys.stderr)
        else:
            print(str(error), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
