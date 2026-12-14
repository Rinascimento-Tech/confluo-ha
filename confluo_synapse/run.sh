#!/usr/bin/env bash
set -euo pipefail

export SYNAPSE_CONFIG_DIR=/data
export SYNAPSE_DATA_DIR=/data
export CONFLUO_SHARE_DIR=/share/confluo

python3 /usr/local/bin/configure_synapse.py

# Ensure the admin user is created once Synapse is up (if admin_password is set).
# Password is read directly from /data/options.json inside Python (never passed in argv).
if [[ ! -f /data/.admin_created ]]; then
  (
    for _ in $(seq 1 60); do
      if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8008/_matrix/client/versions', timeout=2)" 2>/dev/null; then
        if python3 /usr/local/bin/configure_synapse.py --register-admin; then
          exit 0
        fi
      fi
      sleep 2
    done
    echo "[confluo-synapse] Admin user creation did not succeed before timeout; will retry on next start." >&2
  ) &
fi

exec /start.py
