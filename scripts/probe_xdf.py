import json
import sys

import numpy as np
import pyxdf

path = sys.argv[1]
streams, header = pyxdf.load_xdf(path)

print("=== FILE HEADER ===")
print(json.dumps(header, indent=2, default=str))

for s in streams:
    info = s["info"]
    print("\n=== STREAM ===")
    for key in sorted(info):
        if key == "desc":
            continue
        print(f"  {key}: {info[key]}")
    print("  --- desc ---")
    print(json.dumps(info.get("desc"), indent=2, default=str)[:6000])
    ts = np.asarray(s["time_series"])
    print("  time_series:", ts.shape, ts.dtype)
    print("  footer:", json.dumps(s.get("footer"), default=str)[:1000])
    print("  clock_times:", np.shape(s.get("clock_times")))
