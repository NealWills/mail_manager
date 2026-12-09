import { useEffect, useMemo, useState, type ChangeEvent, type FormEvent } from 'react'
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LogOut,
  Menu,
  MoreHorizontal,
  Paperclip,
  PenLine,
  RefreshCw,
  Send,
  Trash2,
  X,
} from 'lucide-react'
import './App.css'

type Folder = {
  name: string
  path: string
  specialUse?: string
  delimiter?: string
  subscribed?: boolean
}

type MessageSummary = {
  uid: number
  seq: number
  subject: string
  from: { name?: string; address?: string } | null
  date: string | null
  unread: boolean
  hasAttachments: boolean
  preview: string
}

type Attachment = {
  index: number
  filename: string
  contentType: string
  size: number
  cid?: string
}

type MessageDetail = {
  uid: number
  subject: string
  from: { name?: string; address?: string } | null
  to: Array<{ name?: string; address?: string }>
  date: string | null
  html: string
  text: string
  attachments: Attachment[]
  flags: string[]
}

async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    credentials: 'include',
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status})`)
  }
  return data as T
}

function formatSender(from: MessageSummary['from']) {
  if (!from) return 'Unknown sender'
  return from.name || from.address || 'Unknown sender'
}

function formatDate(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  const now = new Date()
  if (date.toDateString() === now.toDateString()) return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  if (date.getFullYear() === now.getFullYear()) return date.toLocaleDateString([], { month: 'short', day: 'numeric' })
  return date.toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function App() {
  const [checking, setChecking] = useState(true)
  const [loggedIn, setLoggedIn] = useState(false)
  const [accountEmail, setAccountEmail] = useState('')
  const [loginPassword, setLoginPassword] = useState('')
  const [loginError, setLoginError] = useState('')
  const [loggingIn, setLoggingIn] = useState(false)

  const [folders, setFolders] = useState<Folder[]>([])
  const [folder, setFolder] = useState('INBOX')
  const [messages, setMessages] = useState<MessageSummary[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loadingMessages, setLoadingMessages] = useState(false)
  const [selectedUid, setSelectedUid] = useState<number | null>(null)
  const [message, setMessage] = useState<MessageDetail | null>(null)
  const [loadingMessage, setLoadingMessage] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [composeOpen, setComposeOpen] = useState(false)
  const [sending, setSending] = useState(false)
  const [toast, setToast] = useState('')

  const [to, setTo] = useState('')
  const [cc, setCc] = useState('')
  const [bcc, setBcc] = useState('')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [attachments, setAttachments] = useState<File[]>([])

  const limit = 30
  const totalPages = Math.max(1, Math.ceil(total / limit))

  const selectedFolderName = useMemo(
    () => folders.find((item) => item.path === folder)?.name || folder,
    [folders, folder],
  )

  async function loadFolders() {
    const data = await api<{ folders: Folder[] }>('/api/folders')
    setFolders(data.folders)
  }

  async function loadMessages(nextPage = page) {
    setLoadingMessages(true)
    setSelectedUid(null)
    setMessage(null)
    try {
      const data = await api<{ messages: MessageSummary[]; total: number }>(
        `/api/messages?folder=${encodeURIComponent(folder)}&page=${nextPage}&limit=${limit}`,
      )
      setMessages(data.messages)
      setTotal(data.total)
      setPage(nextPage)
    } catch (error) {
      setToast(error instanceof Error ? error.message : 'Could not load messages')
    } finally {
      setLoadingMessages(false)
    }
  }

  async function openMessage(uid: number) {
    setSelectedUid(uid)
    setLoadingMessage(true)
    setMenuOpen(false)
    try {
      const data = await api<MessageDetail>(
        `/api/messages/${uid}?folder=${encodeURIComponent(folder)}`,
      )
      setMessage(data)
      setMessages((current) =>
        current.map((item) => item.uid === uid ? { ...item, unread: false } : item),
      )
    } catch (error) {
      setToast(error instanceof Error ? error.message : 'Could not open message')
    } finally {
      setLoadingMessage(false)
    }
  }

  useEffect(() => {
    api<{ authenticated: boolean; email?: string }>('/api/session')
      .then(async (data) => {
        if (data.authenticated) {
          setLoggedIn(true)
          setAccountEmail(data.email || '')
          await loadFolders()
          await loadMessages(1)
        }
      })
      .catch(() => setLoggedIn(false))
      .finally(() => setChecking(false))
  }, [])

  useEffect(() => {
    if (loggedIn) loadMessages(1)
  }, [folder])

  async function handleLogin(event: FormEvent) {
    event.preventDefault()
    setLoggingIn(true)
    setLoginError('')
    try {
      const data = await api<{ email: string }>('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: accountEmail, password: loginPassword }),
      })
      setAccountEmail(data.email)
      setLoginPassword('')
      setLoggedIn(true)
      await loadFolders()
      await loadMessages(1)
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : 'Login failed')
    } finally {
      setLoggingIn(false)
    }
  }

  async function handleLogout() {
    await api('/api/logout', { method: 'POST' }).catch(() => undefined)
    setLoggedIn(false)
    setFolders([])
    setMessages([])
    setMessage(null)
  }

  async function handleSend(event: FormEvent) {
    event.preventDefault()
    setSending(true)
    setToast('')
    try {
      const form = new FormData()
      form.append('to', to)
      form.append('cc', cc)
      form.append('bcc', bcc)
      form.append('subject', subject)
      form.append('body', body)
      attachments.forEach((file) => form.append('attachments', file))
      await api<{ messageId: string }>('/api/send', { method: 'POST', body: form })
      setComposeOpen(false)
      setTo('')
      setCc('')
      setBcc('')
      setSubject('')
      setBody('')
      setAttachments([])
      setToast('Message sent')
    } catch (error) {
      setToast(error instanceof Error ? error.message : 'Send failed')
    } finally {
      setSending(false)
    }
  }

  function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    setAttachments(Array.from(event.target.files || []))
  }

  async function moveToTrash() {
    if (!selectedUid) return
    try {
      await api(`/api/messages/${selectedUid}/move`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folder }),
      })
      setSelectedUid(null)
      setMessage(null)
      await loadMessages(page)
      setToast('Moved to Trash')
    } catch (error) {
      setToast(error instanceof Error ? error.message : 'Could not move message')
    }
  }

  if (checking) {
    return (
      <div className="loading-screen">
        <div className="brand-mark">M</div>
        <div className="spinner" />
      </div>
    )
  }

  if (!loggedIn) {
    return (
      <main className="login-page">
        <div className="login-card">
          <div className="login-brand">
            <div className="brand-mark">M</div>
            <div>
              <strong>MailManager</strong>
              <span>mailManager.aoiiiiyuki.work</span>
            </div>
          </div>
          <div className="login-heading">
            <h1>Welcome back</h1>
            <p>Sign in with your Aliyun mailbox account.</p>
          </div>
          <form onSubmit={handleLogin} className="login-form">
            <label>
              Email address
              <input
                type="email"
                value={accountEmail}
                onChange={(event) => setAccountEmail(event.target.value)}
                placeholder="you@example.com"
                autoComplete="username"
                required
              />
            </label>
            <label>
              Password
              <input
                type="password"
                value={loginPassword}
                onChange={(event) => setLoginPassword(event.target.value)}
                placeholder="Mailbox password"
                autoComplete="current-password"
                required
              />
            </label>
            {loginError && <div className="form-error">{loginError}</div>}
            <button className="primary-button" type="submit" disabled={loggingIn}>
              {loggingIn ? 'Connecting...' : 'Sign in'}
            </button>
          </form>
        </div>
      </main>
    )
  }

  return (
    <main className="mail-app">
      {menuOpen && <button className="menu-backdrop" aria-label="Close menu" onClick={() => setMenuOpen(false)} />}
      <aside className={`sidebar ${menuOpen ? 'open' : ''}`}>
        <div className="sidebar-header">
          <div className="brand">
            <div className="brand-mark">M</div>
            <strong>MailManager</strong>
          </div>
          <button className="icon-button mobile-only" onClick={() => setMenuOpen(false)} aria-label="Close menu">
            <X size={20} />
          </button>
        </div>
        <button className="compose-button" onClick={() => setComposeOpen(true)}>
          <PenLine size={18} />
          Compose
        </button>
        <nav className="folder-list">
          {folders.map((item) => (
            <button
              key={item.path}
              className={folder === item.path ? 'active' : ''}
              onClick={() => {
                setFolder(item.path)
                setMenuOpen(false)
              }}
            >
              {item.specialUse === '\\Sent' ? <Send size={18} /> :
                item.specialUse === '\\Trash' ? <Trash2 size={18} /> :
                item.specialUse === '\\Archive' ? <Archive size={18} /> :
                <Inbox size={18} />}
              <span>{item.name}</span>
            </button>
          ))}
        </nav>
        <div className="account-block">
          <div className="avatar">{accountEmail.slice(0, 1).toUpperCase()}</div>
          <div className="account-meta">
            <strong>{accountEmail}</strong>
            <span>Connected</span>
          </div>
          <button className="icon-button" onClick={handleLogout} aria-label="Sign out">
            <LogOut size={18} />
          </button>
        </div>
      </aside>

      <section className="mail-list-panel">
        <header className="mail-toolbar">
          <button className="icon-button mobile-only" onClick={() => setMenuOpen(true)} aria-label="Open menu">
            <Menu size={20} />
          </button>
          <h1>{selectedFolderName}</h1>
          <button className="icon-button" onClick={() => loadMessages(page)} aria-label="Refresh">
            <RefreshCw size={18} className={loadingMessages ? 'spin' : ''} />
          </button>
        </header>
        <div className="message-list">
          {loadingMessages && messages.length === 0 ? (
            <div className="empty-state"><div className="spinner" /></div>
          ) : messages.length === 0 ? (
            <div className="empty-state">
              <Inbox size={32} />
              <strong>No messages</strong>
              <span>This folder is empty.</span>
            </div>
          ) : messages.map((item) => (
            <button
              key={item.uid}
              className={`message-row ${item.unread ? 'unread' : ''} ${selectedUid === item.uid ? 'selected' : ''}`}
              onClick={() => openMessage(item.uid)}
            >
              <div className="sender-avatar">{formatSender(item.from).slice(0, 1).toUpperCase()}</div>
              <div className="message-row-content">
                <div className="message-row-line">
                  <strong>{formatSender(item.from)}</strong>
                  <time>{formatDate(item.date)}</time>
                </div>
                <div className="subject-line">
                  <span>{item.subject || '(No subject)'}</span>
                  {item.hasAttachments && <Paperclip size={14} />}
                </div>
                <p>{item.preview}</p>
              </div>
            </button>
          ))}
        </div>
        {messages.length > 0 && (
          <footer className="pagination">
            <span>{total} messages</span>
            <div>
              <button className="icon-button" disabled={page <= 1} onClick={() => loadMessages(page - 1)} aria-label="Previous page">
                <ChevronLeft size={18} />
              </button>
              <span>{page} / {totalPages}</span>
              <button className="icon-button" disabled={page >= totalPages} onClick={() => loadMessages(page + 1)} aria-label="Next page">
                <ChevronRight size={18} />
              </button>
            </div>
          </footer>
        )}
      </section>

      <section className={`message-panel ${selectedUid ? 'visible' : ''}`}>
        {selectedUid && (
          <header className="message-toolbar">
            <button className="icon-button mobile-only" onClick={() => { setSelectedUid(null); setMessage(null) }} aria-label="Back to messages">
              <ChevronLeft size={20} />
            </button>
            <button className="icon-button" onClick={moveToTrash} aria-label="Move to trash">
              <Trash2 size={18} />
            </button>
            <button className="icon-button" aria-label="More actions">
              <MoreHorizontal size={18} />
            </button>
          </header>
        )}
        {loadingMessage ? (
          <div className="empty-state"><div className="spinner" /></div>
        ) : message ? (
          <article className="message-detail">
            <h2>{message.subject || '(No subject)'}</h2>
            <div className="message-meta">
              <div className="sender-avatar large">{formatSender(message.from).slice(0, 1).toUpperCase()}</div>
              <div>
                <strong>{formatSender(message.from)}</strong>
                <span>
                  {message.from?.address}
                  {message.date ? ` · ${new Date(message.date).toLocaleString()}` : ''}
                </span>
              </div>
            </div>
            {message.attachments.length > 0 && (
              <div className="attachments">
                {message.attachments.map((attachment) => (
                  <a
                    key={attachment.index}
                    href={`/api/messages/${message.uid}/attachments/${attachment.index}/download?folder=${encodeURIComponent(folder)}`}
                    download
                  >
                    <Paperclip size={16} />
                    <span>
                      <strong>{attachment.filename}</strong>
                      <small>{formatBytes(attachment.size)}</small>
                    </span>
                  </a>
                ))}
              </div>
            )}
            {message.html ? (
              <iframe
                className="mail-html"
                title="Email content"
                sandbox="allow-same-origin allow-popups"
                srcDoc={message.html}
              />
            ) : (
              <pre className="mail-text">{message.text}</pre>
            )}
          </article>
        ) : (
          <div className="empty-detail">
            <div className="empty-detail-icon"><Inbox size={28} /></div>
            <strong>Select a message</strong>
            <span>Choose a message from the list to read it.</span>
          </div>
        )}
      </section>

      {composeOpen && (
        <div className="compose-overlay" role="dialog" aria-modal="true">
          <form className="compose-window" onSubmit={handleSend}>
            <header>
              <strong>New message</strong>
              <button type="button" className="icon-button" onClick={() => setComposeOpen(false)} aria-label="Close compose">
                <X size={18} />
              </button>
            </header>
            <label className="compose-field">
              <span>To</span>
              <input value={to} onChange={(event) => setTo(event.target.value)} placeholder="recipient@example.com" required />
            </label>
            <label className="compose-field">
              <span>Cc</span>
              <input value={cc} onChange={(event) => setCc(event.target.value)} placeholder="Optional" />
            </label>
            <label className="compose-field">
              <span>Bcc</span>
              <input value={bcc} onChange={(event) => setBcc(event.target.value)} placeholder="Optional" />
            </label>
            <label className="compose-field">
              <span>Subject</span>
              <input value={subject} onChange={(event) => setSubject(event.target.value)} placeholder="Subject" />
            </label>
            <textarea
              className="compose-body"
              value={body}
              onChange={(event) => setBody(event.target.value)}
              placeholder="Write your message..."
            />
            {attachments.length > 0 && (
              <div className="compose-files">
                {attachments.map((file) => (
                  <span key={`${file.name}-${file.size}`}>
                    <Paperclip size={14} />
                    {file.name}
                  </span>
                ))}
              </div>
            )}
            <footer>
              <label className="attach-button">
                <Paperclip size={18} />
                <input type="file" multiple onChange={handleFiles} />
              </label>
              <button className="send-button" type="submit" disabled={sending}>
                {sending ? 'Sending...' : 'Send'}
                <Send size={17} />
              </button>
            </footer>
          </form>
        </div>
      )}

      {toast && (
        <button className="toast" onClick={() => setToast('')}>{toast}</button>
      )}
    </main>
  )
}

export default App
