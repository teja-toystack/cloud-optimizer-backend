#!/bin/sh
set -eu

missing=""
for key in \
  DJANGO_SECRET_KEY \
  DJANGO_DEBUG \
  DJANGO_ALLOWED_HOSTS \
  BACKEND_PUBLIC_URL \
  PORT \
  GUNICORN_WORKERS \
  DATABASE_URL \
  REDIS_URL \
  CORS_ALLOWED_ORIGINS \
  CSRF_TRUSTED_ORIGINS \
  COOKIE_SECURE \
  COOKIE_SAMESITE \
  JWT_ACCESS_MINUTES \
  JWT_REFRESH_DAYS \
  JWT_REFRESH_COOKIE_NAME \
  FERNET_KEY \
  PLATFORM_AWS_ACCOUNT_ID \
  AWS_REGION \
  AWS_USE_INSTANCE_CREDENTIALS \
  BEDROCK_REGION \
  BEDROCK_MODEL_ID \
  ENABLED_PROVIDERS
do
  eval "val=\${$key:-}"
  if [ -z "$val" ]; then
    missing="$missing $key"
  fi
done

if [ -z "${AWS_USE_INSTANCE_CREDENTIALS:-}" ]; then
  :
elif [ "$AWS_USE_INSTANCE_CREDENTIALS" = "false" ] || [ "$AWS_USE_INSTANCE_CREDENTIALS" = "False" ] || [ "$AWS_USE_INSTANCE_CREDENTIALS" = "0" ]; then
  if [ -z "${AWS_ACCESS_KEY_ID:-}" ]; then
    missing="$missing AWS_ACCESS_KEY_ID"
  fi
  if [ -z "${AWS_SECRET_ACCESS_KEY:-}" ]; then
    missing="$missing AWS_SECRET_ACCESS_KEY"
  fi
fi

if [ -z "${COOKIE_DOMAIN+x}" ]; then
  missing="$missing COOKIE_DOMAIN"
fi

if [ -n "$missing" ]; then
  echo "Missing required environment variables:$missing" >&2
  echo "Every value must be supplied at runtime. The process will not start." >&2
  echo "COOKIE_DOMAIN may be empty, but the variable must be set." >&2
  exit 1
fi

celery_pool() {
  # threads stays in one process (same memory as solo) but waits on sockets
  # instead of busy-polling Redis. solo pins a CPU core even when idle.
  echo "${CELERY_POOL:-threads}"
}

gunicorn_tmp() {
  if [ -w /dev/shm ]; then
    echo /dev/shm
  else
    echo /tmp
  fi
}

start_web() {
  workers="${1:-$GUNICORN_WORKERS}"
  tmpdir="$(gunicorn_tmp)"
  max_requests="${GUNICORN_MAX_REQUESTS:-400}"
  echo "[web] gunicorn 0.0.0.0:${PORT} workers=${workers} tmp=${tmpdir}"
  exec gunicorn config.wsgi:application \
    --bind "0.0.0.0:${PORT}" \
    --workers "${workers}" \
    --worker-tmp-dir "${tmpdir}" \
    --max-requests "${max_requests}" \
    --max-requests-jitter 40 \
    --timeout 120 \
    --keep-alive 5 \
    --access-logfile - \
    --error-logfile - \
    --capture-output
}

start_worker() {
  pool="$(celery_pool)"
  concurrency="${CELERY_CONCURRENCY:-1}"
  echo "[worker] celery -A config worker -l info -Q default,scans,ai --pool=${pool} --concurrency=${concurrency}"
  exec celery -A config worker -l info -Q default,scans,ai \
    --pool="$pool" \
    --concurrency="$concurrency" \
    --without-gossip \
    --without-mingle \
    --without-heartbeat
}

# Run API + worker in this container so kubectl/docker logs show both streams.
run_web_and_worker() {
  # One gunicorn worker next to Celery — two workers OOM this pod on boot.
  combined_workers="${GUNICORN_COMBINED_WORKERS:-1}"
  start_web "$combined_workers" &
  web_pid=$!
  start_worker &
  worker_pid=$!
  echo "[entrypoint] web pid=${web_pid} worker pid=${worker_pid} (both stdout/stderr in this log)"

  shutdown() {
    trap - INT TERM
    echo "[entrypoint] stopping web (${web_pid}) and worker (${worker_pid})"
    kill -TERM "$web_pid" "$worker_pid" 2>/dev/null || true
    wait "$web_pid" 2>/dev/null || true
    wait "$worker_pid" 2>/dev/null || true
  }
  trap shutdown INT TERM

  while kill -0 "$web_pid" 2>/dev/null && kill -0 "$worker_pid" 2>/dev/null; do
    sleep 1
  done

  if ! kill -0 "$web_pid" 2>/dev/null; then
    echo "[entrypoint] gunicorn exited; stopping celery worker"
  else
    echo "[entrypoint] celery worker exited; stopping gunicorn"
  fi
  shutdown
  exit 1
}

cmd="${1:-}"
if [ -z "$cmd" ]; then
  echo "Usage: entrypoint.sh <all|web|web-only|worker|beat>" >&2
  exit 1
fi
shift || true

case "$cmd" in
  all|web)
    run_web_and_worker
    ;;
  web-only)
    start_web
    ;;
  worker)
    start_worker
    ;;
  beat)
    exec celery -A config beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
    ;;
  *)
    echo "Unknown command: $cmd (use all, web, web-only, worker, or beat)" >&2
    exit 1
    ;;
esac
