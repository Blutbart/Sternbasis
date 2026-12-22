"""Verweise auflösen, Cluster bestimmen und die Landkarte (graph.json) bauen."""
import json
import posixpath
import re
import unicodedata
from dataclasses import dataclass, field

from .config import VaultConfig

_OTHER_FILE = re.compile(r"\.(?!md$)[a-z][a-z0-9]{1,9}$", re.I)   # eingebunden, aber keine Seite: bild.png, plan.canvas


@dataclass
class Resolution:
    edges: list = field(default_factory=list)
    broken: list = field(default_factory=list)
    ambiguous: list = field(default_factory=list)


def _key(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a.split("/") if a else [], b.split("/") if b else []):
        if x != y:
            break
        n += 1
    return n


class LinkIndex:
    """Löst Verweisziele zu Kennungen von Seiten und Anhang-Pfaden auf (gleiche Regeln wie der Indexer)."""

    def __init__(self, note_ids=(), assets=()):
        self._by_base: dict = {}
        for nid in note_ids:
            self._by_base.setdefault(_key(posixpath.basename(nid)), []).append(nid)
        self._asset_by_key: dict = {}
        self._asset_by_base: dict = {}
        for a in assets:
            self._asset_by_key[_key(a)] = a
            self._asset_by_base.setdefault(_key(posixpath.basename(a)), []).append(a)

    @staticmethod
    def _nearest(source_id: str, cands: list) -> str:
        src_dir = posixpath.dirname(source_id)
        return sorted(cands, key=lambda c: (-_common_prefix(src_dir, posixpath.dirname(c)), c))[0]

    @staticmethod
    def _own_wiki(source_id: str, cands: list) -> list:
        """Nur die Seiten im Wiki des eigenen Brains, sonst alle: Jedes Brain hat einen Index, und ein Original in raw/
        heißt oft wie seine Quellenseite. Beides ist keine Frage."""
        best, own = -1, cands
        for c in cands:
            brain, wiki, _ = f"/{c}".partition("/wiki/")
            if not wiki or not f"/{source_id}".startswith(brain + "/"):
                continue
            if len(brain) > best:
                best, own = len(brain), []
            if len(brain) == best:
                own.append(c)
        return own

    def resolve_note(self, source_id: str, target: str):
        if target.lower().endswith(".md"):
            target = target[:-3]
        tkey = _key(target).strip("/")
        if not tkey:
            return None, []
        base = tkey.rsplit("/", 1)[-1]
        cands = self._by_base.get(base, [])
        if "/" in tkey:
            cands = [c for c in cands if _key(c) == tkey or _key(c).endswith("/" + tkey)]
        cands = self._own_wiki(source_id, sorted(set(cands)))
        if not cands:
            return None, []
        if len(cands) == 1:
            return cands[0], cands
        return self._nearest(source_id, cands), cands

    def resolve_asset(self, source_id: str, target: str):
        t = unicodedata.normalize("NFC", target).strip()
        if not t:
            return None
        if "/" in t.strip("/"):
            rel = posixpath.normpath(posixpath.join(posixpath.dirname(source_id), t))
            if not rel.startswith("../") and rel != ".." and _key(rel) in self._asset_by_key:
                return self._asset_by_key[_key(rel)]
            root = posixpath.normpath(t.lstrip("/"))
            if _key(root) in self._asset_by_key:
                return self._asset_by_key[_key(root)]
            tail = _key(root.lstrip("./").replace("../", ""))
            cands = [a for a in self._asset_by_base.get(_key(posixpath.basename(t)), [])
                     if _key(a).endswith("/" + tail) or _key(a) == tail]
        else:
            cands = self._asset_by_base.get(_key(t), [])
        if not cands:
            return None
        return self._nearest(source_id, sorted(set(cands)))


def resolve_links(notes: list) -> Resolution:
    index = LinkIndex([n.id for n in notes])
    edges, broken, ambiguous = set(), set(), {}
    for n in notes:
        embedded = [e for e in n.embeds if not index.resolve_asset(n.id, e)]   # auch eine Seite lässt sich einbinden
        for target in [link.target for link in n.links] + embedded:
            chosen, cands = index.resolve_note(n.id, target)
            if chosen is None:
                if _key(target[:-3] if target.lower().endswith(".md") else target).strip("/") and not (
                        target in embedded and _OTHER_FILE.search(target)):
                    broken.add((n.id, target))
                continue
            if len(cands) > 1:
                ambiguous[(n.id, target)] = {
                    "source": n.id, "target": target, "chosen": chosen, "candidates": cands,
                }
            if chosen != n.id:
                edges.add((n.id, chosen))
    return Resolution(
        edges=sorted(edges),
        broken=sorted(broken),
        ambiguous=[ambiguous[k] for k in sorted(ambiguous)],
    )


def _parent(c: str) -> str:
    return c.rsplit("/", 1)[0] if "/" in c else ""


def cluster_map(notes: list, vault: VaultConfig) -> dict:
    """Kennung der Seite -> Cluster-id. Ordner bis cluster_depth, zu kleine Cluster gehen im Oberordner auf."""
    if vault.cluster_mode == "tag":
        return {n.id: (sorted(n.tags, key=str.casefold)[0] if n.tags else "") for n in notes}
    depth = max(int(vault.cluster_depth), 1)
    result = {}
    for n in notes:
        d = posixpath.dirname(n.path)
        result[n.id] = "/".join(d.split("/")[:depth]) if d else ""
    min_size = int(vault.cluster_min_size)
    while True:
        counts: dict = {}
        for c in result.values():
            counts[c] = counts.get(c, 0) + 1
        small = [c for c in counts if c and counts[c] < min_size]
        if not small:
            return result
        # tiefste zuerst, dann alphabetisch; ein Schritt pro Runde, dann neu zählen
        victim = sorted(small, key=lambda c: (-c.count("/"), c))[0]
        target = _parent(victim)
        for k, c in result.items():
            if c == victim:
                result[k] = target


def cluster_labels(cluster_ids, vault_name: str) -> dict:
    ids = sorted(set(cluster_ids))
    level = {c: 1 for c in ids if c}
    def label(c):
        parts = c.split("/")
        return " / ".join(parts[-level[c]:])
    while True:
        seen: dict = {}
        if "" in ids:
            seen[vault_name.casefold()] = [""]
        for c in level:
            seen.setdefault(label(c).casefold(), []).append(c)
        grow = [c for group in seen.values() if len(group) > 1 for c in group
                if c and level[c] < len(c.split("/"))]
        if not grow:
            break
        for c in grow:
            level[c] += 1
    out = {c: label(c) for c in level}
    if "" in ids:
        out[""] = vault_name
    return out


def build_graph(vault: VaultConfig, notes: list, res: Resolution) -> dict:
    indeg: dict = {}
    outdeg: dict = {}
    for s, t in res.edges:
        outdeg[s] = outdeg.get(s, 0) + 1
        indeg[t] = indeg.get(t, 0) + 1
    counts: dict = {}
    nodes = []
    cmap = cluster_map(notes, vault)
    for n in sorted(notes, key=lambda x: x.id):
        c = cmap[n.id]
        counts[c] = counts.get(c, 0) + 1
        nodes.append({
            "id": n.id, "title": n.title, "cluster": c, "size": n.size, "words": n.words,
            "tags": list(n.tags), "in": indeg.get(n.id, 0), "out": outdeg.get(n.id, 0),
        })
    labels = cluster_labels(counts, vault.name)
    clusters = [{"id": c, "label": labels[c], "count": counts[c]} for c in sorted(counts)]
    return {
        "version": 1,
        "vault": {"id": vault.id, "name": vault.name},
        "stats": {
            "notes": len(nodes), "edges": len(res.edges), "broken": len(res.broken),
            "ambiguous": len(res.ambiguous), "clusters": len(clusters),
        },
        "clusters": clusters,
        "nodes": nodes,
        "edges": [list(e) for e in res.edges],
        "broken": [list(b) for b in res.broken],
        "ambiguous": res.ambiguous,
    }


def dump_json(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
