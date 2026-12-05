import sys
from pathlib import Path

# Module liegen eine Ebene ueber tests/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
