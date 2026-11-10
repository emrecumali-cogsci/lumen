import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # perf_report
sys.path.insert(0, str(HERE))  # benchfixture
