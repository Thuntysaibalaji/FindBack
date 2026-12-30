import json
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPCookieProcessor
from database import Store, Problem
from matcher import rank, similarity
from server import make_server

def report(kind="lost", title="Black wireless earbuds", category="Electronics", days=1):
    return {"kind":kind,"category":category,"title":title,"description":"Black case with small scratch on lid", "location":"Central library","event_date":(date.today()-timedelta(days=days)).isoformat()}

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/"test.db")
        self.a=self.store.register({"username":"alice","password":"unique-test-password-a"})["id"]
        self.b=self.store.register({"username":"bob","password":"unique-test-password-b"})["id"]
    def tearDown(self): self.tmp.cleanup()

    def test_duplicate_username_and_session_revocation(self):
        with self.assertRaises(Problem): self.store.register({"username":"ALICE","password":"other-password"})
        user,t=self.store.login({"username":"alice","password":"unique-test-password-a"})
        self.assertEqual(user["id"],self.a)
        self.assertEqual(self.store.user(t),user)
        with self.store.connect() as db:
            self.assertNotEqual(db.execute("SELECT token_hash FROM sessions").fetchone()[0],t)
            self.assertNotEqual(db.execute("SELECT hash FROM users WHERE id=?",(self.a,)).fetchone()[0],"unique-test-password-a")
        self.store.logout(t)
        self.assertIsNone(self.store.user(t))
        with self.assertRaises(Problem):self.store.login({"username":"alice","password":"wrong-password"})

    def test_match_order_and_exclusions(self):
        lid=self.store.report(self.a,report(days=3))
        target=self.store.report(self.b,report("found",days=1))
        weaker=self.store.report(self.b,{**report("found",title="White speaker",days=1),"description":"A portable white speaker","location":"Sports complex"})
        self.store.report(self.b,report("found",category="Bags",days=1))
        self.store.report(self.b,report("found",days=5))
        self.store.report(self.b,report("lost",days=1))
        items=self.store.reports();source=next(x for x in items if x["id"]==lid)
        matches=rank(source,items)
        self.assertEqual([x["item"]["id"] for x in matches],[target,weaker])
        self.assertGreater(matches[0]["score"],matches[1]["score"])
        self.assertIn("Within 3 days",matches[0]["reasons"])

    def test_claim_authority_and_resolution(self):
        found=self.store.report(self.a,report("found"))
        third=self.store.register({"username":"charlie","password":"unique-test-password-c"})["id"]
        claim=self.store.claim(self.b,found,{"proof":"I have a receipt and the case has a mark inside."})
        other=self.store.claim(third,found,{"proof":"I think these are my earbuds."})
        with self.assertRaises(Problem): self.store.claim(self.a,found,{"proof":"Trying to claim my own item."})
        with self.assertRaises(Problem): self.store.claim(self.b,found,{"proof":"This duplicate claim should fail."})
        with self.assertRaises(Problem): self.store.decide(self.b,claim,"approved")
        self.assertEqual(len(self.store.claims(third)),1)
        self.store.decide(self.a,claim,"approved")
        status={c["id"]:c["status"] for c in self.store.claims(self.a)}
        self.assertEqual(status,{other:"rejected",claim:"approved"})
        self.assertEqual(self.store.reports()[0]["status"],"resolved")
        self.assertNotIn("proof",self.store.reports()[0])

    def test_validation_and_close(self):
        with self.assertRaises(Problem):self.store.report(self.a,{**report(),"title":""})
        with self.assertRaises(Problem):self.store.report(self.a,{**report(),"event_date":"2099-01-01"})
        found=self.store.report(self.a,report("found"))
        self.store.claim(self.b,found,{"proof":"A description of the hidden identifying mark."})
        with self.assertRaises(Problem):self.store.close(self.b,found)
        self.store.close(self.a,found)
        self.assertEqual(self.store.claims(self.b)[0]["status"],"rejected")

    def test_seed_idempotent_and_read_only(self):
        self.store.seed();self.store.seed()
        self.assertEqual(len(self.store.reports()),6)
        r=next(r for r in self.store.reports() if r["kind"]=="found")
        with self.assertRaises(Problem):self.store.claim(self.a,r["id"],{"proof":"A claim for a sample found item."})

    def test_similarity_empty_and_case(self):
        self.assertEqual(similarity("",""),0)
        self.assertEqual(similarity("BLACK bag","black bag"),1)

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/"api.db")
        self.server=make_server("127.0.0.1",0,self.store)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.base=f"http://127.0.0.1:{self.server.server_port}"
        self.a=build_opener(HTTPCookieProcessor(CookieJar()))
        self.b=build_opener(HTTPCookieProcessor(CookieJar()))
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def req(self,client,path,data=None):
        request=Request(self.base+path,data=None if data is None else json.dumps(data).encode(),headers={"Content-Type":"application/json"})
        try:
            response=client.open(request,timeout=5)
        except HTTPError as error:
            response=error
        with response:
            return response.code,json.load(response)
    def test_full_api_workflow_and_privacy(self):
        self.assertEqual(self.req(self.a,"/api/reports",report())[0],401)
        for client,name in [(self.a,"alice"),(self.b,"bob")]:
            credentials={"username":name,"password":"unique-test-password"}
            self.assertEqual(self.req(client,"/api/register",credentials)[0],201)
            self.assertEqual(self.req(client,"/api/login",credentials)[0],200)
            self.assertEqual(self.req(client,"/api/session")[1]["user"]["username"],name)
        status,lost=self.req(self.a,"/api/reports",report(days=3))
        self.assertEqual(status,201)
        status,found=self.req(self.b,"/api/reports",report("found",days=1))
        self.assertEqual(status,201)
        matches=self.req(self.a,f"/api/reports/{lost['id']}/matches")[1]["matches"]
        self.assertEqual(matches[0]["item"]["id"],found["id"])
        status,claim=self.req(self.a,f"/api/reports/{found['id']}/claim",{"proof":"Hidden identifying detail in the case"})
        self.assertEqual(status,201)
        self.assertEqual(self.req(self.a,f"/api/claims/{claim['id']}/decision",{"decision":"approved"})[0],403)
        self.assertEqual(self.req(self.b,f"/api/claims/{claim['id']}/decision",{"decision":"approved"})[0],200)
        reports=self.req(self.a,"/api/reports")[1]["reports"]
        self.assertEqual(reports[0]["status"],"resolved")
        self.assertNotIn("proof",reports[0])
        guest=build_opener()
        self.assertEqual(self.req(guest,"/api/claims")[0],401)
        self.assertEqual(self.req(self.a,"/api/logout",{})[0],200)
        self.assertIsNone(self.req(self.a,"/api/session")[1]["user"])

    def test_static_and_invalid_json(self):
        with self.a.open(self.base+"/",timeout=5) as r:
            self.assertEqual(r.status,200)
            self.assertIn(b"FindBack",r.read())
            self.assertEqual(r.headers["X-Content-Type-Options"],"nosniff")
        self.assertEqual(self.req(self.a,"/api/login",[])[0],400)
        with self.assertRaises(HTTPError) as error:self.a.open(self.base+"/../../database.py",timeout=5)
        self.assertEqual(error.exception.code,404)

if __name__=="__main__": unittest.main()
