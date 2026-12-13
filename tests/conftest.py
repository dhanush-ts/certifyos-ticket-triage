import os

# Unit tests stay fast and offline: never download/load the local injection classifier here.
# (Its behaviour is measured separately by `python eval.py --injection`.)
os.environ["NW_INJECTION_MODEL"] = "off"
