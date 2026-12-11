"""Read config/creators.yaml without a YAML dependency (one flow-mapping per line)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def creators(path=None):
    path = path or os.path.join(ROOT, "config", "creators.yaml")
    out = []
    for line in open(path, encoding="utf-8"):
        m = re.match(r"\s*-\s*\{(.*)\}\s*$", line)
        if not m:
            continue
        row = {}
        for part in m.group(1).split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                row[k.strip()] = v.strip()
        out.append(row)
    return out
