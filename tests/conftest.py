import os
import sys
import tempfile

# folder de documente izolat pentru teste (trebuie setat ÎNAINTE de importul agent.generator)
os.environ["HONEY_DIR"] = tempfile.mkdtemp(prefix="honeyshare-test-")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# backend se pornește din folderul backend/ (import "generators", "user_history")
sys.path.insert(0, os.path.join(ROOT, "backend"))
