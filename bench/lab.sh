#!/usr/bin/env bash
# A disposable MongoDB 9 with MongoDB's public sample data and a few ordinary mistakes in it.
#   bench/lab.sh up      about two minutes the first time (400 MB download)
#   bench/lab.sh down    removes the container and its data, keeps the download
set -euo pipefail
home="${LAB_HOME:-$HOME/.cache/mongodb-diagnose-lab}" name=mongodb-diagnose-lab port="${LAB_PORT:-27098}"
image=mongodb/mongodb-atlas-local:9.0.9@sha256:23db2d006b786e51d1d290f99ab68421ad3c2fe99e16423d08414f9da2008ece
sample=0410504b739610564c603a96f53380cc6dc67f4a3aea5eaa81cab4978d851c2e
here="$(cd "$(dirname "$0")" && pwd)"

case "${1:-}" in
  up)
    mkdir -p "$home/data" "$home/server"
    if [ ! -f "$home/sampledata.archive" ]; then
      curl -fsSL -o "$home/download" https://atlas-education.s3.amazonaws.com/sampledata.archive
      echo "$sample  $home/download" | shasum -a 256 -c --quiet || { echo "The sample data is not the file these tests were written for." >&2; exit 1; }
      mv "$home/download" "$home/sampledata.archive"
    fi
    cp "$here/../plugins/mongodb-diagnose/server/"package*.json "$home/server/"
    (cd "$home/server" && npm ci --ignore-scripts --omit=dev --no-audit --no-fund >/dev/null)
    # Every query is counted (the default is one in a hundred), so a short load gives stable numbers.
    docker run -d --name "$name" --user "$(id -u):$(id -g)" --memory 1800m -p "127.0.0.1:$port:27017" \
      -v "$home/data:/data/db" -v "$home/sampledata.archive:/sample.archive:ro" --entrypoint mongod "$image" \
      --dbpath /data/db --bind_ip_all --replSet rs0 --wiredTigerCacheSizeGB 0.4 --logpath /data/db/mongod.log --slowms 20 \
      --setParameter internalQueryStatsRateLimit=-1 --setParameter internalQueryStatsSampleRate=1 >/dev/null
    shell() { docker exec "$name" mongosh --quiet --eval "$1"; }
    for _ in $(seq 60); do shell 'db.version()' >/dev/null 2>&1 && break; sleep 1; done
    shell 'rs.initiate({ _id: "rs0", members: [{ _id: 0, host: "127.0.0.1:27017" }] }).ok' >/dev/null
    for _ in $(seq 60); do [ "$(shell 'db.hello().isWritablePrimary')" = true ] && break; sleep 1; done
    docker exec "$name" mongorestore --quiet --archive=/sample.archive --numInsertionWorkersPerCollection=2 \
      --nsInclude='sample_mflix.*' --nsInclude='sample_guides.*' --nsInclude='sample_airbnb.*' --nsInclude='sample_training.grades'
    export DRIVER_ROOT="$home/server" LAB_URI="mongodb://127.0.0.1:$port/?directConnection=true"
    for step in setup load contend; do LAB_SECONDS="${LAB_SECONDS:-20}" node "$here/workload.mjs" "$step"; done
    echo "export DIAGNOSE_LAB_URI='$LAB_URI' DIAGNOSE_LAB_DATA='$home/data' DRIVER_ROOT='$DRIVER_ROOT'"
    ;;
  down)
    docker rm -f "$name" >/dev/null
    rm -rf "$home/data" "$home/server"
    ;;
  *) sed -n '2,4p' "$0"; exit 2 ;;
esac
