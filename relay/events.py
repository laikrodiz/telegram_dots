"""Small persistent callback outbox, containing opaque keys only."""
import time

MAX_ATTEMPTS=8

def install(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS event_outbox(
      id TEXT PRIMARY KEY, created INTEGER NOT NULL, due INTEGER NOT NULL,
      attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'pending')""")

def enqueue(conn,key,now=None):
    t=int(time.time()) if now is None else now
    conn.execute('INSERT OR IGNORE INTO event_outbox(id,created,due) VALUES(?,?,?)',(key,t,t))

def dispatch(conn,deliver,now=None):
    t=int(time.time()) if now is None else now
    conn.execute("DELETE FROM event_outbox WHERE created<?",(t-86400,))
    conn.execute("UPDATE event_outbox SET state='failed' WHERE state='pending' AND (created<=? OR attempts>=?)",(t-3600,MAX_ATTEMPTS))
    row=conn.execute("SELECT id, created, attempts FROM event_outbox WHERE state='pending' AND due<=? ORDER BY due LIMIT 1",(t,)).fetchone()
    if not row:
        conn.commit();return None
    key,created,attempts=row
    attempts+=1
    conn.execute('UPDATE event_outbox SET attempts=?,due=? WHERE id=?',(attempts,t+min(300,2**attempts),key))
    conn.commit()
    try:
        deliver(key,created)
        status='sent'
    except Exception as exc:
        status='failed' if attempts>=MAX_ATTEMPTS or getattr(exc,'status',0) in (410,413) else 'pending'
    conn.execute('UPDATE event_outbox SET state=? WHERE id=?',(status,key))
    conn.commit()
    return status
