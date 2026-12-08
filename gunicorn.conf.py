"""Release configuration for the existing single-instance Render web service."""
import os

# Gunicorn discovers this file in the repository root with the existing start command.
# Render's platform GUNICORN_CMD_ARGS can override the bind; no custom PORT is needed.
bind = "0.0.0.0:" + os.environ.get("PORT", "10000")
workers = 1
threads = 1
worker_class = "sync"
timeout = 120
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
