"""The Assets page: tiles, and the filters it keeps in its address. The same pattern as board.py: repeated names widen
(tag=red&tag=blue), different names narrow. A tile is one file, or one animation: the frames that share a name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

from kpstudio.assets import GROUPS, SOURCES, Asset
from kpstudio.board import Choice, Values
from kpstudio.sprites import FRAME_RE

SPRITE_WIDTH = 64                     # px; anything wider is a scene
MANY = ("type", "category", "character", "short", "series", "use", "motion", "size", "source", "tag", "added", "format")
TITLES = {"type": "Type", "category": "Category", "character": "Character", "short": "Used by short", "series": "Used by series", "use": "Use",
          "motion": "Motion", "size": "Size", "source": "Source", "tag": "Tag", "added": "Added", "format": "Format"}
LABELS = {
    "category": {"none": "No category yet"},
    "use": {"none": "No use found"},
    "motion": {"animated": "Animated", "still": "Still"},
    "size": {"sprite": f"Sprite, {SPRITE_WIDTH} px wide or less", "scene": "Scene, wider"},
    "source": {"drawn": "Drawn", "generated": "Generated", "cs125": "CS125", "other": "Other", "raw": "Raw original", "reference": "Reference", "none": "Not recorded"},
    "added": {"week": "This week", "month": "This month"},
    "format": {"bad": "Doesn't fit the format"},
}
QUICK = (("format", "bad"), ("use", "none"), ("motion", "animated"), ("added", "week"), ("source", "none"))


@dataclass(frozen=True)
class Tile:
    frames: tuple[Asset, ...]

    @property
    def first(self) -> Asset:
        return self.frames[0]

    @property
    def name(self) -> str:
        """hero_run for its frames, else the file's name."""
        return FRAME_RE.sub(r"\1", Path(self.first.name).stem) if len(self.frames) > 1 else self.first.name

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1 or self.first.name.lower().endswith(".gif")

    @property
    def character(self) -> str:
        return self.first.character

    @property
    def category(self) -> str:
        """The props folder it is in, or none; "" for anything else."""
        return (self.first.folder.split("/")[0] or "none") if self.first.group == "props" else ""

    def _all(self, name: str) -> Values:
        return tuple(dict.fromkeys(v for f in self.frames for v in getattr(f, name)))

    @property
    def named(self) -> Values:
        return self._all("named")

    @property
    def maybe(self) -> Values:
        return tuple(w for w in self._all("maybe") if w not in self.named)

    @property
    def use(self) -> Values:
        return self.named + self.maybe

    @property
    def series(self) -> Values:
        return tuple(dict.fromkeys(who.split("/")[0] for who in self.use if "/" in who))

    @property
    def tags(self) -> Values:
        return self._all("tags")

    @property
    def problems(self) -> Values:
        return self._all("problems")

    @property
    def source(self) -> str:
        return next((f.source for f in self.frames if f.source), "")

    @property
    def credit(self) -> str:
        return next((f.credit for f in self.frames if f.credit), "")

    @property
    def added(self) -> date | None:
        return max((f.added for f in self.frames if f.added), default=None)

    @property
    def words(self) -> str:
        return " ".join((*(f.path for f in self.frames), *self.tags, self.credit)).lower()


def tiles(every: list[Asset]) -> list[Tile]:
    """In the order they come; an animation stands where its first frame is."""
    groups: dict[str, list[tuple[int, Asset]]] = {}
    for a in every:
        m = FRAME_RE.match(Path(a.name).stem) if a.kind == "image" and a.name.lower().endswith(".png") else None
        key = f"{Path(a.path).parent.as_posix()}/{m.group(1)}#" if m else a.path
        groups.setdefault(key, []).append((int(m.group(2)) if m else 0, a))
    return [Tile(tuple(a for _, a in sorted(some, key=lambda x: x[0]))) for some in groups.values()]


@dataclass(frozen=True)
class Filters:
    q: str = ""
    type: Values = ()
    category: Values = ()
    character: Values = ()
    short: Values = ()
    series: Values = ()
    use: Values = ()
    motion: Values = ()
    size: Values = ()
    source: Values = ()
    tag: Values = ()
    added: Values = ()
    format: Values = ()

    @classmethod
    def from_query(cls, query: str) -> Filters:
        """Names nobody knows are left out. group= and used= are what the page's links said before."""
        given: dict[str, dict[str, None]] = {}
        q = ""
        for name, value in parse_qsl(query):
            if name == "q":
                q = value.strip()
                continue
            if name == "used":
                name = "use" if value == "none" else "short"
            name = "type" if name == "group" else name
            if name in MANY:
                given.setdefault(name, {})[value] = None
        return cls(q=q, **{k: tuple(v) for k, v in given.items()})

    def to_query(self) -> str:
        return urlencode([*((name, v) for name in MANY for v in self.values(name)), *([("q", self.q)] if self.q else [])])

    def values(self, name: str) -> Values:
        return ((self.q,) if self.q else ()) if name == "q" else getattr(self, name)

    def toggle(self, name: str, value: str) -> Filters:
        if name == "q":
            return replace(self, q="" if self.q == value else value)
        now = self.values(name)
        return replace(self, **{name: tuple(v for v in now if v != value) if value in now else (*now, value)})

    @property
    def active(self) -> list[tuple[str, str]]:
        return [(name, v) for name in ("q", *MANY) for v in self.values(name)]


def since(preset: str, today: date) -> date | None:
    return {"week": today - timedelta(days=today.weekday()), "month": today.replace(day=1)}.get(preset)


def matches(t: Tile, f: Filters, today: date) -> bool:
    def one(name: str, test: Callable[[str], bool]) -> bool:
        return not f.values(name) or any(map(test, f.values(name)))

    a = t.first
    # reference material shows only when it is asked for: there is more of it than of everything else
    asked = "reference" in f.type or "reference" in f.source
    return ((a.group != "reference" or asked)
            and all(word in t.words for word in f.q.lower().split())
            and one("type", lambda v: a.group == v)
            and one("category", lambda v: t.category == v)
            and one("character", lambda v: t.character == v)
            and one("short", lambda v: v in t.use)
            and one("series", lambda v: v in t.series)
            and one("use", lambda v: v == "none" and not t.use)
            and one("motion", lambda v: a.kind == "image" and v == ("animated" if t.animated else "still"))
            and one("size", lambda v: a.kind == "image" and v == ("sprite" if a.size[0] <= SPRITE_WIDTH else "scene"))
            and one("source", lambda v: (t.source or "none") == v)
            and one("tag", lambda v: v in t.tags)
            and one("added", lambda v: (start := since(v, today)) is not None and t.added is not None and t.added >= start)
            and one("format", lambda v: v == "bad" and bool(t.problems)))


def apply(every: list[Tile], f: Filters, today: date) -> list[Tile]:
    return [t for t in every if matches(t, f, today)]


def address(f: Filters) -> str:
    query = f.to_query()
    return f"/assets?{query}" if query else "/assets"


def label(name: str, value: str) -> str:
    if name == "q":
        return f"“{value}”"
    if name == "short":
        return value.split("/")[-1]
    return LABELS.get(name, {}).get(value) or value.replace("_", " ").capitalize()


def quick(every: list[Tile], f: Filters, today: date) -> list[Choice]:
    """The chips that are on, and those a click would still find something with."""
    out = []
    for name, value in QUICK:
        on = value in f.values(name)
        other = f.toggle(name, value)
        if (count := len(apply(every, f if on else other, today))) or on:
            text = "Source not recorded" if name == "source" else f"Added {label(name, value).lower()}" if name == "added" else label(name, value)
            out.append(Choice(name, value, text, on, address(other), count))
    return out


def active(f: Filters) -> list[Choice]:
    return [Choice(name, v, label(name, v) if name != "added" else f"Added {label(name, v).lower()}", True, address(f.toggle(name, v))) for name, v in f.active]


def groups(every: list[Tile], f: Filters, categories: Iterable[str]) -> list[tuple[str, list[Choice]]]:
    """The checkbox groups of the drawer. A value that is on always has a box."""
    listed = {"type": [g for g in GROUPS if any(t.first.group == g for t in every)],
              "category": [*dict.fromkeys((*categories, *sorted({t.category for t in every} - {"", "none"}))), "none"],
              "character": sorted({t.character for t in every} - {""}),
              "short": sorted({who for t in every for who in t.use}), "series": sorted({s for t in every for s in t.series}),
              "source": [s for s in (*SOURCES, "raw", "reference", "none") if any((t.source or "none") == s for t in every)],
              "tag": sorted({tag for t in every for tag in t.tags})}
    out = []
    for name in MANY:
        now = f.values(name)
        boxes = [Choice(name, v, label(name, v), v in now, "") for v in dict.fromkeys((*listed.get(name, LABELS.get(name, {})), *now))]
        if boxes:
            out.append((TITLES[name], boxes))
    return out
