#!/bin/zsh
cd -- "$(dirname -- "$0")"
exec python3 manage.py start --open
