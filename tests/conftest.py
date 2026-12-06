import os
import sys
import tempfile

# folder de documente izolat pentru teste (trebuie setat ÎNAINTE de importul agent.generator)
os.environ["HONEY_DIR"] = tempfile.mkdtemp(prefix="honeyshare-test-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
