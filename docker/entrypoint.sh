#!/bin/sh
set -e
mkdir -p /data/raw /data/attachments /data/images
chown -R appuser:appuser /data
exec runuser -u appuser -- "$@"
