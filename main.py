"""JiETNG Flask and Gunicorn entry point."""

from modules.application import create_app
from modules.config_loader import HOST, LOG_FILE, PORT
from modules.logging_config import configure_logging
from modules.runtime.lifecycle import shutdown_runtime, start_runtime

configure_logging(LOG_FILE, __name__)
app = create_app(__name__)
start_runtime()

if __name__ == "__main__":
    try:
        app.run(host=HOST, port=PORT, threaded=True)
    finally:
        shutdown_runtime()
