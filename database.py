"""SQLite persistence; credentials and session tokens are never stored in plaintext."""
import hashlib
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta

CATEGORIES = ("Electronics", "Accessories", "Documents", "Bags", "Keys", "Other")
SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, salt TEXT NOT NULL, hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
 id INTEGER PRIMARY KEY, owner_id INTEGER REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('lost','found')),
 title TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL, location TEXT NOT NULL,
 event_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS claims (
 id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL REFERENCES reports(id), user_id INTEGER NOT NULL REFERENCES users(id),
 proof TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(report_id,user_id)
);
CREATE INDEX IF NOT EXISTS reports_lookup ON reports(category,kind,status);
"""
class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status

def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def clean(data, key, min_len, max_len):
    value = data.get(key, "")
    if not isinstance(value, str) or not min_len <= len(value.strip()) <= max_len:
        raise Problem(f"{key.replace('_',' ').capitalize()} must have {min_len}–{max_len} characters.")
    return value.strip()

class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def register(self, data):
        name = clean(data, "username", 3, 24)
        if not re.fullmatch(r"[a-zA-Z0-9_]+", name):
            raise Problem("Username must contain only letters, numbers, or underscores.")
        password = data.get("password")
        if not isinstance(password, str) or not 10 <= len(password) <= 128:
            raise Problem("Password must have 10–128 characters.")
        salt = secrets.token_hex(16)
        digest = password_hash(password, salt)
        with self.connect() as db:
            try:
                cur = db.execute("INSERT INTO users(username,salt,hash) VALUES(?,?,?)", (name,salt,digest))
            except sqlite3.IntegrityError:
                raise Problem("Username already taken.", 409)
            return {"id":cur.lastrowid,"username":name}

    def login(self, data):
        name = clean(data,"username",3,24)
        password = data.get("password")
        if not isinstance(password,str) or not 10 <= len(password) <= 128:
            raise Problem("Invalid credentials.",401)
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE username=?",(name,)).fetchone()
            salt = row["salt"] if row else "00"*16
            digest = password_hash(password,salt)
            if not row or not secrets.compare_digest(digest,row["hash"]):
                raise Problem("Invalid credentials.",401)
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires <= datetime('now')")
            db.execute("INSERT INTO sessions VALUES(?,?,datetime('now','+24 hours'))",(token_hash(token),row["id"]))
        return {"id":row["id"],"username":row["username"]}, token

    def user(self, token):
        if not token or len(token)>128: return None
        with self.connect() as db:
            row = db.execute("SELECT users.id,username FROM users JOIN sessions ON users.id=sessions.user_id WHERE token_hash=? AND expires > datetime('now')",(token_hash(token),)).fetchone()
            return dict(row) if row else None

    def logout(self, token):
        if token:
            with self.connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(token),))

    def reports(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM reports ORDER BY id DESC")]

    def report(self, uid, data):
        kind,category = data.get("kind"),data.get("category")
        if kind not in ("lost","found") or category not in CATEGORIES:
            raise Problem("Choose a valid report type and category.")
        title = clean(data,"title",3,80)
        description = clean(data,"description",10,500)
        location = clean(data,"location",2,80)
        try:
            event_date = date.fromisoformat(str(data.get("event_date","")))
        except ValueError:
            raise Problem("Use a valid event date.")
        if event_date > date.today() or event_date < date.today()-timedelta(days=365):
            raise Problem("Event date must be within the past year.")
        with self.connect() as db:
            cur=db.execute("INSERT INTO reports(owner_id,kind,title,category,description,location,event_date) VALUES(?,?,?,?,?,?,?)",(uid,kind,title,category,description,location,event_date.isoformat()))
            return cur.lastrowid

    def claim(self, uid, report_id, data):
        proof = clean(data,"proof",10,500)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT * FROM reports WHERE id=?",(report_id,)).fetchone()
            if not r: raise Problem("Report not found.",404)
            if r["kind"]!="found" or r["status"]!="open": raise Problem("Only open found reports can be claimed.",409)
            if r["owner_id"] is None: raise Problem("Sample reports are not claimable.",409)
            if r["owner_id"]==uid: raise Problem("You cannot claim your own report.",403)
            try:
                cur=db.execute("INSERT INTO claims(report_id,user_id,proof) VALUES(?,?,?)",(report_id,uid,proof))
            except sqlite3.IntegrityError:
                raise Problem("You already submitted a claim.",409)
            return cur.lastrowid

    def claims(self, uid):
        with self.connect() as db:
            return [dict(r) for r in db.execute("""SELECT c.*,r.title,r.owner_id,u.username
              FROM claims c JOIN reports r ON c.report_id=r.id JOIN users u ON c.user_id=u.id
              WHERE r.owner_id=? OR c.user_id=? ORDER BY c.id DESC""",(uid,uid))]

    def decide(self, uid, claim_id, decision):
        if decision not in ("approved","rejected"): raise Problem("Invalid decision.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            c=db.execute("SELECT c.*,r.owner_id,r.status AS report_status FROM claims c JOIN reports r ON c.report_id=r.id WHERE c.id=?",(claim_id,)).fetchone()
            if not c: raise Problem("Claim not found.",404)
            if c["owner_id"]!=uid: raise Problem("Only the report owner may decide.",403)
            if c["status"]!="pending" or c["report_status"]!="open": raise Problem("Claim is no longer pending.",409)
            db.execute("UPDATE claims SET status=? WHERE id=?",(decision,claim_id))
            if decision=="approved":
                db.execute("UPDATE reports SET status='resolved' WHERE id=?",(c["report_id"],))
                db.execute("UPDATE claims SET status='rejected' WHERE report_id=? AND status='pending'",(c["report_id"],))

    def close(self,uid,report_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT owner_id,status FROM reports WHERE id=?",(report_id,)).fetchone()
            if not r: raise Problem("Report not found.",404)
            if r["owner_id"]!=uid: raise Problem("Only the report owner may close it.",403)
            if r["status"]!="open": raise Problem("Report is already resolved.",409)
            db.execute("UPDATE reports SET status='resolved' WHERE id=?",(report_id,))
            db.execute("UPDATE claims SET status='rejected' WHERE report_id=? AND status='pending'",(report_id,))

    def seed(self):
        with self.connect() as db:
            if db.execute("SELECT 1 FROM reports LIMIT 1").fetchone(): return
            rows=[
              ("lost","Black wireless earbuds","Electronics","Black case, small scratch on the lid.","Central library",3),
              ("found","Wireless black earbuds","Electronics","Black charging case found beside the reading desk.","Central library",2),
              ("lost","Blue canvas backpack","Bags","Blue bag with silver zip and front pocket.","Engineering block",5),
              ("found","Silver key ring","Keys","Three silver keys attached to a green tag.","Main cafeteria",1),
              ("found","Brown leather wallet","Accessories","Brown folding wallet, no cash details published.","Sports complex",2),
              ("lost","Student identity card","Documents","Student card in a transparent holder.","Main cafeteria",4)]
            db.executemany("INSERT INTO reports(kind,title,category,description,location,event_date) VALUES(?,?,?,?,?,?)",
              [(*r[:-1],(date.today()-timedelta(days=r[-1])).isoformat()) for r in rows])
