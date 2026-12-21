"""Vérifie que le code du Studio est valide avant/après chaque modification.

- proxy/*.py : compilation Python + import complet de l'application (détecte une dépendance manquante)
- proxy/static/index.html : syntaxe du JavaScript embarqué (via node --check)
"""
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors = []

# 1. Python : import réel de l'application, avec les dépendances de requirements.txt déjà installées
r = subprocess.run(
    [sys.executable, "-c", "import main; assert main.app is not None"],
    cwd=ROOT / "proxy", capture_output=True, text=True,
)
if r.returncode != 0:
    errors.append("Le serveur ne démarre pas (import de proxy/main.py) :\n" + r.stderr.strip()[-1500:])

# 2. JavaScript de l'interface
html = (ROOT / "proxy" / "static" / "index.html").read_text(encoding="utf-8")
scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
if not scripts:
    errors.append("Aucun script trouvé dans proxy/static/index.html")
for i, js in enumerate(scripts):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
    r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    if r.returncode != 0:
        errors.append(f"Erreur JavaScript dans index.html (script {i + 1}) :\n" + r.stderr.strip()[-1500:])

if errors:
    print("\n\n".join(errors))
    sys.exit(1)
print("Code OK : serveur importable, JavaScript valide.")
