"""Core data types shared by finders, engine, renderers and the TUI."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

VERDICTS = ("dead", "stale", "shared", "review")
VERDICT_RANK = {v: i for i, v in enumerate(VERDICTS)}

# Group → ordered categories. Adding a category = add it here + register a finder.
GROUPS: dict[str, list[str]] = {
    "ios": [
        "runtimes",
        "sim-devices",
        "sim-data",
        "xctest-devices",
        "device-support",
        "derived-data",
        "derived-data-shared",
        "archives",
        "spm-cache",
        "spm-outdated",
        "doc-cache",
        "previews",
    ],
    "android": [
        "avd",
        "avd-snapshots",
        "system-images",
        "gradle-caches",
        "gradle-dists",
        "gradle-jdks",
        "gradle-build-cache",
    ],
    "worktrees": ["worktree-artifacts", "worktree-simulators", "orphan-derived-data"],
    "paseo": ["paseo-artifacts"],
    "general": ["npm", "docker", "homebrew", "mise", "jetbrains", "symbol-cache", "trash"],
}
CATEGORY_GROUP = {c: g for g, cs in GROUPS.items() for c in cs}


@dataclass
class Action:
    """What `clean` does for a finding.

    kind: "argv"   run a command (official CLI first: simctl, avdmanager, sdkmanager, mise)
          "remove" delete a user-owned path (moved to ~/.Trash instead with --trash)
          "print"  no safe actor available (root-owned, no CLI): print the command and stop
    in_trash: the path already sits in a Trash, so --trash leaves it where it is
    """

    kind: str
    argv: list[str] | None = None
    path: str | None = None
    dry_run_argv: list[str] | None = None
    extra_paths: list[str] | None = None
    in_trash: bool = False

    def describe(self) -> str:
        if self.kind == "remove":
            more = f" (+{len(self.extra_paths)} more)" if self.extra_paths else ""
            return f"delete {self.path}{more}"
        if self.kind == "print":
            import shlex

            return "manual: " + shlex.join(self.argv or [])
        return " ".join(self.argv or [])


@dataclass
class Unlock:
    """A command that lifts a finding's lock (shutting down a booted simulator), and the
    action and evidence the finding has once it ran."""

    argv: list[str]
    action: Action
    evidence: str


@dataclass
class Finding:
    category: str
    group: str
    label: str
    paths: list[str]
    evidence: str
    verdict: str
    size: int | None = None
    action: Action | None = None
    locked: str | None = None  # why there is no action; required whenever action is None
    last: datetime | None = None  # last use/modification the verdict was based on
    bucket: str | None = None  # sub-heading inside the category (sim devices: their runtime)
    extra: dict = field(default_factory=dict)
    unlock: Unlock | None = None  # the TUI offers to run it when the finding is marked

    def __post_init__(self):
        self.last = as_utc(self.last)
        if self.verdict not in VERDICTS:
            raise ValueError(f"bad verdict {self.verdict!r} for {self.label}")
        if self.action is None and not self.locked:
            raise ValueError(f"{self.label}: no action and no `locked` reason")
        if self.action is not None and self.locked:
            raise ValueError(f"{self.label}: has an action, `locked` must be empty")
        if self.category not in CATEGORY_GROUP:
            raise ValueError(f"unknown category {self.category!r}")
        if self.group != CATEGORY_GROUP[self.category]:
            raise ValueError(
                f"{self.category} belongs to {CATEGORY_GROUP[self.category]}, not {self.group}"
            )

    @property
    def key(self) -> str:
        return f"{self.category}:{self.label}"

    @property
    def display_label(self) -> str:
        """The label without a trailing ` · <bucket>` — redundant under the bucket heading."""
        tail = f" · {self.bucket}" if self.bucket else ""
        if tail and self.label.endswith(tail):
            return self.label[: -len(tail)]
        return self.label

    def to_json(self) -> dict:
        d = asdict(self)
        d["action"] = self.action.describe() if self.action else None
        d["action_kind"] = self.action.kind if self.action else None
        return d


def as_utc(dt) -> datetime | None:
    """Normalise a datetime / epoch / ISO string to an aware UTC datetime; None stays None."""
    if dt is None:
        return None
    if isinstance(dt, (int, float)):
        return datetime.fromtimestamp(dt, tz=UTC)
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


_BUCKET_VER = re.compile(r"^(.*?)\s*(\d+(?:\.\d+)*)$")


def bucket_key(bucket: str | None) -> tuple:
    """Order buckets: unbucketed last, else by platform then newest version first."""
    if bucket is None:
        return (1, "", ())
    m = _BUCKET_VER.match(bucket)
    if not m:
        return (0, bucket, ())
    name, ver = m.groups()
    return (0, name, tuple(-int(n) for n in ver.split(".")))


def sort_key(f: Finding):
    groups = list(GROUPS)
    return (
        groups.index(f.group),
        GROUPS[f.group].index(f.category),
        bucket_key(f.bucket),
        VERDICT_RANK[f.verdict],
        -(f.size or 0),
        f.label,
    )
