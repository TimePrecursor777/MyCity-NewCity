"""Rebuild data/hamilton/nzta/tms_waikato_weekday_2023_24.csv from NZTA quarter-hourly TMS data.

Reads only the needed months out of the 1.7 GB zip using HTTP range requests.
Usage: python scripts/nzta_tms_extract.py 2023_05,2023_08,2024_03 data/hamilton/nzta/tms_waikato_weekday_2023_24.csv
"""
import io, urllib.request, zipfile, sys
class HttpFile(io.RawIOBase):
    def __init__(self, url):
        self.url=url; self.pos=0
        r=urllib.request.urlopen(urllib.request.Request(url, method="HEAD")); self.size=int(r.headers["Content-Length"]); self.url=r.url
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = off if whence==0 else self.pos+off if whence==1 else self.size+off; return self.pos
    def read(self, n=-1):
        if n<0: n=self.size-self.pos
        if n==0 or self.pos>=self.size: return b""
        end=min(self.pos+n,self.size)-1
        d=urllib.request.urlopen(urllib.request.Request(self.url, headers={"Range":f"bytes={self.pos}-{end}"}),timeout=300).read()
        self.pos+=len(d); return d
    def readinto(self,b):
        d=self.read(len(b)); b[:len(d)]=d; return len(d)
import io, sys, zipfile, csv, collections, datetime
URL = "https://www.arcgis.com/sharing/rest/content/items/39cdaa422dbd45c4b41e0e59b49e79e2/data"
months, out = sys.argv[1].split(","), sys.argv[2]
z = zipfile.ZipFile(io.BufferedReader(HttpFile(URL), buffer_size=8 << 20))
day = collections.defaultdict(float)     # (ref, dir, date) -> vehicles
hour = collections.defaultdict(lambda: [0.0] * 24)
desc = {}
for m in months:
    with z.open(f"tms_{m}.csv") as f:
        f.readline()
        for line in io.TextIOWrapper(f, encoding="utf-8-sig"):
            if "03 - Waikato" not in line:
                continue
            p = line.rstrip("\n").split(",")
            if len(p) < 9:
                continue
            t, ref, d = p[0], p[3], p[7]
            v = float(p[-1] or 0)
            date = t[:10]
            day[(ref, d, date)] += v
            hour[(ref, d, date)][int(t[11:13])] += v
            desc[ref] = ",".join(p[5:-3])
    print("done", m, len(day), flush=True)
# weekday (Tue-Thu) days with a plausible full record
agg = collections.defaultdict(list)
for (ref, d, date), tot in day.items():
    wd = datetime.date.fromisoformat(date).weekday()
    h = hour[(ref, d, date)]
    if wd in (1, 2, 3) and tot > 0 and sum(x > 0 for x in h) >= 20:
        agg[(ref, d)].append((tot, h[8], h[7]))
with open(out, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["site_reference", "flow_direction", "days", "weekday_daily", "am_8_9", "am_7_8", "description"])
    for (ref, d), xs in sorted(agg.items()):
        n = len(xs)
        w.writerow([ref, d, n, round(sum(x[0] for x in xs) / n, 1), round(sum(x[1] for x in xs) / n, 1),
                    round(sum(x[2] for x in xs) / n, 1), desc.get(ref, "")])
print("wrote", len(agg))
