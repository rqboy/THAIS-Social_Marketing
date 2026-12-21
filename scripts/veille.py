"""Veille hebdomadaire de l'agent THAÏS.

Claude, avec la recherche web, explore les sources de sources.md et l'actualité, puis :
  - ajoute des patterns de contenu et de visuels dans sources.md (sections marquées « veille ») ;
  - réécrit les lignes automatiques de calendrier.md (temps forts des 8 prochaines semaines) ;
  - propose de nouvelles sources, marquées [à vérifier] ;
  - écrit un rapport daté dans data/veille/ et le résumé dans veille_resume.md (corps de l'email).

Usage : python scripts/veille.py            (appel réel, ANTHROPIC_API_KEY requis)
        python scripts/veille.py --fake F   (rejoue une réponse JSON enregistrée, pour tester)
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCES = ROOT / "sources.md"
CALENDRIER = ROOT / "calendrier.md"
HISTORIQUE = ROOT / "data" / "historique.json"
TODAY = dt.date.today()
TAG = f"(veille {TODAY.isoformat()})"
MODELS = [m for m in [os.environ.get("VEILLE_MODEL"), "claude-sonnet-5-5", "claude-sonnet-4-6"] if m]
MAX_AGENT_PATTERNS = 15   # patterns ajoutés par l'agent conservés par section (les tiens ne sont jamais supprimés)

# ------------------------------------------------------------------ lecture
def section(md, title):
    m = re.search(rf"^##\s+[^\n]*{title}[^\n]*\n(.*?)(?=^##\s|\Z)", md, re.M | re.S)
    return m.group(1) if m else ""


def bullets(text):
    return [l.strip()[2:].strip() for l in text.splitlines() if re.match(r"^[-*]\s+", l.strip()) and "(vide" not in l]


sources_md = SOURCES.read_text(encoding="utf-8")
history = json.loads(HISTORIQUE.read_text(encoding="utf-8")) if HISTORIQUE.exists() else []
domains = sorted({re.sub(r"^www\.", "", u.split("/")[2]) for u in re.findall(r"https?://[^\s|)]+", sources_md)})

# ------------------------------------------------------------------ appel Claude
SYSTEM = (
    "Tu es le responsable de la veille LinkedIn de THAÏS, groupe marocain de Property & Facility Management "
    "(Casablanca ; Maroc et Afrique francophone ; maintenance multitechnique, multiservices, gestion locative, syndic). "
    "Tu cherches ce qui rendra ses posts plus intéressants et plus crédibles. Tu vérifies chaque fait et chaque date par "
    "la recherche web, tu cites l'URL, et tu n'inventes rien : si une information n'est pas confirmée, tu l'omets. "
    "Ta réponse finale est UNIQUEMENT un objet JSON valide."
)

USER = f"""Date du jour : {TODAY.isoformat()}.

Sources de référence (à explorer en priorité, sans t'y limiter) : {", ".join(domains)}.

Patterns de contenu déjà connus (ne pas les répéter) :
{chr(10).join("- " + p for p in bullets(section(sources_md, "PATTERNS \\(")) ) or "(aucun)"}

Patterns visuels déjà connus :
{chr(10).join("- " + p for p in bullets(section(sources_md, "PATTERNS VISUELS"))) or "(aucun)"}

Posts déjà publiés par THAÏS : {"; ".join(h.get("titre", "") for h in history[-20:]) or "(aucun)"}

Mission :
1. Repère ce que font bien sur LinkedIn et sur leurs sites les acteurs du Facility/Property Management (majors internationaux, acteurs Maroc et Afrique) : structures de posts, accroches, formats (carrousel, chiffre-clé, témoignage terrain, avant/après), types de visuels. Déduis-en des règles concrètes et applicables.
2. Liste les temps forts des 8 prochaines semaines utiles à THAÏS : fêtes et journées nationales marocaines, matchs des Lions de l'Atlas, salons BTP/immobilier/FM au Maroc et en Afrique, journées mondiales (énergie, sécurité, environnement, santé au travail). Date exacte vérifiée obligatoire.
3. Relève 3 à 5 actualités récentes du secteur (Maroc et international) qui pourraient nourrir un post.
4. Propose au plus 3 nouvelles sources utiles absentes de la liste.

Réponds avec cet objet JSON :
{{"resume":"3 à 5 phrases : ce qu'il faut retenir cette semaine",
 "patterns_contenu":["règle applicable, max 5"],
 "patterns_visuels":["règle applicable sur les visuels, max 3"],
 "evenements":[{{"date":"AAAA-MM-JJ","evenement":"...","angle":"angle possible pour THAÏS","source":"URL"}}],
 "sujets":[{{"titre":"...","pourquoi":"intérêt pour un post THAÏS","source":"URL"}}],
 "sources_nouvelles":[{{"nom":"...","url":"...","usage":"..."}}]}}"""


def call_claude():
    key = os.environ["ANTHROPIC_API_KEY"]
    last_err = None
    for model in MODELS:
        messages = [{"role": "user", "content": USER}]
        try:
            for _ in range(4):  # la recherche web peut demander plusieurs tours (stop_reason = pause_turn)
                body = json.dumps({
                    "model": model, "max_tokens": 8000, "system": SYSTEM, "messages": messages,
                    "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 12}],
                }).encode()
                req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
                    "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
                with urllib.request.urlopen(req, timeout=600) as r:
                    data = json.load(r)
                if data.get("stop_reason") == "pause_turn":
                    messages = [messages[0], {"role": "assistant", "content": data["content"]}]
                    continue
                texts = [b["text"] for b in data["content"] if b.get("type") == "text"]
                print(f"Modèle utilisé : {model}")
                return parse_json("\n".join(texts))
        except urllib.error.HTTPError as e:
            last_err = f"{model} : HTTP {e.code} {e.read().decode()[:300]}"
            if e.code in (400, 404):  # modèle indisponible : on essaie le suivant
                continue
            raise SystemExit("Échec de l'appel à Claude — " + last_err)
    raise SystemExit("Aucun modèle disponible — " + str(last_err))


def parse_json(t):
    t = t.replace("```json", "").replace("```", "")
    return json.loads(t[t.index("{"): t.rindex("}") + 1])


# ------------------------------------------------------------------ écriture
def merge_patterns(md, title_regex, header, new_items):
    """Ajoute les nouveaux patterns marqués (veille …) ; garde les tiens intacts ; plafonne ceux de l'agent."""
    new_items = [p.strip().rstrip(".") for p in new_items if p and p.strip()][:5]
    m = re.search(rf"(^##\s+[^\n]*{title_regex}[^\n]*\n)(.*?)(?=^##\s|\Z)", md, re.M | re.S)
    if not m:  # section absente : on la crée avant ANTI-PATTERNS
        block = f"{header}\n\n" + "".join(f"- {p} {TAG}\n" for p in new_items) + "\n"
        i = md.find("## ANTI-PATTERNS")
        return md[:i] + block + md[i:] if i >= 0 else md + "\n" + block
    head, body = m.group(1), m.group(2)
    lines = body.splitlines()
    keep, agent = [], []
    for l in lines:
        if "(vide" in l:
            continue
        (agent if re.search(r"\(veille \d{4}-\d{2}-\d{2}\)", l) else keep).append(l)
    known = {re.sub(r"\s*\(veille [^)]*\)$", "", l[2:]).strip().lower() for l in keep + agent if l.startswith("- ")}
    agent += [f"- {p} {TAG}" for p in new_items if p.lower() not in known]
    agent = agent[-MAX_AGENT_PATTERNS:]
    while keep and not keep[-1].strip():
        keep.pop()
    if keep and not keep[-1].startswith("- "):  # ligne de texte ou citation : une ligne vide avant la liste
        keep.append("")
    new_body = "\n".join(keep + agent) + "\n\n"
    return md[: m.start()] + head + new_body + md[m.end():]


def merge_sources(md, items):
    items = [s for s in items if s.get("url", "").startswith("http") and s["url"] not in md][:3]
    if not items:
        return md
    header = "## SOURCES PROPOSÉES PAR L'AGENT (à valider)"
    rows = "".join(f"| {s.get('nom','')} | {s['url']} | {s.get('usage','')} | [à vérifier] {TAG} |\n" for s in items)
    if header not in md:
        md = md.rstrip() + f"\n\n{header}\n\n| Nom | URL | Usage | Statut |\n|---|---|---|---|\n"
    return md.rstrip() + "\n" + rows


def write_calendar(events):
    manual = []
    if CALENDRIER.exists():
        manual = [l for l in CALENDRIER.read_text(encoding="utf-8").splitlines() if l.startswith("|") and "[manuel]" in l]
    rows = []
    for e in events:
        try:
            d = dt.date.fromisoformat(str(e.get("date", ""))[:10])
        except ValueError:
            continue
        if TODAY <= d <= TODAY + dt.timedelta(weeks=10):
            cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ").strip()
            rows.append((d, f"| {d.isoformat()} | {cell(e.get('evenement'))} | {cell(e.get('angle'))} | {cell(e.get('source'))} |"))
    for l in manual:  # tes lignes passées sont retirées, les futures conservées
        try:
            d = dt.date.fromisoformat(l.split("|")[1].strip()[:10])
        except ValueError:
            d = TODAY
        if d >= TODAY:
            rows.append((d, l))
    rows.sort(key=lambda x: x[0])
    CALENDRIER.write_text(
        "# Calendrier éditorial THAÏS\n\n"
        f"Mis à jour automatiquement par la veille du lundi (dernière : {TODAY.isoformat()}). "
        "Le Studio s'en sert pour les posts Actualités.\n"
        "Pour ajouter un événement à toi, mets `[manuel]` dans sa ligne : il ne sera jamais effacé.\n\n"
        "| Date | Événement | Angle possible pour THAÏS | Source |\n|---|---|---|---|\n"
        + "\n".join(r for _, r in rows) + "\n",
        encoding="utf-8",
    )
    return len(rows)


def main():
    if "--fake" in sys.argv:
        res = json.loads(pathlib.Path(sys.argv[sys.argv.index("--fake") + 1]).read_text(encoding="utf-8"))
    else:
        res = call_claude()

    md = sources_md
    md = merge_patterns(md, r"PATTERNS \(", "## PATTERNS (injectés dans le prompt de génération)", res.get("patterns_contenu", []))
    md = merge_patterns(md, "PATTERNS VISUELS", "## PATTERNS VISUELS (injectés dans les prompts d'image)", res.get("patterns_visuels", []))
    md = merge_sources(md, res.get("sources_nouvelles", []))
    SOURCES.write_text(md, encoding="utf-8")
    n_ev = write_calendar(res.get("evenements", []))

    rep_dir = ROOT / "data" / "veille"
    rep_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# Veille du {TODAY.strftime('%d/%m/%Y')}", "", res.get("resume", ""), ""]
    if res.get("patterns_contenu"):
        lines += ["## Nouveaux patterns de contenu", *[f"- {p}" for p in res["patterns_contenu"][:5]], ""]
    if res.get("patterns_visuels"):
        lines += ["## Nouveaux patterns visuels", *[f"- {p}" for p in res["patterns_visuels"][:3]], ""]
    if res.get("evenements"):
        lines += ["## Temps forts à venir", *[f"- {e.get('date')} — {e.get('evenement')} : {e.get('angle')} ({e.get('source')})" for e in res["evenements"]], ""]
    if res.get("sujets"):
        lines += ["## Actualités du secteur", *[f"- {s.get('titre')} — {s.get('pourquoi')} ({s.get('source')})" for s in res["sujets"]], ""]
    if res.get("sources_nouvelles"):
        lines += ["## Sources proposées (à valider dans sources.md)", *[f"- {s.get('nom')} : {s.get('url')} — {s.get('usage')}" for s in res["sources_nouvelles"]], ""]
    report = "\n".join(lines)
    (rep_dir / f"{TODAY.isoformat()}.md").write_text(report, encoding="utf-8")
    (ROOT / "veille_resume.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"\n{n_ev} événement(s) dans calendrier.md")


if __name__ == "__main__":
    main()
