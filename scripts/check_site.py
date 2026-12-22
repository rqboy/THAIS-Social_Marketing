"""Vérifie que le Studio LinkedIn en ligne répond correctement.

Écrit le diagnostic sur la sortie standard et termine en erreur si un contrôle échoue.
Tolère le réveil de Render (offre gratuite : ~1 min de démarrage après inactivité).
"""
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("SITE_URL", "https://thais-social-marketing.onrender.com").rstrip("/")


def get(path, timeout=90):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "thais-agent-surveillance"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), time.time() - t0
    except Exception as e:  # réseau, délai dépassé
        return 0, f"{type(e).__name__}: {e}", time.time() - t0


# Réveil : jusqu'à 3 essais espacés
for attempt in range(3):
    code, body, dt = get("/health")
    if code == 200:
        break
    time.sleep(30)

results = []


def check(name, ok, detail):
    results.append((name, ok, detail))


check("Serveur en ligne (/health)", code == 200, f"HTTP {code} en {dt:.1f}s" + ("" if code == 200 else f" — {body[:200]}"))
if code == 200:
    try:
        tok = json.loads(body).get("github_token")
        check("GITHUB_TOKEN configuré sur Render", tok is True, "présent" if tok else "absent : la validation des posts échouera")
    except ValueError:
        check("Réponse /health lisible", False, body[:200])

code, body, dt = get("/")
check("Interface du Studio", code == 200 and "Studio LinkedIn" in body, f"HTTP {code} en {dt:.1f}s")

code, body, dt = get("/api/assets")
try:
    n = len(json.loads(body)) if code == 200 else 0
except ValueError:
    n = 0
check("Banque d'images", code == 200 and n > 0, f"{n} photos" if code == 200 else f"HTTP {code} — {body[:200]}")

code, body, dt = get("/api/history")
try:
    h = json.loads(body) if code == 200 else None
except ValueError:
    h = None
check("Historique des posts", isinstance(h, list), f"{len(h)} posts" if isinstance(h, list) else f"HTTP {code} — {body[:200]}")

code, body, dt = get("/api/text/sources.md")
check("Banque de sources (sources.md)", code == 200 and '"found":true' in body.replace(" ", ""), f"HTTP {code}")

code, body, dt = get("/api/claude-status")
try:
    cs = json.loads(body) if code == 200 else {}
except ValueError:
    cs = {}
check("Claude (clé et crédit Anthropic)", cs.get("ok") is True, cs.get("detail") or f"HTTP {code} — {body[:200]}")

failed = [r for r in results if not r[1]]
print(f"Surveillance de {BASE} — {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}\n")
for name, ok, detail in results:
    print(f"{'✅' if ok else '❌'} {name} : {detail}")
sys.exit(1 if failed else 0)
