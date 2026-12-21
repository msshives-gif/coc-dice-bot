import json, sys, collections
def load(p):
    d = {}
    for l in open(p, encoding="utf-8"):
        r = json.loads(l)
        d[(r.get("scenario"), r.get("step"))] = r
    return d
a, b = load(sys.argv[1]), load(sys.argv[2])
skip = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else set()
print("records", len(a), len(b), "only a", [k for k in a if k not in b][:5], "only b", [k for k in b if k not in a][:5])
tab = collections.Counter(); scen = collections.defaultdict(set); ex = {}
other = collections.Counter()
for k, x in a.items():
    y = b.get(k)
    if y is None: continue
    if x.get("step") != "state":
        for f in x:
            if f != "messages" and x.get(f) != y.get(f):
                other[f] += 1
        continue
    rx, ry = x.get("rows") or {}, y.get("rows") or {}
    for t in set(rx) | set(ry):
        if t in skip: continue
        if rx.get(t) != ry.get(t):
            tab[t] += 1; scen[t].add(k[0])
            if t not in ex:
                la, lb = rx.get(t) or [], ry.get(t) or []
                d = [(i, p, q) for i, (p, q) in enumerate(zip(la, lb)) if p != q][:1]
                ex[t] = (k[0], len(la), len(lb), d)
print("non-state field differences outside messages:", dict(other))
for t, n in tab.most_common():
    print(t, n, "scenarios", len(scen[t]))
    print("   ", json.dumps(ex[t], ensure_ascii=False)[:900])
