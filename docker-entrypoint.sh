#!/bin/sh
set -eu

if [ "${MURKOSHA_DEMO:-1}" = "1" ] && [ ! -s instance/murkosha.sqlite ]; then
    flask --app app init-db --demo
fi

exec "$@"

