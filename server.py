"""FindBack: local, dependency-free HTTP API and static dashboard."""
import argparse
import json
import mimetypes
import os
import re
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from database import Store, Problem, CATEGORIES
from matcher import rank

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"/":"index.html","/app.js":"app.js","/style.css":"style.css"}

def make_server(host, port, store, secure_cookie=False):
    class Handler(BaseHTTPRequestHandler):
        def headers_for(self, status, content_type, length, cookie=None):
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(length))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.send_header("Cache-Control","no-store")
            if cookie: self.send_header("Set-Cookie",cookie)
            self.end_headers()

        def respond(self, status, body, cookie=None):
            raw=json.dumps(body).encode()
            self.headers_for(status,"application/json; charset=utf-8",len(raw),cookie)
            self.wfile.write(raw)

        def session_token(self):
            cookies=SimpleCookie()
            try: cookies.load(self.headers.get("Cookie",""))
            except Exception: return ""
            return cookies["session"].value if "session" in cookies else ""

        def json_body(self):
            if self.headers.get("Content-Type","").split(";")[0]!="application/json":
                raise Problem("Content-Type must be application/json.",415)
            try: length=int(self.headers.get("Content-Length","0"))
            except ValueError: raise Problem("Invalid length.")
            if not 0 < length <= 16384: raise Problem("Invalid or excessive request size.",413)
            try: data=json.loads(self.rfile.read(length))
            except (UnicodeError,ValueError): raise Problem("Invalid JSON.")
            if not isinstance(data,dict): raise Problem("Expected a JSON object.")
            return data

        def require_user(self):
            user=store.user(self.session_token())
            if not user: raise Problem("Sign in first.",401)
            return user

        def cookie(self,token,age):
            return f"session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"+("; Secure" if secure_cookie else "")

        def dispatch(self, method):
            path=urlsplit(self.path).path
            if method=="GET" and path in ASSETS:
                file=STATIC/ASSETS[path]; raw=file.read_bytes()
                self.headers_for(200,mimetypes.guess_type(file.name)[0]+"; charset=utf-8",len(raw))
                self.wfile.write(raw); return
            if method=="GET":
                if path=="/api/session": return self.respond(200,{"user":store.user(self.session_token())})
                if path=="/api/reports":
                    return self.respond(200,{"reports":store.reports(),"categories":CATEGORIES})
                if path=="/api/claims":
                    return self.respond(200,{"claims":store.claims(self.require_user()["id"])})
                m=re.fullmatch(r"/api/reports/(\d+)/matches",path)
                if m:
                    items=store.reports(); source=next((r for r in items if r["id"]==int(m[1])),None)
                    if not source: raise Problem("Report not found.",404)
                    return self.respond(200,{"matches":rank(source,items) if source["status"]=="open" else []})
            if method=="POST":
                data=self.json_body()
                if path=="/api/register": return self.respond(201,{"user":store.register(data)})
                if path=="/api/login":
                    user,token=store.login(data)
                    return self.respond(200,{"user":user},self.cookie(token,86400))
                if path=="/api/logout":
                    store.logout(self.session_token()); return self.respond(200,{},self.cookie("",0))
                uid=self.require_user()["id"]
                if path=="/api/reports": return self.respond(201,{"id":store.report(uid,data)})
                m=re.fullmatch(r"/api/reports/(\d+)/(claim|close)",path)
                if m:
                    if m[2]=="claim": return self.respond(201,{"id":store.claim(uid,int(m[1]),data)})
                    store.close(uid,int(m[1])); return self.respond(200,{})
                m=re.fullmatch(r"/api/claims/(\d+)/decision",path)
                if m:
                    store.decide(uid,int(m[1]),data.get("decision")); return self.respond(200,{})
            raise Problem("Not found.",404)

        def handle_method(self,method):
            try: self.dispatch(method)
            except Problem as exc: self.respond(exc.status,{"error":str(exc)})
            except Exception:
                self.log_error("Unexpected server error")
                self.respond(500,{"error":"Unexpected server error."})
        def do_GET(self): self.handle_method("GET")
        def do_POST(self): self.handle_method("POST")
    return ThreadingHTTPServer((host,port),Handler)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--db",default=os.getenv("FINDBACK_DB","findback.db"))
    parser.add_argument("--seed",action="store_true",help="Add clearly labeled sample data to an empty database")
    parser.add_argument("--secure-cookie",action="store_true",help="Enable only when served behind HTTPS")
    args=parser.parse_args()
    store=Store(args.db)
    if args.seed: store.seed()
    server=make_server(args.host,args.port,store,args.secure_cookie)
    print(f"FindBack: http://{args.host}:{args.port}",flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
