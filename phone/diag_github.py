import json, os, urllib.request, urllib.error, time
p = os.path.expanduser("~/.render_agent.json")
cfg = json.load(open(p))
env_tok = os.environ.get("GH_TOKEN")
tok = env_tok or cfg.get("GH_TOKEN", "")
repo = os.environ.get("GH_REPO") or cfg.get("GH_REPO")
br = os.environ.get("BRANCH") or cfg.get("BRANCH", "main")
print("repo:", repo, "| cabang:", br)
print("GH_TOKEN dari environment:", "ADA" if env_tok else "tidak ada",
      "| sama dengan config:", (env_tok == cfg.get("GH_TOKEN")) if env_tok else "-")
def call(m, path, body=None):
    h = {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "User-Agent": "diag"}
    d = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request("https://api.github.com" + path, data=d, headers=h, method=m)
    try:
        with urllib.request.urlopen(r, timeout=30) as x:
            return x.status, json.loads(x.read() or b"{}")
    except urllib.error.HTTPError as e:
        try: msg = json.loads(e.read()).get("message", "")
        except Exception: msg = ""
        return e.code, {"message": msg}
c, j = call("GET", "/repos/%s" % repo); print("1 baca repo:", c, j.get("message", ""))
c, j = call("GET", "/repos/%s/actions/workflows/render.yml" % repo); print("2 workflow render.yml:", c, j.get("message", ""))
c, j = call("GET", "/repos/%s/branches/%s" % (repo, br)); print("3 cabang:", c, j.get("message", ""))
tag = "tes-izin-%d" % int(time.time())
c, j = call("POST", "/repos/%s/releases" % repo, {"tag_name": tag, "target_commitish": br, "name": tag, "prerelease": True})
print("4 buat release:", c, j.get("message", ""))
if c == 201:
    call("DELETE", "/repos/%s/releases/%d" % (repo, j["id"]))
    call("DELETE", "/repos/%s/git/refs/tags/%s" % (repo, tag))
    print("   (release tes sudah dihapus lagi)")
