"""Puts your brand name where the code says MyBrand. Run once:  python scripts/setup_brand.py "Acme" """
import sys
from pathlib import Path

if len(sys.argv) != 2 or not sys.argv[1].strip() or any(c in sys.argv[1] for c in '"\'\\{}\n'):
    raise SystemExit('Usage: python scripts/setup_brand.py "Your Brand"  (no quotes, braces or backslashes)')
name = sys.argv[1].strip()
app = Path(__file__).resolve().parents[1] / "app"
changed = 0
for path in [*app.rglob("*.py"), *app.rglob("*.md"), app / ".env.example", app / ".env"]:
    if ".venv" in path.parts or not path.is_file():
        continue
    text = path.read_text("utf-8")
    # only the written name: identifiers that contain it (BrandCard, brand_ui) stay as they are
    if "MyBrand" in text:
        path.write_text(text.replace("MyBrand", name), "utf-8", newline="")
        changed += 1
print(f"{name}: {changed} files updated")
