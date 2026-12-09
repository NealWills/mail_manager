# MailManager

A mobile-first H5 mailbox for Aliyun Enterprise Mail.

## Servers

- IMAP: `imap.mxhichina.com:993`, SSL
- SMTP: `smtp.mxhichina.com:465`, SSL

## Development

```bash
npm install
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm run dev
```

The Vite UI runs on `http://localhost:5173` and proxies `/api` to the FastAPI server on port `3001`.

## Production

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
npm run build
python3 -m uvicorn server.main:app --host 0.0.0.0 --port 3001
```

Put a reverse proxy such as Nginx or Caddy in front of port `3001` for `mailManager.aoiiiiyuki.work`.
Keep SSL enabled on the public domain and forward requests to `127.0.0.1:3001`.

Mailbox credentials are used only for the server-side IMAP/SMTP session. They are not stored in browser local storage or written to source files.

## Python project panel

This FastAPI application should use Gunicorn with a Uvicorn ASGI worker. Do not use the uWSGI mode.

Fill the panel as follows:

- Project name: `mailmanager`
- Python environment: Python `3.14` or a deployed Python version compatible with the packages
- Startup mode: `gunicorn`
- Project path: the absolute server path of this project
- Startup command:

```bash
gunicorn server.main:app --workers 1 --worker-class uvicorn.workers.UvicornWorker --bind 127.0.0.1:3001 --timeout 120 --graceful-timeout 30
```

- Run user: `www`
- Runtime directory: leave empty unless the panel requires an absolute virtualenv path
- Virtual environment: use `.venv`
- Requirements file: `requirements.txt`
- Environment variables: set `ENVIRONMENT=production`
- Auto start: enabled
- Port: `3001`

The sessions are stored in memory, so keep `--workers 1`. Increasing workers would split login sessions across processes.

Before starting the panel service, prepare the deployment on the server:

```bash
cd /path/to/MailManager
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm install
npm run build
.venv/bin/gunicorn server.main:app --workers 1 --worker-class uvicorn.workers.UvicornWorker --bind 127.0.0.1:3001 --timeout 120
```

If FastAPI or the other dependencies are missing in the Python environment used
by BaoTa, install them against the exact interpreter explicitly:

```bash
/www/server/pyporject_evn/versions/3.14.6/bin/python -m pip install --upgrade pip
/www/server/pyporject_evn/versions/3.14.6/bin/python -m pip install -r requirements.txt
/www/server/pyporject_evn/versions/3.14.6/bin/python -c "import fastapi, uvicorn, gunicorn, multipart; print('Python dependencies OK')"
```

Do not use a separate Django package installer or `pip install django` for this
project. If BaoTa offers a framework list, leave it as the project-independent
Gunicorn/ASGI mode and install only `requirements.txt`.

Configure the reverse proxy for `mailManager.aoiiiiyuki.work` to forward requests to `127.0.0.1:3001`. Use HTTPS on the public domain.

For BaoTa/Nginx, use the proxy block from
[`deploy/nginx-mailmanager.conf`](deploy/nginx-mailmanager.conf). It forwards
all application and `/api` requests to Gunicorn and allows 25 MB attachment
uploads.
