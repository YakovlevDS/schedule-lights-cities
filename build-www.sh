#!/bin/sh
# Збирає папку www/ з файлів PWA (запускається і локально, і на збірці F-Droid)
set -e
rm -rf www && mkdir -p www/data
cp index.html sw.js manifest.webmanifest bg.webp icon-*.png native-notify.js www/
[ -f schedule.json ] && cp schedule.json www/
[ -d data ] && cp -r data/. www/data/ || true
