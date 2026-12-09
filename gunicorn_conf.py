# BaoTa/Gunicorn configuration for MailManager
import os


chdir = os.environ.get(
    "MAILMANAGER_ROOT",
    "/www/wwwroot/mailManager.aoiiiiyuki.work",
)

workers = 1
threads = 2
worker_class = "uvicorn.workers.UvicornWorker"
bind = os.environ.get("MAILMANAGER_BIND", "127.0.0.1:3001")
if os.environ.get("MAILMANAGER_USER"):
    user = os.environ["MAILMANAGER_USER"]

pidfile = os.path.join(chdir, "gunicorn.pid")
accesslog = os.environ.get("MAILMANAGER_ACCESS_LOG", "-")
errorlog = os.environ.get("MAILMANAGER_ERROR_LOG", "-")
loglevel = "info"

timeout = 120
graceful_timeout = 30
keepalive = 5
