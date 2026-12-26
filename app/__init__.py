"""Set before anything loads numpy or scikit-learn: they would use every core, and two fits at once then
crawl for minutes and stall the computer (2026-12-25). Four threads fit the models in about 5 seconds."""
import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_name, "4")
