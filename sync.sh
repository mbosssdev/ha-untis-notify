#!/bin/sh
# Copy the integration into the add-on folder (the add-on build can only see its own folder).
set -e
cd "$(dirname "$0")"
rm -rf untis_whatsapp/untis_notify
cp -r custom_components/untis_notify untis_whatsapp/untis_notify
find untis_whatsapp/untis_notify -name __pycache__ -prune -exec rm -rf {} +
