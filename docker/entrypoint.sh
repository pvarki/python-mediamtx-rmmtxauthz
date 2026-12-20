#!/bin/bash -l
# shellcheck disable=SC1091
. /container-init.sh

mkdir -p /ui_files/mtx
if [ -d "/ui_build" ]; then
    echo "Copying UI files from /ui_build → /ui_files/mtx ..."
    cp -r /ui_build/* /ui_files/mtx/
else
    echo "No UI found at /ui_build, skipping copy."
fi

# The UI reads the docs address from this file. Its guide links name the
# public site, and the UI moves them under this address.
: "${RMMTX_DOCS_BASE_URL:=https://docs.opendefence.fi}"
case "$RMMTX_DOCS_BASE_URL" in
  *[\"\\[:space:]]*)
    echo "RMMTX_DOCS_BASE_URL must not hold quotes, backslashes or spaces" >&2
    exit 1
    ;;
  http://* | https://*) ;;
  *)
    echo "RMMTX_DOCS_BASE_URL must be an http or https URL, got '$RMMTX_DOCS_BASE_URL'" >&2
    exit 1
    ;;
esac
echo "{\"docsBaseUrl\": \"${RMMTX_DOCS_BASE_URL%/}\"}" >/ui_files/mtx/config.json

set -e
if [ "$#" -eq 0 ]; then
  # FIXME: can we know the traefik/nginx internal docker ip easily ?
  exec gunicorn "rmmtxauthz.web.application:get_app()" --bind 0.0.0.0:8005 --forwarded-allow-ips='*' -w 4 -k uvicorn.workers.UvicornWorker
else
  exec "$@"
fi
