import os
import sys
from pathlib import Path

os.environ.setdefault("SOSUKE_NO_BACKGROUND", "1")  # tests never fetch jobs or call the model in the background
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
