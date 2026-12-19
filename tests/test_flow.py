"""Tests for slite_docs.py and the Stop hook, with a fake local Slite. Run: python3 tests/test_flow.py"""
import json,os,re,subprocess,sys,threading,tempfile,shutil
from http.server import *
P=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); SCR=P+"/templates/.github/scripts/slite_docs.py"; HK=P+"/hooks/check-docs.py"
DB={}; CH={}; RENAME=False
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def out(s,c,d):
        b=json.dumps(d).encode(); s.send_response(c); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def body(s): return json.loads(s.rfile.read(int(s.headers["Content-Length"])))
    def do_GET(s):
        if s.headers.get("Authorization")=="Bearer wrong": return s.out(401,{})
        i=s.path.split("/notes/")[1].split("?")[0]
        if i.endswith("/children"): return s.out(200,{"notes":[{"id":k,"title":v} for k,v in CH.items()]})
        s.out(200,{"id":i,"content":DB[i]}) if i in DB else s.out(403,{})
    def do_PUT(s):
        i=s.path.split("/notes/")[1].split("?")[0]; d=s.body()
        if i not in DB: return s.out(403,{})
        DB[i]=re.sub(r"(/api/files/\w+)/[^)\s]*",r"\1/undefined",d["markdown"]) if RENAME else d["markdown"]; s.out(200,{})
    def do_POST(s):
        d=s.body(); i="real"+str(len(CH))+"xx"; CH[i]=d["title"]; DB[i]=d["markdown"]; s.out(200,{"id":i})
class Srv(HTTPServer):
    def server_bind(s):
        import socketserver; socketserver.TCPServer.server_bind(s); s.server_name="x"; s.server_port=s.server_address[1]
h=Srv(("127.0.0.1",0),H); threading.Thread(target=h.serve_forever,daemon=True).start()
ENV=dict(os.environ,SLITE_API_BASE=f"http://127.0.0.1:{h.server_port}/v1",SLITE_API_KEY="fake",PYTHONDONTWRITEBYTECODE="1")
T=tempfile.mkdtemp(); n=0; bad=0
def sh(c,**k):
    r=subprocess.run(c,shell=True,capture_output=True,text=True,env=k.get("env",ENV)); return r
def g(c):
    r=sh("git "+c); assert r.returncode==0,(c,r.stderr+r.stdout); return r.stdout.strip()
def S(a,**k): r=sh(f"python3 {SCR} {a}",**k); return r.returncode,r.stdout+r.stderr
def hook(): return sh(f"echo '{{}}' | python3 {HK}").stdout
def w(p,t): os.makedirs(os.path.dirname(p) or ".",exist_ok=True); open(p,"w").write(t)
def pg(i,t): w(f"docs/slite/pages/{i}.md",t)
def rd(i): return open(f"docs/slite/pages/{i}.md").read().strip()
def ok(name,c,info=""):
    global bad
    print(("PASS " if c else "FAIL ")+name+("" if c else "\n   "+str(info)));  bad+=not c
MAPD={"channel":{"id":"channel1"},"code":["src/"],"pages":[{"id":"pageAAA","title":"A","paths":["src/a/"]},{"id":"pageBBB","title":"B","paths":["src/b/","src/a/x.txt"]},{"id":"pageCCC","title":"C","paths":["src/c.txt"]}]}
def new(m=None):
    global n; n+=1; d=f"{T}/{n}"; os.makedirs(d); os.chdir(d); sh("git init -q --bare -b main o.git; git init -q -b main r"); os.chdir("r")
    g("config user.name t"); g("config user.email t@example.invalid"); g("remote add origin ../o.git")
    DB.clear(); CH.clear()
    for x in "ABC": DB["page"+x*3]=f"{x} one\n{x} two"; pg("page"+x*3,f"{x} one\n{x} two\n")
    for f in ("a/x.txt","a/y.txt","b/z.txt","c.txt"): w("src/"+f,"1\n2\n3\n")
    w("docs/slite/knowledge-map.json",json.dumps(m or MAPD)); g("add ."); g("commit -qm init"); g("push -q origin main"); g("fetch -q")
def com(m="x"): g("add -A"); g(f"commit -qm '{m}'")
def merge(b,how="merge"):
    prh=g(f"rev-parse {b}"); g("checkout -q main")
    if how=="merge": g(f"merge -q --no-ff -m m {b}")
    elif how=="squash": g(f"merge --squash {b}"); g("commit -qm 'squashed (#1)'")
    else:
        g(f"checkout -q -b tmpreb {b}"); g("-c user.name=GitHub rebase -q --force-rebase main"); g("checkout -q main"); g("merge -q --ff-only tmpreb"); g("branch -D tmpreb")
    att=os.path.abspath("../att.md"); 
    if os.path.exists(att): os.unlink(att)
    r=S(f"publish --base auto --head HEAD --pr-head {prh}",env=dict(ENV,SLITE_ATTENTION_OUT=att,SLITE_NEW_PAGES_OUT=os.path.abspath("../new.json")))
    g("push -q origin main"); g("fetch -q"); return r[0],r[1],(open(att).read() if os.path.exists(att) else "")
A="pageAAA"
# --- case 8
new(); g("checkout -qb f"); pg(A,"A one\nA two first\n"); c,o=S("check "+A); ok("8 second run: check says no pull needed",c==0 and "only this branch" in o,o)
c,o=S("pull "+A); ok("8 pull keeps first edits",c==0 and rd(A)=="A one\nA two first",o)
# --- case 9
for how in("merge","squash","rebase"):
    new(); DB[A]="A one slite\nA two"; g("checkout -qb f"); c,o=S("check "+A); ok(f"9 {how}: check sees Slite edit",c==1,o)
    S("pull "+A); pg(A,"A one slite\nA two code\n"); c,o=S("check "+A); ok(f"9 {how}: recheck ok",c==0,o); com("code"); pg("pageBBB","B one\nB two code\n"); com("docs"); r=merge("f",how)
    ok(f"9 {how}: one PR publishes both",r[0]==0 and DB[A].strip()=="A one slite\nA two code" and "B two code" in DB["pageBBB"],r)
new(); g("checkout -qb f"); pg(A,"A one\nA two code\n"); DB[A]="A one slite\nA two"; c,o=S("pull "+A); ok("9 both edited: not overwritten",c==1 and rd(A)=="A one\nA two code" and "slite" in o,o)
com(); r=merge("f"); ok("9 uncombined never overwrites Slite",r[0]==1 and DB[A]=="A one slite\nA two" and "skipped" in r[2],r)
g("checkout -qb f2"); c,o=S("pull "+A); ok("9 after skip: lost approved line is shown","- A two code" in o,o); pg(A,"A one slite\nA two code\n"); com(); r=merge("f2"); ok("9 after skip: recovered in one PR",r[0]==0 and DB[A].strip()=="A one slite\nA two code",r)
new(); g("checkout -qb f"); pg(A,"A one\nA two code\n"); DB[A]="A one slite\nA two"; S("pull "+A); pg(A,"A one slite\nA two code\n"); c,o=S("combined "+A); ok("9 combined",c==0,o); com(); r=merge("f"); ok("9 combined publishes",r[0]==0 and "two code" in DB[A] and "slite" in DB[A],r)
new(); g("checkout -qb f"); DB[A]="A one slite\nA two"; S("pull "+A); pg(A,"A one slite\nA two code\n"); com(); DB[A]="later edit"; r=merge("f"); ok("9 edited again after pull: skipped",r[0]==1 and DB[A]=="later edit",r)
# stale record must not authorise
new(); DB[A]="S1"; g("checkout -qb f"); S("pull "+A); pg(A,"S1\ncode\n"); com(); merge("f"); DB[A]="S1"; g("checkout -qb f2"); pg(A,"S1\ncode\nmore\n"); com(); r=merge("f2"); ok("9 old record does not allow overwriting a later Slite edit",r[0]==1 and DB[A]=="S1",r)
# combined refused if edited again
new(); g("checkout -qb f"); pg(A,"mine\n"); DB[A]="s1"; S("pull "+A); DB[A]="s2"; c,o=S("combined "+A); ok("9 combined refuses if Slite moved",c==1,o)
# --- one bad page
new(); g("checkout -qb f"); [pg("page"+x*3,f"{x} new\n") for x in "ABC"]; com(); del DB["pageBBB"]; r=merge("f"); ok("403: other pages still published",r[0]==1 and DB[A].strip()=="A new" and DB["pageCCC"].strip()=="C new" and "pageBBB" in r[2],r)
# --- rebase/squash/merge ranges
for how in("merge","squash","rebase"):
    new(); g("checkout -qb f"); pg(A,"A new\n"); com("d1"); pg("pageBBB","B new\n"); com("d2"); g("checkout -q main"); pg("pageCCC","C new\n"); w("o","1"); com("other"); DB["pageCCC"]="C new"; g("push -q origin main"); r=merge("f",how); ok(f"range {how}: both commits published",r[0]==0 and "new" in DB[A] and "new" in DB["pageBBB"] and "pageCCC" not in r[1],r)
new(); g("checkout -qb f"); pg(A,"A new\n"); com("d1"); g("checkout -q main"); w("o","1"); com("other"); g("checkout -q f"); g("merge -q -m mm main"); pg("pageBBB","B new\n"); com("d2"); g("push -q origin main"); r=merge("f","rebase"); ok("range rebase with main merged in",r[0]==0 and "new" in DB[A] and "new" in DB["pageBBB"],r)
# --- revert, removed, rerun
new(); g("checkout -qb f"); pg(A,"A new\n"); com(); merge("f"); g("checkout -qb rv"); g("revert --no-edit -m 1 HEAD"); r=merge("rv"); ok("revert restores Slite",r[0]==0 and DB[A].strip()=="A one\nA two",r)
new(); g("checkout -qb f"); os.unlink("docs/slite/pages/pageCCC.md"); com(); r=merge("f"); ok("removed page: told to archive",r[0]==0 and "archive" in r[2] and "pageCCC" in DB,r)
new(); g("checkout -qb f"); pg(A,"A new\n"); com(); sv=dict(DB); DB.clear(); r=merge("f"); DB.update(sv); c,o=S("publish --base HEAD^1 --head HEAD"); ok("rerun after outage",r[0]==1 and c==0 and "new" in DB[A],(r,o))
# --- Slite renames the file in an image link on save (keeps the ID): still published, and a later PR is not skipped
IMG="![d](https://slite.com/api/files/abc123/pic.png)"
new(); RENAME=True; g("checkout -qb f"); pg(A,f"A one\n{IMG}\nA two\n"); com(); r=merge("f"); ok("image renamed by Slite: published",r[0]==0 and "published" in r[1] and "/undefined" in DB[A],r)
g("checkout -qb f2"); pg(A,f"A one\n{IMG}\nA two later\n"); com(); r=merge("f2"); ok("image renamed by Slite: next PR not skipped",r[0]==0 and "two later" in DB[A],r)
RENAME=False; new(); g("checkout -qb f"); pg(A,"A new\n"); com(); sv=H.do_PUT
def lossy(s):
    i=s.path.split("/notes/")[1].split("?")[0]; s.body(); DB[i]="something else"; s.out(200,{})
H.do_PUT=lossy; r=merge("f"); H.do_PUT=sv; ok("read-back differs: said plainly",r[0]==1 and "differs" in r[2] and "HTTP" not in r[2],r)
# --- new page
m=json.loads(json.dumps(MAPD)); new(); g("checkout -qb f"); m["pages"].append({"id":"new-hist","title":"Hist","paths":["src/h/"]}); w("docs/slite/knowledge-map.json",json.dumps(m)); pg("new-hist","hello\n"); com(); r=merge("f"); c,o=S("record-ids ../new.json"); ok("new page created, id recorded",r[0]==0 and c==0 and os.path.exists("docs/slite/pages/real0xx.md") and "real0xx" in open("docs/slite/knowledge-map.json").read(),(r,o))
# --- setup PR + catch up
new(); g("checkout -qb f"); DB["pageDDD"]="D one"; c,o=S("pull pageDDD"); ok("first download",c==0 and rd("pageDDD")=="D one",o); pg("pageDDD","D one\nD two\n"); com(); r=merge("f"); ok("setup and catch-up in one PR",r[0]==0 and "D two" in DB["pageDDD"],r)
# --- describe (pull request description)
new(); g("checkout -qb f"); DB["pageDDD"]="D one"; S("pull pageDDD"); pg(A,"A one\nA two new\n"); com(); c,o=S("describe --base main --head HEAD")
ok("describe: changed page shows its diff, a downloaded copy is only listed",c==0 and "+ A two new" in o and "- A two" in o and "- pageDDD" in o and "+ D one" not in o,o)
pg("pageBBB","".join(f"B line {i} with some more text\n" for i in range(6000))); com(); w("../b.md","Intro\n"); c,o=S("describe --base main --head HEAD --body ../b.md"); b=open("../b.md").read()
ok("describe: stays under GitHub's size limit",c==0 and len(b)<=60000 and b.startswith("Intro") and "+ A two new" in b and "Lines removed: 2, added: 6000" in b,(c,o,len(b)))
c,o=S("describe --base main --head HEAD --body ../b.md"); ok("describe: second run replaces the section",c==0 and open("../b.md").read()==b,o)
# --- main newer
new(); g("checkout -qb f"); pg(A,"A one\nA two f\n"); com(); g("checkout -qb g main"); pg(A,"A one g\nA two\n"); com(); merge("g"); g("checkout -q f"); c,o=S("check "+A); ok("10 check: main is newer",c==1 and "bring it into" in o,o)
# --- hook
new(); g("checkout -qb f"); ok("hook quiet with no change",not hook()); w("src/c.txt","2\n"); ok("hook asks","c.txt" in hook()); ok("hook asks once",not hook()); pg("pageCCC","C new\n"); ok("hook quiet after docs",not hook()); w("src/c.txt","3\n"); ok("hook asks again after later code change","c.txt" in hook()); ok("...once",not hook()); pg("pageCCC","C new2\n"); ok("quiet after second docs update",not hook())
new(); g("checkout -qb f"); w("src/a/y.txt","2\n"); pg(A,"A new\n"); hook(); w("src/a/new.txt","2\n"); ok("hook: new file added after docs update","new.txt" in hook())
new(); g("checkout -qb f"); w("src/a/x.txt","2\n"); pg(A,"A new\n"); o=hook(); ok("hook: second page not updated","pages: B" in o,o); S("progress unchanged pageBBB"); ok("hook: marked unchanged is enough",not hook())
new(); g("checkout -qb f"); g("mv src/c.txt src/moved.txt"); com(); o=hook(); ok("hook: moved file","src/c.txt -> pages: C" in o and "src/moved.txt is not covered" in o,o)
new(); g("checkout -qb f"); S("progress start pageAAA pageBBB"); S("progress done pageAAA"); o=hook(); ok("hook: unfinished update","not finished" in o and "still to do: B" in o and "to do: A" not in o,o); c,o=S("progress"); ok("progress shows",("left\tpageBBB" in o) and ("done\tpageAAA" in o),o); g("checkout -q main"); ok("progress is per branch",not hook())
new(); g("checkout -qb f"); DB["pageCCC"]="C slite"; w("src/c.txt","2\n"); S("pull pageCCC"); ok("hook: a pull is not an update","c.txt" in hook())
new({"channel":{"id":"channel1"},"code":["src/"],"pages":[]}); g("checkout -qb f"); w("src/n.txt","1"); ok("hook works before first page","n.txt" in hook())
new({"channel":{"id":None},"pages":[]}); w("src/n.txt","1"); ok("hook silent during setup",not hook())
m=json.loads(json.dumps(MAPD)); m["pages"].append({"id":"new-pay","title":"Pay","paths":["src/pay/"],"later":True}); new(m); g("checkout -qb f"); w("src/pay/p.txt","1"); ok("hook silent for later pages",not hook())
new(); g("checkout -qb f"); g("rm -q src/c.txt"); ok("hook: deleted code","c.txt" in hook())
# --- status, key, subfolder, worktree
new(m); w("src/c.txt","9\n"); g("rm -rqf src/b"); w("src/zz.txt","1"); com(); DB[A]="edited"; del DB["pageBBB"]; c,o=S("status"); ok("status",c==0 and "pageAAA\tchanged in Slite\t0" in o and "CANNOT READ" in o and "pageCCC\tmatches\t1" in o and "no longer exists: src/b/" in o and "src/zz.txt" in o and "new-pay\tplanned" in o,o)
e={k:v for k,v in ENV.items() if k!="SLITE_API_KEY"}; c,o=S("check "+A,env=e); ok("no key: plain message",c==1 and "ask your Slite admin" in o,o); w(".env","SLITE_API_KEY=fake\n"); g("worktree add -q ../wt"); os.chdir("../wt/src"); DB[A]="A one\nA two"; c,o=S("check "+A,env=e); ok("worktree + subfolder find key",c==0,o)
# --- 1.2.1: formatting-only lines are hidden
new(); pg(A,"| Key | What it does |\n| --- | --- |\n| 0 | Digit |\n\n1. one\n2. two\nA two  \n"); com(); g("push -q origin main"); g("fetch -q"); g("checkout -qb f"); pg(A,"|Key|What it does|\n|--|--|\n|0|Digit|\n|%|Percent|\n\n1. one\n1. two\nA two\nnew line\n")
c,o=S("diff "+A); ok("diff hides formatting-only lines",c==0 and "+ |%|Percent|" in o and "+ new line" in o and "1. two" not in o and "|Key|" not in o and "4 more changed lines" in o,o)
c,o=S("diff "+A+" --slite"); ok("diff against Slite","+ new line" in o and "- A one" in o,o)
pg("new-xyz","# Hello\nworld\n"); c,o=S("diff new-xyz"); ok("diff shows a new page in full","New page" in o and "world" in o,o)
com(); g("checkout -q main"); g("merge -q --no-ff -m m f"); c,o=S("describe --base HEAD^1 --head HEAD"); ok("PR description hides formatting-only lines","+ new line" in o and "|Key|" not in o and "New page" in o,o)
# --- 1.2.3: review shows what changes in Slite; the PR description says when Slite edits are included
new(); DB[A]="A one slite\nA two"; g("checkout -qb f"); S("pull "+A); pg(A,"A one slite\nA two code\n")
c,o=S("diff "+A+" --slite"); ok("review shows only what changes in Slite","What merging changes in Slite" in o and "+ A two code" in o and "A one slite" not in o,o)
com(); g("checkout -q main"); g("merge -q --no-ff -m m f"); c,o=S("describe --base HEAD^1 --head HEAD"); ok("PR description notes Slite edits","already in Slite" in o and "+ A one slite" in o,o)
new(); g("checkout -qb f"); pg(A,"A one\nA two code\n"); com(); g("checkout -q main"); g("merge -q --no-ff -m m f"); c,o=S("describe --base HEAD^1 --head HEAD"); ok("no note without Slite edits","already in Slite" not in o,o)
# --- 1.2.4: the PR description compares with Slite (case: page skipped, then republished)
new(); g("checkout -qb f"); pg(A,"A one\nA two red\n"); com(); g("checkout -q main"); g("merge -q --no-ff -m m f"); DB[A]="A one\nA two\ntest line"
g("checkout -qb g"); S("pull "+A); pg(A,"A one\nA two red\ntest line\n"); com(); g("checkout -q main"); g("merge -q --no-ff -m m g")
c,o=S("describe --base HEAD^1 --head HEAD"); ok("old description shows only the Slite line","+ test line" in o and "red" not in o,o)
c,o=S("describe --base HEAD^1 --head HEAD --slite"); ok("description shows what changes in Slite","+ A two red" in o and "- A two" in o and "test line" not in o and "What merging changes in Slite" in o,o)
e={k:v for k,v in ENV.items() if k!="SLITE_API_KEY"}; c,o=S("describe --base HEAD^1 --head HEAD --slite",env=e); ok("no key: falls back and says so",c==0 and "could not be read" in o and "+ test line" in o,o)
new(); g("checkout -qb f"); pg(A,"".join(f"A line {i} with some more text\n" for i in range(6000))); com(); w("../b.md","Intro\n"); c,o=S("describe --base main --head HEAD --slite --body ../b.md"); b=open("../b.md").read()
ok("describe --slite: stays under GitHub's size limit",c==0 and len(b)<=60000 and b.startswith("Intro") and "What merging changes in Slite" in b and "added: 6000" in b,(c,o,len(b)))
# --- 1.2.5: plain reasons for failures; hook does not ask twice
new(); g("checkout -qb f"); pg(A,"A new\n"); com(); g("checkout -q main"); g("merge -q --no-ff -m m f"); att=os.path.abspath("../att2.md")
c,o=S("publish --base HEAD^1 --head HEAD",env=dict(ENV,SLITE_API_KEY="wrong",SLITE_ATTENTION_OUT=att)); ok("wrong key: plain reason",c==1 and "the Slite key is wrong or expired (HTTP 401)" in open(att).read(),o)
del DB["pageBBB"]; c,o=S("status"); ok("status: plain reason for unreadable page","CANNOT READ: the page is not shared" in o,o)
new(); g("checkout -qb f"); w("src/c.txt","2\n"); ok("hook says not to ask twice","do not ask again" in hook())
# --- 1.2.7: tell other open pull requests that change the same page
new(); bindir=os.path.abspath("../bin"); os.makedirs(bindir); log=os.path.abspath("../gh.log")
w(bindir+"/gh",'#!/bin/sh\ncase "$*" in\n*"pulls?base=main"*) printf "13\\n14\\n15\\n";;\n*pulls/13/files*) echo docs/slite/pages/pageAAA.md;;\n*pulls/14/files*) printf "docs/slite/pages/pageAAA.md\\nsrc/x\\n";;\n*pulls/15/files*) echo docs/slite/pages/pageBBB.md;;\n*) echo "$@" >> '+log+';;\nesac\n'); os.chmod(bindir+"/gh",0o755)
w("docs/slite/knowledge-map.json",json.dumps({"pages":[{"id":"pageAAA","title":"UI page","paths":[]}]})); com("map")
g("checkout -qb f"); pg(A,"A changed\n"); com(); g("checkout -q main"); g("merge -q --no-ff -m m f")
c,o=S("notify --head HEAD --pr 13 --branch main",env=dict(ENV,PATH=bindir+":"+ENV["PATH"])); t=open(log).read() if os.path.exists(log) else ""
ok("notify: comments only on other PRs with the same page",c==0 and "issues/14/comments" in t and "issues/13/" not in t and "issues/15/" not in t and "UI page" in t and "update-docs" in t,(o,t))
os.chdir("/"); shutil.rmtree(T); print("\nFAILED:",bad)
sys.exit(1 if bad else 0)
