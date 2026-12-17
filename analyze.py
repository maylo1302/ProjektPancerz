#!/usr/bin/env python3
"""Asocjacje słów w aktualnościach tenisowych: Solr -> współwystępowanie -> graf HTML.

Miary (poziom dokumentu): support, confidence A->B, lift, NPMI, Jaccard.
Użycie:
  python analyze.py                       # dane z Solr
  python analyze.py --days 30 --lemmas    # ostatnie 30 dni, lematyzacja spaCy (pl_core_news_sm)
  python analyze.py --from-json docs.json # tryb offline (test)
"""
import argparse, csv, json, math, re, urllib.parse, urllib.request
from collections import Counter
from itertools import combinations
from pathlib import Path

SOLR_URL = "http://localhost:8983/solr/tenis"

STOP = set("""i w we z ze na do od po za o u a ale lub albo oraz że ze to ten ta te tej tym tego tych tą
jest są był była było byli były będzie będą być się nie tak jak już jeszcze też także tylko który która
które którzy którego której którym którą którymi przez dla przy pod nad przed między bez ich jego jej
ich nas was nam wam im mu go ją je tu tam gdy gdzie kiedy bo więc czy co kto jako ponad około mimo
może można musi miał miała mieli ma mają więcej mniej bardzo także wiec sobie swoje swój swoją
po raz razem teraz dziś wczoraj jutro rok roku lat lata roku polsatsport sport pl www http https
czytaj więcej zdjęcie foto fot""".split())

WORD = re.compile(r"[a-ząćęłńóśźż]{3,}", re.I)

def fetch_docs(days=None):
    docs, cursor = [], "*"
    while True:
        p = {"q": "*:*", "rows": 500, "sort": "id asc", "cursorMark": cursor,
             "fl": "id,title,description,content,published", "wt": "json"}
        if days: p["fq"] = f"published:[NOW-{days}DAYS TO *]"
        url = f"{SOLR_URL}/select?" + urllib.parse.urlencode(p)
        r = json.load(urllib.request.urlopen(url, timeout=60))
        docs += r["response"]["docs"]
        nxt = r["nextCursorMark"]
        if nxt == cursor: return docs
        cursor = nxt

def make_tokenizer(use_lemmas):
    if use_lemmas:
        try:
            import spacy
            nlp = spacy.load("pl_core_news_sm", disable=["parser", "ner"])
            def tok(text):
                return [t.lemma_.lower() for t in nlp(text)
                        if t.is_alpha and len(t.text) >= 3]
            return tok
        except Exception as e:
            print("Lematyzacja niedostępna (", e, ") – używam prostej tokenizacji.")
    return lambda text: [w.lower() for w in WORD.findall(text)]

def doc_terms(d, tok):
    one = lambda v: " ".join(v) if isinstance(v, list) else (v or "")
    text = " ".join([one(d.get("title")), one(d.get("title")),  # tytuł liczony podwójnie
                     one(d.get("description")), one(d.get("content"))])
    return {w for w in tok(text) if w not in STOP}              # zbiór => poziom dokumentu

def associations(term_sets, min_df=3, min_pair=3, max_df_ratio=0.5, top_edges=150):
    N = len(term_sets)
    df = Counter(w for s in term_sets for w in s)
    vocab = {w for w, c in df.items() if min_df <= c <= max_df_ratio * N}
    pair = Counter()
    for s in term_sets:
        for a, b in combinations(sorted(s & vocab), 2):
            pair[(a, b)] += 1
    edges = []
    for (a, b), c in pair.items():
        if c < min_pair: continue
        pa, pb, pab = df[a] / N, df[b] / N, c / N
        lift = pab / (pa * pb)
        npmi = math.log(pab / (pa * pb)) / -math.log(pab) if pab < 1 else 0
        edges.append({"source": a, "target": b, "count": c, "support": round(pab, 4),
                      "conf_ab": round(c / df[a], 3), "conf_ba": round(c / df[b], 3),
                      "lift": round(lift, 2), "npmi": round(npmi, 3),
                      "jaccard": round(c / (df[a] + df[b] - c), 3)})
    edges = [e for e in edges if e["npmi"] > 0]
    edges.sort(key=lambda e: (e["npmi"], e["count"]), reverse=True)
    edges = edges[:top_edges]
    used = {e[k] for e in edges for k in ("source", "target")}
    nodes = [{"id": w, "df": df[w]} for w in sorted(used)]
    return {"n_docs": N, "nodes": nodes, "edges": edges}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int); ap.add_argument("--lemmas", action="store_true")
    ap.add_argument("--from-json"); ap.add_argument("--out", default="out")
    ap.add_argument("--min-df", type=int, default=3); ap.add_argument("--min-pair", type=int, default=3)
    ap.add_argument("--top", type=int, default=150)
    a = ap.parse_args()
    docs = json.load(open(a.from_json, encoding="utf-8")) if a.from_json else fetch_docs(a.days)
    print(f"Dokumentów: {len(docs)}")
    tok = make_tokenizer(a.lemmas)
    res = associations([doc_terms(d, tok) for d in docs], a.min_df, a.min_pair, top_edges=a.top)
    out = Path(a.out); out.mkdir(exist_ok=True)
    (out / "associations.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    with open(out / "associations.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(res["edges"][0]) if res["edges"] else ["source"])
        w.writeheader(); w.writerows(res["edges"])
    tpl = (Path(__file__).parent / "template.html").read_text("utf-8")
    data = json.dumps(res, ensure_ascii=False).replace("</", "<\\/")
    (out / "asocjacje.html").write_text(tpl.replace("__DATA__", data), "utf-8")
    print(f"Węzłów: {len(res['nodes'])}, krawędzi: {len(res['edges'])} -> {out}/asocjacje.html")

if __name__ == "__main__":
    main()
