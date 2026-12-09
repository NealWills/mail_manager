import os


chdir = os.environ.get(
    "MAILMANAGER_ROOT",
    "/www/wwwroot/mailManager.aoiiiiyuki.work",
)

workers = 1
threads = 2
worker_class = "uvicorn.workers.UvicornWorker"
bind = os.environ.get("MAILMANAGER_BIND", "127.0.0.1:3001")
user = "www"

pidfile = os.path.join(chdir, "gunicorn.pid")
accesslog = (
    "/www/wwwlogs/python/"
    "mailManager_aoiiiiyuki_work/gunicorn_acess.log"
)
errorlog = (
    "/www/wwwlogs/python/"
    "mailManager_aoiiiiyuki_work/gunicorn_error.log"
)
loglevel = "info"

timeout = 120
graceful_timeout = 30
keepalive = 5
