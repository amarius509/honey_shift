"""HoneyShare agent - generator de documente-capcană (DOAR date fictive)."""
import hashlib
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HONEY_DIR = os.environ.get("HONEY_DIR", os.path.join(ROOT, "data", "honeyfiles"))
REGISTRY = os.path.join(HONEY_DIR, ".registry.json")

DOCS = [
    ("HS-001", "Employee_Salaries.csv", "HR",
     "name,role,salary_eur\nIon Exemplu,Developer,0000\nMaria Test,Analyst,0000\n"),
    ("HS-002", "Passwords_Backup.txt", "IT",
     "# FICTIV - document capcana\nserver: demo.invalid\nuser: demo\npass: NOT-A-REAL-PASSWORD\n"),
    ("HS-003", "Clients_Contacts.csv", "Sales",
     "client,email\nFirma Exemplu SRL,contact@exemplu.invalid\n"),
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def create_honeyfiles():
    os.makedirs(HONEY_DIR, exist_ok=True)
    registry = []
    for doc_id, name, dept, content in DOCS:
        path = os.path.join(HONEY_DIR, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        registry.append({"document_id": doc_id, "filename": name, "department": dept,
                         "path": path, "sha256": sha256_file(path)})
    with open(REGISTRY, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)
    return registry


def load_registry():
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


if __name__ == "__main__":
    for d in create_honeyfiles():
        print(d["document_id"], d["filename"], d["sha256"][:16] + "...")
