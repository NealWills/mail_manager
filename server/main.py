import imaplib
import mimetypes
import os
import re
import smtplib
import ssl
import uuid
import logging
import sqlite3
import time
import base64
from urllib.parse import quote
from email import policy
from email.header import decode_header, make_header
from email.message import Message
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.parser import BytesParser
from email.utils import formatdate, getaddresses
from pathlib import Path
from typing import Any

from html import escape as html_escape
from html.parser import HTMLParser
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel


IMAP_HOST = "imap.mxhichina.com"
IMAP_PORT = 993
SMTP_HOST = "smtp.mxhichina.com"
SMTP_PORT = 465
SESSION_COOKIE = "mailmanager_session"
SESSION_TTL_SECONDS = 8 * 60 * 60

sessions: dict[str, dict[str, Any]] = {}
logger = logging.getLogger("mailmanager")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SESSION_STORE = DATA_DIR / "sessions.db"

try:
    SESSION_STORE.chmod(0o600)
except (PermissionError, FileNotFoundError):
    pass

with sqlite3.connect(SESSION_STORE) as db:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            password TEXT NOT NULL,
            expires_at INTEGER NOT NULL
        )
        """
    )
    db.commit()

try:
    SESSION_STORE.chmod(0o600)
except (PermissionError, OSError):
    pass

app = FastAPI(title="MailManager")


class LoginRequest(BaseModel):
    email: str
    password: str


class MoveRequest(BaseModel):
    folder: str = "INBOX"


def get_session(request: Request) -> dict[str, Any]:
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id:
        raise HTTPException(status_code=401, detail="Not signed in")
    session = sessions.get(session_id)
    if not session:
        with sqlite3.connect(SESSION_STORE) as db:
            row = db.execute(
                "SELECT email, password, expires_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        if not row or int(row[2]) <= int(time.time()):
            raise HTTPException(status_code=401, detail="Not signed in")
        session = {
            "email": row[0],
            "password": row[1],
            "imap": None,
        }
        sessions[session_id] = session

    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    with sqlite3.connect(SESSION_STORE) as db:
        db.execute(
            "UPDATE sessions SET expires_at = ? WHERE id = ?",
            (expires_at, session_id),
        )
        db.commit()
        db.execute(
            "DELETE FROM sessions WHERE expires_at <= ?",
            (int(time.time()),),
        )
        db.commit()
    return session


def connect_imap(email: str, password: str) -> imaplib.IMAP4_SSL:
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    imap.login(email, password)
    return imap


def ensure_imap(session: dict[str, Any]) -> imaplib.IMAP4_SSL:
    imap = session.get("imap")
    try:
        if imap is not None:
            status, _ = imap.noop()
            if status == "OK":
                return imap
    except (imaplib.IMAP4.error, OSError):
        pass
    imap = connect_imap(session["email"], session["password"])
    session["imap"] = imap
    return imap


def reconnect_imap(session: dict[str, Any]) -> imaplib.IMAP4_SSL:
    old_imap = session.get("imap")
    if old_imap is not None:
        try:
            old_imap.shutdown()
        except (AttributeError, imaplib.IMAP4.error, OSError):
            pass
    imap = connect_imap(session["email"], session["password"])
    session["imap"] = imap
    return imap


def decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeDecodeError):
        return value


def parse_address(value: str | None) -> dict[str, str | None] | None:
    if not value:
        return None
    addresses = getaddresses([value])
    if not addresses:
        return None
    name, address = addresses[0]
    return {
        "name": decode_header_value(name) or None,
        "address": address or None,
    }


def parse_addresses(value: str | None) -> list[dict[str, str | None]]:
    if not value:
        return []
    result: list[dict[str, str | None]] = []
    for name, address in getaddresses([value]):
        if address:
            result.append({
                "name": decode_header_value(name) or None,
                "address": address,
            })
    return result


def get_message_part(message: Message, preferred_type: str) -> tuple[str, str] | None:
    for part in message.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        if content_type != preferred_type:
            continue
        charset = part.get_content_charset() or "utf-8"
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        try:
            return payload.decode(charset, errors="replace"), charset
        except LookupError:
            return payload.decode("utf-8", errors="replace"), "utf-8"
    return None


def message_preview(message: Message) -> str:
    plain = get_message_part(message, "text/plain")
    if plain:
        text = plain[0]
    else:
        html = get_message_part(message, "text/html")
        if not html:
            return ""
        text = re.sub(r"<[^>]+>", " ", html[0])
    return re.sub(r"\s+", " ", text).strip()[:180]


def parse_folder_name(name_bytes: bytes) -> str:
    name = name_bytes.decode("utf-8", errors="replace").strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    name = name.replace("\\\"", "\"").replace("\\\\", "\\")
    return decode_modified_utf7(name)


def decode_modified_utf7(value: str) -> str:
    result: list[str] = []
    index = 0
    while index < len(value):
        ampersand = value.find("&", index)
        if ampersand < 0:
            result.append(value[index:])
            break
        result.append(value[index:ampersand])
        dash = value.find("-", ampersand + 1)
        if dash < 0:
            result.append(value[ampersand:])
            break
        token = value[ampersand + 1:dash]
        if token == "":
            result.append("&")
        else:
            encoded = token.replace(",", "/")
            encoded += "=" * ((4 - len(encoded) % 4) % 4)
            try:
                decoded = base64.b64decode(encoded, altchars=b"+/")
                result.append(decoded.decode("utf-16-be"))
            except (ValueError, UnicodeDecodeError, base64.binascii.Error):
                result.append(value[ampersand:dash + 1])
        index = dash + 1
    return "".join(result)


def list_folders(imap: imaplib.IMAP4_SSL) -> list[dict[str, Any]]:
    status, data = imap.list()
    if status != "OK" or not data:
        return []
    folders: list[dict[str, Any]] = []
    for raw in data:
        if not isinstance(raw, bytes):
            continue
        match = re.match(rb'\(([^)]*)\)\s+(NIL|"(?:[^"\\]|\\.)*")\s+(.*)$', raw)
        if not match:
            continue
        flags = match.group(1).decode("ascii", errors="replace")
        separator = match.group(2).decode("utf-8", errors="replace").strip('"')
        name_bytes = match.group(3)
        name = parse_folder_name(name_bytes)
        special_use = next(
            (
                flag
                for flag in flags.split()
                if flag.startswith("\\") and flag.lower() in {
                    "\\sent",
                    "\\trash",
                    "\\drafts",
                    "\\archive",
                    "\\junk",
                }
            ),
            None,
        )
        folders.append({
            "name": name,
            "path": name,
            "delimiter": None if separator == "NIL" else separator,
            "specialUse": special_use,
            "subscribed": True,
        })
    return folders


def find_trash_folder(imap: imaplib.IMAP4_SSL) -> str | None:
    folders = list_folders(imap)
    for folder in folders:
        if folder["specialUse"] and folder["specialUse"].lower() == "\\trash":
            return str(folder["path"])
    for folder in folders:
        name = str(folder["name"])
        if re.search(r"trash|deleted|废纸篓", name, re.I):
            return str(folder["path"])
    return None


def fetch_raw_message(imap: imaplib.IMAP4_SSL, folder: str, uid: int) -> Message | None:
    status, _ = imap.select(folder, readonly=False)
    if status != "OK":
        return None
    status, data = imap.uid("fetch", str(uid), "(RFC822)")
    if status != "OK" or not data:
        return None
    raw = None
    for item in data:
        if isinstance(item, tuple) and len(item) >= 2:
            raw = item[1]
            break
    if not isinstance(raw, bytes):
        return None
    return BytesParser(policy=policy.default).parsebytes(raw)


def attachment_parts(message: Message) -> list[tuple[Message, str, str, bytes]]:
    result: list[tuple[Message, str, str, bytes]] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        disposition = str(part.get("Content-Disposition", "")).lower()
        content_id = part.get("Content-ID")
        if filename or "attachment" in disposition or content_id:
            payload = part.get_payload(decode=True) or b""
            name = decode_header_value(filename) if filename else f"attachment-{len(result) + 1}"
            content_type = part.get_content_type()
            result.append((part, name, content_type, payload))
    return result


def sanitize_html(html: str) -> str:
    allowed_tags = {
        "a",
        "abbr",
        "address",
        "article",
        "aside",
        "b",
        "bdi",
        "bdo",
        "blockquote",
        "br",
        "caption",
        "cite",
        "code",
        "col",
        "colgroup",
        "data",
        "dd",
        "del",
        "details",
        "dfn",
        "div",
        "dl",
        "dt",
        "em",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "html",
        "head",
        "body",
        "img",
        "kbd",
        "label",
        "legend",
        "li",
        "main",
        "mark",
        "nav",
        "ol",
        "optgroup",
        "option",
        "p",
        "pre",
        "q",
        "s",
        "samp",
        "section",
        "small",
        "span",
        "strike",
        "strong",
        "sub",
        "summary",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "time",
        "tr",
        "u",
        "ul",
        "var",
        "wbr",
        "center",
    }
    universal_attributes = {
        "class",
        "title",
        "align",
        "valign",
        "width",
        "height",
        "border",
        "cellpadding",
        "cellspacing",
        "colspan",
        "rowspan",
        "bgcolor",
        "color",
    }
    blocked_tags = {
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "form",
        "input",
        "button",
        "meta",
        "link",
        "base",
    }
    void_tags = {
        "area",
        "br",
        "col",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }

    class MailHtmlSanitizer(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.output: list[str] = []
            self.blocked_depth = 0

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            tag = tag.lower()
            if tag in blocked_tags:
                self.blocked_depth += 1
                return
            if self.blocked_depth:
                return
            if tag not in allowed_tags:
                return

            allowed_attributes = universal_attributes.copy()
            if tag == "a":
                allowed_attributes.update({"href", "target", "rel"})
            elif tag == "img":
                allowed_attributes.update({"src", "alt"})

            safe_attrs: list[str] = []
            for name, value in attrs:
                name = name.lower()
                if name not in allowed_attributes:
                    continue
                if value is None:
                    continue
                if name in {"href", "src"}:
                    lower_value = value.strip().lower()
                    if name == "href":
                        valid = (
                            lower_value.startswith(("http://", "https://", "mailto:", "#", "//"))
                        )
                    else:
                        valid = (
                            lower_value.startswith(("http://", "https://", "//", "cid:", "data:image/"))
                        )
                    if not valid:
                        continue
                if name == "target":
                    value = "_blank"
                safe_attrs.append(f'{name}="{html_escape(value, quote=True)}"')

            attr_text = f" {' '.join(safe_attrs)}" if safe_attrs else ""
            self.output.append(f"<{tag}{attr_text}>")
            if tag in void_tags:
                self.output.append("")

        def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            tag = tag.lower()
            if tag in blocked_tags or self.blocked_depth:
                return
            self.handle_starttag(tag, attrs)
            if tag not in void_tags:
                self.output.append(f"</{tag}>")

        def handle_endtag(self, tag: str) -> None:
            tag = tag.lower()
            if tag in blocked_tags:
                if self.blocked_depth:
                    self.blocked_depth -= 1
                return
            if self.blocked_depth:
                return
            if tag in allowed_tags and tag not in void_tags:
                self.output.append(f"</{tag}>")

        def handle_data(self, data: str) -> None:
            if not self.blocked_depth:
                self.output.append(html_escape(data))

    sanitizer = MailHtmlSanitizer()
    sanitizer.feed(html)
    sanitizer.close()
    cleaned = "".join(sanitizer.output)
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<base target=\"_blank\"><style>"
        "html{color:#263248;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "font-size:14px;line-height:1.65}body{margin:0;padding:8px;overflow-wrap:anywhere}"
        "img{max-width:100%;height:auto}table{max-width:100%}"
        "</style></head><body>" + cleaned + "</body></html>"
    )


@app.post("/api/login")
def login(payload: LoginRequest):
    email = payload.email.strip()
    password = payload.password
    if not email or not password:
        raise HTTPException(status_code=400, detail="Email and password are required")
    try:
        imap = connect_imap(email, password)
    except (imaplib.IMAP4.error, OSError, ssl.SSLError) as exc:
        raise HTTPException(
            status_code=401,
            detail=f"Mail server login failed: {exc}",
        ) from exc

    session_id = uuid.uuid4().hex
    sessions[session_id] = {
        "email": email,
        "password": password,
        "imap": imap,
    }
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    with sqlite3.connect(SESSION_STORE) as db:
        db.execute(
            "INSERT OR REPLACE INTO sessions (id, email, password, expires_at) VALUES (?, ?, ?, ?)",
            (session_id, email, password, expires_at),
        )
        db.commit()
    response = JSONResponse({"email": email})
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        secure=os.getenv("ENVIRONMENT", os.getenv("NODE_ENV", "development")) == "production",
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return response


@app.get("/api/session")
def session_status(request: Request):
    session_id = request.cookies.get(SESSION_COOKIE)
    session = sessions.get(session_id) if session_id else None
    return {"authenticated": bool(session), "email": session["email"] if session else None}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "mailmanager"}


@app.post("/api/logout")
def logout(request: Request):
    session_id = request.cookies.get(SESSION_COOKIE)
    session = sessions.pop(session_id, None) if session_id else None
    if session and session.get("imap") is not None:
        try:
            session["imap"].logout()
        except (AttributeError, imaplib.IMAP4.error, OSError):
            pass
    if session_id:
        with sqlite3.connect(SESSION_STORE) as db:
            db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            db.commit()
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/folders")
def folders(request: Request):
    session = get_session(request)
    imap = ensure_imap(session)
    try:
        return {"folders": list_folders(imap)}
    except (imaplib.IMAP4.error, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not load folders: {exc}") from exc


@app.get("/api/messages")
def messages(request: Request, folder: str = "INBOX", page: int = 1, limit: int = 30):
    session = get_session(request)
    imap = ensure_imap(session)
    page = max(1, page)
    limit = min(100, max(1, limit))
    try:
        status, _ = imap.select(folder, readonly=True)
        if status != "OK":
            raise HTTPException(status_code=404, detail="Mailbox not found")
        status, data = imap.uid("search", None, "ALL")
        if status != "OK":
            raise HTTPException(status_code=500, detail="Could not search mailbox")
        uids = sorted(
            [int(uid) for uid in (data[0].split() if data and data[0] else [])],
            reverse=True,
        )
        total = len(uids)
        start = (page - 1) * limit
        selected = uids[start:start + limit]
        result: list[dict[str, Any]] = []
        for uid in selected:
            status, fetched = imap.uid("fetch", str(uid), "(RFC822 FLAGS)")
            if status != "OK" or not fetched:
                continue
            raw = None
            meta = b""
            for item in fetched:
                if isinstance(item, tuple):
                    meta = item[0]
                    raw = item[1]
            if not isinstance(raw, bytes):
                continue
            message = BytesParser(policy=policy.default).parsebytes(raw)
            subject = decode_header_value(message.get("Subject"))
            sender = parse_address(message.get("From"))
            date = message.get("Date")
            unread = b"\\Seen" not in meta.upper() if meta else True
            result.append({
                "uid": uid,
                "seq": uid,
                "subject": subject,
                "from": sender,
                "date": date,
                "unread": unread,
                "hasAttachments": bool(attachment_parts(message)),
                "preview": message_preview(message),
            })
        return {"messages": result, "total": total}
    except HTTPException:
        raise
    except (imaplib.IMAP4.error, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not load messages: {exc}") from exc


@app.get("/api/messages/{uid}")
def message_detail(request: Request, uid: int, folder: str = "INBOX"):
    session = get_session(request)
    if uid < 1:
        raise HTTPException(status_code=400, detail="Invalid message UID")
    try:
        imap = ensure_imap(session)
        try:
            message = fetch_raw_message(imap, folder, uid)
        except (imaplib.IMAP4.error, OSError, ssl.SSLError):
            imap = reconnect_imap(session)
            message = fetch_raw_message(imap, folder, uid)
        if message is None:
            raise HTTPException(status_code=404, detail="Message not found")
        html_part = get_message_part(message, "text/html")
        text_part = get_message_part(message, "text/plain")
        html = html_part[0] if html_part else ""
        text = text_part[0] if text_part else message_preview(message)

        attachments = attachment_parts(message)
        attachment_data: list[dict[str, Any]] = []
        for index, (_, filename, content_type, content) in enumerate(attachments):
            attachment_data.append({
                "index": index,
                "filename": filename,
                "contentType": content_type,
                "size": len(content),
            })

        if html:
            cid_map: dict[str, int] = {}
            for index, (part, _, _, _) in enumerate(attachments):
                cid = part.get("Content-ID")
                if cid:
                    cid_map[cid.strip("<>")] = index
            for cid, index in cid_map.items():
                escaped_cid = re.escape(cid)
                replacement = (
                    f"/api/messages/{uid}/attachments/{index}/download"
                    f"?folder={quote(folder, safe='')}"
                )
                html = re.sub(
                    rf"(?i)(cid:[\"']?<{escaped_cid}>|cid:<{escaped_cid}>|cid:{escaped_cid})",
                    replacement,
                    html,
                )
            html = sanitize_html(html)

        imap.uid("store", str(uid), "+FLAGS", "\\Seen")
        return {
            "uid": uid,
            "subject": decode_header_value(message.get("Subject")),
            "from": parse_address(message.get("From")),
            "to": parse_addresses(message.get("To")),
            "date": message.get("Date"),
            "html": html,
            "text": text,
            "attachments": attachment_data,
            "flags": [],
        }
    except HTTPException:
        raise
    except (imaplib.IMAP4.error, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not open message: {exc}") from exc
    except Exception as exc:
        logger.exception("Unexpected message detail failure uid=%s folder=%s", uid, folder)
        raise HTTPException(status_code=500, detail=f"Could not open message: {type(exc).__name__}: {exc}") from exc


@app.get("/api/messages/{uid}/attachments/{attachment_index}/download")
def download_attachment(
    request: Request,
    uid: int,
    attachment_index: int,
    folder: str = "INBOX",
):
    session = get_session(request)
    imap = ensure_imap(session)
    if uid < 1 or attachment_index < 0:
        raise HTTPException(status_code=400, detail="Invalid attachment")
    try:
        message = fetch_raw_message(imap, folder, uid)
        if message is None:
            raise HTTPException(status_code=404, detail="Message not found")
        attachments = attachment_parts(message)
        if attachment_index >= len(attachments):
            raise HTTPException(status_code=404, detail="Attachment not found")
        _, filename, content_type, content = attachments[attachment_index]
        safe_filename = filename.replace('"', "").replace("\r", "").replace("\n", "")
        return Response(
            content=content,
            media_type=content_type,
            headers={
                "Content-Disposition": f'attachment; filename="{safe_filename}"',
            },
        )
    except HTTPException:
        raise
    except (imaplib.IMAP4.error, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not download attachment: {exc}") from exc


@app.post("/api/messages/{uid}/move")
def move_message(request: Request, uid: int, payload: MoveRequest):
    session = get_session(request)
    imap = ensure_imap(session)
    if uid < 1:
        raise HTTPException(status_code=400, detail="Invalid message UID")
    try:
        status, _ = imap.select(payload.folder, readonly=False)
        if status != "OK":
            raise HTTPException(status_code=404, detail="Mailbox not found")
        trash = find_trash_folder(imap)
        if not trash:
            raise HTTPException(status_code=400, detail="Trash folder not found")
        status, _ = imap.uid("copy", str(uid), trash)
        if status != "OK":
            raise HTTPException(status_code=500, detail="Could not copy message to Trash")
        imap.uid("store", str(uid), "+FLAGS", "\\Deleted")
        imap.expunge()
        return {"ok": True, "destination": trash}
    except HTTPException:
        raise
    except (imaplib.IMAP4.error, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not move message: {exc}") from exc


@app.post("/api/send")
async def send_message(
    request: Request,
    to: str = Form(...),
    cc: str = Form(""),
    bcc: str = Form(""),
    subject: str = Form(""),
    body: str = Form(""),
    attachments: list[UploadFile] = File(default=[]),
):
    session = get_session(request)
    to = to.strip()
    cc = cc.strip()
    bcc = bcc.strip()
    if not to:
        raise HTTPException(status_code=400, detail="Recipient is required")

    message = MIMEMultipart()
    message["From"] = session["email"]
    message["To"] = to
    if cc:
        message["Cc"] = cc
    if bcc:
        message["Bcc"] = bcc
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message.attach(MIMEText(body, "plain", "utf-8"))

    html_body = (
        body.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br>")
    )
    message.attach(MIMEText(
        f'<div style="font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',sans-serif">'
        f"{html_body}</div>",
        "html",
        "utf-8",
    ))

    for upload in attachments:
        content = await upload.read()
        filename = upload.filename or "attachment"
        content_type = upload.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        maintype, _, subtype = content_type.partition("/")
        if maintype == "text":
            attachment = MIMEText(content.decode("utf-8", errors="replace"), _subtype=subtype or "plain")
        else:
            attachment = MIMEApplication(content, _subtype=subtype or "octet-stream")
        attachment.add_header("Content-Disposition", "attachment", filename=filename)
        message.attach(attachment)

    recipients = [
        address
        for _, address in getaddresses([to, cc, bcc])
        if address
    ]
    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=30) as smtp:
            smtp.login(session["email"], session["password"])
            smtp.sendmail(session["email"], recipients, message.as_string())
        return {"messageId": message.get("Message-ID") or uuid.uuid4().hex}
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not send message: {exc}") from exc


DIST_DIR = Path(__file__).resolve().parent.parent / "dist"


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def serve_spa(full_path: str):
    if DIST_DIR.is_dir():
        file_path = DIST_DIR / full_path
        if full_path and file_path.is_file():
            return FileResponse(file_path)
        index_file = DIST_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Not found")
