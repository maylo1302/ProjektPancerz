#!/usr/bin/env python3
"""Pobiera kanał RSS Tenis (polsatsport.pl) i automatycznie uzupełnia Apache Solr.
Tylko biblioteka standardowa. Idempotentne: id = sha1(guid), więc duplikaty są nadpisywane.

Użycie:
  python ingest.py                 # jednorazowo
  python ingest.py --interval 900  # w pętli co 15 min (automatyczne uzupełnianie)
"""
import argparse, hashlib, html, json, re, time, urllib.request, urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

RSS_URL  = "https://www.polsatsport.pl/rss/tenis.xml"   # <- zweryfikuj adres w serwisie
SOLR_URL = "http://localhost:8983/solr/tenis"
UA = {"User-Agent": "Mozilla/5.0 (tenis-assoc/1.0)"}

FIELDS = [("title", "text_general"), ("description", "text_general"),
          ("content", "text_general"), ("link", "string"), ("guid", "string"),
          ("category", "string"), ("published", "pdate"), ("fetched", "pdate")]

def http(url, data=None, ctype=None):
    h = dict(UA)
    if ctype: h["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()

def ensure_schema():
    """Dodaje pola przez Schema API (błąd 'already exists' ignorujemy)."""
    for name, typ in FIELDS:
        body = json.dumps({"add-field": {"name": name, "type": typ, "stored": True,
                                         "multiValued": name == "category"}}).encode()
        try:
            http(f"{SOLR_URL}/schema", body, "application/json")
        except urllib.error.HTTPError as e:
            if b"already exists" not in e.read():
                raise

TAG = re.compile(r"<[^>]+>")
def clean(t):
    return re.sub(r"\s+", " ", html.unescape(TAG.sub(" ", t or ""))).strip()

def parse_rss(xml_bytes):
    root = ET.fromstring(xml_bytes)
    ns = {"c": "http://purl.org/rss/1.0/modules/content/"}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for it in root.iter("item"):
        g = lambda tag: (it.findtext(tag) or "").strip()
        link, guid = g("link"), g("guid") or g("link")
        try:
            pub = parsedate_to_datetime(g("pubDate")).astimezone(timezone.utc)\
                  .strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pub = now
        desc = clean(g("description"))
        content = clean(it.findtext("c:encoded", namespaces=ns) or "")
        yield {"id": hashlib.sha1(guid.encode()).hexdigest(), "guid": guid, "link": link,
               "title": clean(g("title")), "description": desc,
               "content": content or desc, "published": pub, "fetched": now,
               "category": [c.text for c in it.findall("category") if c.text]}

def run_once():
    docs = list(parse_rss(http(RSS_URL)))
    if docs:
        http(f"{SOLR_URL}/update?commit=true", json.dumps(docs).encode(), "application/json")
    print(f"{datetime.now():%F %T}  zaindeksowano {len(docs)} wpisów")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=0, help="sekundy; 0 = jednorazowo")
    a = ap.parse_args()
    ensure_schema()
    while True:
        try: run_once()
        except Exception as e: print("Błąd:", e)
        if not a.interval: break
        time.sleep(a.interval)
