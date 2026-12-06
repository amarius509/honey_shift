import os
import sys

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
sys.path.insert(0, BACKEND)  # backend se pornește din folderul backend/ (import "generators", "risk_explain")
