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

CATEGORIES_EVENEMENTS = """- fêtes nationales marocaines (Manifeste de l'Indépendance, Fête du Trône, Révolution du Roi et du Peuple, Fête de la Jeunesse, Marche Verte, Fête de l'Indépendance, etc.) ;
- fêtes religieuses (Aïd al-Fitr, Aïd al-Adha, Nouvel An hégirien, Aïd al-Mawlid, Ramadan) ; pour les dates lunaires, indique qu'elles sont estimées ;
- ne retiens que les temps forts que les grands groupes marocains (OCP, Maroc Telecom, Attijariwafa bank, Bank of Africa, CDG, ONCF, Marjane, Royal Air Maroc…) marquent réellement sur LinkedIn, en vérifiant ce qu'ils ont publié à la même date l'an dernier ; jamais Yennayer ;
- journées mondiales liées aux métiers de THAÏS (eau, énergie, environnement, sécurité et santé au travail, femmes, propreté, accessibilité, World FM Day) ;
- grands rendez-vous économiques, immobiliers, BTP, hôtellerie et FM au Maroc et en Afrique (salons, forums, Africa Investment Forum…) ;
- événements culturels majeurs au Maroc ;
- sport : au plus 2 événements, uniquement les plus marquants."""

MODES = {
    "standard": dict(
        semaines=8, focus="veille complète de la semaine",
        mission=f"""1. Repère ce que font bien sur LinkedIn et sur leurs sites les acteurs du Property & Facility Management (majors internationaux, acteurs Maroc et Afrique) : structures de posts, accroches, formats, types de visuels. Déduis-en des règles concrètes.
2. Liste les temps forts des 8 prochaines semaines utiles à THAÏS, en couvrant équitablement ces catégories :
{CATEGORIES_EVENEMENTS}
3. Relève 3 à 5 actualités récentes du secteur (Maroc et international).
4. Propose au plus 3 nouvelles sources utiles absentes de la liste."""),
    "annuel": dict(
        semaines=56, focus="calendrier éditorial des 12 prochains mois",
        mission=f"""Construis le calendrier éditorial des 12 prochains mois pour THAÏS. Couvre TOUTES ces catégories, au moins 25 événements au total, la date de chaque événement vérifiée par la recherche web :
{CATEGORIES_EVENEMENTS}
Pour chaque événement, propose un angle qui le relie de façon juste et sobre aux métiers ou aux valeurs de THAÏS. Laisse patterns et sujets vides si tu n'as rien de solide."""),
    "pratiques": dict(
        semaines=8, focus="analyse des pratiques LinkedIn du secteur",
        mission="""Analyse en profondeur les contenus LinkedIn et éditoriaux des acteurs du Property & Facility Management : ISS, Sodexo, CBRE, JLL, Engie, Atalian, Onet, Veolia, et les acteurs du Maroc et d'Afrique. Pour chaque bonne pratique repérée (accroche, structure, longueur, ton, usage des chiffres, appel à l'action, formats carrousel, témoignage, avant/après, chiffre-clé, marque employeur), formule une règle concrète et applicable par THAÏS. Jusqu'à 5 patterns de contenu. Propose aussi des sources."""),
    "visuels": dict(
        semaines=8, focus="analyse des visuels LinkedIn du secteur",
        mission="""Analyse les visuels publiés sur LinkedIn et sur les sites des acteurs du Property & Facility Management et des marques B2B réputées pour leur identité visuelle : cadrages photo, place de l'humain, traitement des couleurs, typographie des titres sur image, carrousels, infographies. Formule jusqu'à 3 patterns visuels concrets et applicables par THAÏS (charte : crimson #9B1B5A, Montserrat), et jusqu'à 5 patterns de contenu sur la relation texte/visuel."""),
    "concurrents": dict(
        semaines=8, focus="ce qui se fait d'original chez les concurrents", model="claude-opus-5-6",
        mission="""Cherche ce qui se fait d'ORIGINAL sur LinkedIn (et sur leurs sites quand LinkedIn n'est pas lisible) chez :
- les concurrents directs de THAÏS au Maroc et en Afrique francophone (sociétés de Facility Management, multiservices, maintenance multitechnique, property management, syndic : trouve-les par la recherche web) ;
- les acteurs comparables ailleurs (ISS, Sodexo, CBRE, JLL, Atalian, Onet, Engie, Veolia, Mitie, Cushman & Wakefield, etc.).
Ignore le banal (posts de vœux, annonces de contrat sans mise en scène). Retiens 6 à 10 exemples vraiment originaux par leur format (carrousel, vidéo courte, série récurrente, coulisses, témoignage, avant/après, quiz, données), leur visuel ou leur angle. Pour chacun : l'acteur, le format, ce qui le rend original, l'URL la plus précise possible (post, page ou article), si tu as pu vérifier (ouvre la page avec web_fetch ; LinkedIn est souvent illisible, cherche alors un article ou une page qui montre l'exemple) l'exemple toi-même sur la page (verifie: true) ou seulement par une source indirecte (false), et ce que THAÏS pourrait en reprendre concrètement.
Déduis-en jusqu'à 5 patterns de contenu et 3 patterns visuels applicables par THAÏS (charte crimson #9B1B5A, Montserrat). Laisse les événements vides."""),
}
MODE = os.environ.get("VEILLE_MODE", "standard")
if MODE not in MODES:
    raise SystemExit(f"Mode inconnu : {MODE} (choix : {', '.join(MODES)})")
CFG = MODES[MODE]
if CFG.get("model") and not os.environ.get("VEILLE_MODEL"):
    MODELS.insert(0, CFG["model"])

KNOWN_CONTENT = "\n".join("- " + p for p in bullets(section(sources_md, r"PATTERNS \("))) or "(aucun)"
USER = f"""Date du jour : {TODAY.isoformat()}. Type de veille : {CFG["focus"]}.

Sources de référence (à explorer en priorité, sans t'y limiter) : {", ".join(domains)}.

Patterns de contenu déjà connus (ne pas les répéter) :
{KNOWN_CONTENT}

Patterns visuels déjà connus :
{chr(10).join("- " + p for p in bullets(section(sources_md, "PATTERNS VISUELS"))) or "(aucun)"}

Événements déjà au calendrier (ne pas les répéter) :
{chr(10).join(l for l in (CALENDRIER.read_text(encoding="utf-8").splitlines() if CALENDRIER.exists() else []) if l.startswith("| 2")) or "(aucun)"}

Posts déjà publiés par THAÏS : {"; ".join(h.get("titre", "") for h in history[-20:]) or "(aucun)"}

Mission :
{CFG["mission"]}

Réponds avec cet objet JSON :
{{"resume":"3 à 5 phrases : ce qu'il faut retenir",
 "patterns_contenu":["règle applicable, max 5"],
 "patterns_visuels":["règle applicable sur les visuels, max 3"],
 "evenements":[{{"date":"AAAA-MM-JJ","evenement":"...","categorie":"nationale|religieuse|journée mondiale|économique|culturelle|sport","angle":"angle possible pour THAÏS","source":"URL"}}],
 "sujets":[{{"titre":"...","pourquoi":"intérêt pour un post THAÏS","source":"URL"}}],
 "sources_nouvelles":[{{"nom":"...","url":"...","usage":"..."}}],
 "exemples":[{{"acteur":"...","format":"...","original":"ce qui le rend original","url":"URL","verifie":true,"a_reprendre":"ce que THAÏS peut en reprendre"}}]}}"""


TOOLS = [{"type": "web_search_20260318", "name": "web_search", "max_uses": {"annuel": 25, "concurrents": 20}.get(MODE, 12)}]
if MODE == "concurrents":  # ouvrir les pages trouvées pour vérifier les exemples
    TOOLS.append({"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 10})


def call_claude():
    key = os.environ["ANTHROPIC_API_KEY"]
    last_err = None
    for model in MODELS:
        messages = [{"role": "user", "content": USER}]
        try:
            for _ in range(8):  # la recherche web peut demander plusieurs tours (stop_reason = pause_turn)
                body = json.dumps({
                    "model": model, "max_tokens": 16000 if MODE in ("annuel", "concurrents") else 8000, "system": SYSTEM, "messages": messages,
                    "tools": TOOLS,
                }).encode()
                req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
                    "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
                with urllib.request.urlopen(req, timeout=1500) as r:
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


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())[:30]


def write_calendar(events):
    """Fusionne les événements trouvés avec le calendrier existant (cumulatif, sans doublon, passés retirés)."""
    cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ").strip()
    rows = {}
    if CALENDRIER.exists():
        for l in CALENDRIER.read_text(encoding="utf-8").splitlines():
            parts = [p.strip() for p in l.split("|")]
            if len(parts) < 5 or not re.match(r"\d{4}-\d{2}-\d{2}", parts[1]):
                continue
            d = dt.date.fromisoformat(parts[1][:10])
            if d >= TODAY:
                rows[(parts[1][:10], _norm(parts[2]))] = l
    horizon = TODAY + dt.timedelta(weeks=CFG["semaines"])
    for e in events:
        try:
            d = dt.date.fromisoformat(str(e.get("date", ""))[:10])
        except ValueError:
            continue
        key = (d.isoformat(), _norm(e.get("evenement")))
        if not (TODAY <= d <= horizon) or key in rows:
            continue
        if any(k[0] == key[0] and (k[1][:12] in key[1] or key[1][:12] in k[1]) for k in rows):
            continue  # même date, intitulé proche : déjà présent
        cat = cell(e.get("categorie")) or "—"
        rows[key] = f"| {d.isoformat()} | {cell(e.get('evenement'))} | {cat} | {cell(e.get('angle'))} | {cell(e.get('source'))} |"
    lines = [rows[k] for k in sorted(rows)]
    CALENDRIER.write_text(
        "# Calendrier éditorial THAÏS\n\n"
        f"Enrichi automatiquement par la veille (dernière mise à jour : {TODAY.isoformat()}). "
        "Le Studio s'en sert pour les posts Actualités.\n"
        "Les dates des fêtes religieuses sont estimées et dépendent de l'observation du croissant lunaire.\n"
        "Ajoute librement tes propres lignes ; mets `[manuel]` dedans pour les repérer. Les événements passés sont retirés.\n\n"
        "| Date | Événement | Catégorie | Angle possible pour THAÏS | Source |\n|---|---|---|---|---|\n"
        + "\n".join(lines) + "\n",
        encoding="utf-8",
    )
    return len(lines)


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
    lines = [f"# Veille du {TODAY.strftime('%d/%m/%Y')} — {CFG['focus']}", "", res.get("resume", ""), ""]
    if res.get("patterns_contenu"):
        lines += ["## Nouveaux patterns de contenu", *[f"- {p}" for p in res["patterns_contenu"][:5]], ""]
    if res.get("patterns_visuels"):
        lines += ["## Nouveaux patterns visuels", *[f"- {p}" for p in res["patterns_visuels"][:3]], ""]
    if res.get("exemples"):
        lines += ["## Exemples originaux repérés", *[f"- **{e.get('acteur')}** ({e.get('format')}) : {e.get('original')} → à reprendre : {e.get('a_reprendre')} — {e.get('url')} {'(vérifié)' if e.get('verifie') else '(non vérifié directement)'}" for e in res["exemples"]], ""]
    if res.get("evenements"):
        lines += ["## Temps forts à venir", *[f"- {e.get('date')} — {e.get('evenement')} : {e.get('angle')} ({e.get('source')})" for e in res["evenements"]], ""]
    if res.get("sujets"):
        lines += ["## Actualités du secteur", *[f"- {s.get('titre')} — {s.get('pourquoi')} ({s.get('source')})" for s in res["sujets"]], ""]
    if res.get("sources_nouvelles"):
        lines += ["## Sources proposées (à valider dans sources.md)", *[f"- {s.get('nom')} : {s.get('url')} — {s.get('usage')}" for s in res["sources_nouvelles"]], ""]
    report = "\n".join(lines)
    rep = rep_dir / f"{TODAY.isoformat()}_{MODE}.md"
    if rep.exists():  # plusieurs veilles du même type le même jour : on garde chaque rapport
        rep = rep_dir / f"{TODAY.isoformat()}_{MODE}_{dt.datetime.now().strftime('%Hh%M')}.md"
    rep.write_text(report, encoding="utf-8")
    with open(ROOT / "veille_resume.md", "a", encoding="utf-8") as f:
        f.write(report + "\n\n---\n\n")
    print(report)
    print(f"\n{n_ev} événement(s) dans calendrier.md")


if __name__ == "__main__":
    main()
