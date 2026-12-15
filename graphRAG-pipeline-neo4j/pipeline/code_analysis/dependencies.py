"""Known vulnerabilities in the Python packages a project installs, looked up in OSV (https://osv.dev).

Only package names and versions leave the machine. Only exact versions can be checked: lock files
(uv.lock, poetry.lock, Pipfile.lock) and `name==version` lines. A version range is counted as unpinned."""
import json
import logging
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import requests

from .models import SEVERITY_ORDER, Finding, make_finding_id

logger = logging.getLogger(__name__)

RULE_ID = "vulnerable-dependency"
OSV_URL = "https://api.osv.dev/v1"
TIMEOUT = 30
BATCH = 500
MAX_ADVISORIES = 300

LOCK_FILES = ("uv.lock", "poetry.lock", "Pipfile.lock")
_REQUIREMENTS = re.compile(r"^requirements.*\.txt$|^.*requirements\.txt$", re.I)
_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(.*)$")
_PIN = re.compile(r"^===?\s*([A-Za-z0-9.!+_-]+)$")
_SEVERITY = {"CRITICAL": "critical", "HIGH": "high", "MODERATE": "medium", "MEDIUM": "medium", "LOW": "low"}


@dataclass(frozen=True)
class Dependency:
    name: str
    version: str
    file: str
    line: int


def is_manifest(path: Path) -> bool:
    return path.name in LOCK_FILES or path.name == "pyproject.toml" or bool(_REQUIREMENTS.match(path.name))


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _line_of(lines: List[str], needle: str) -> int:
    return next((number for number, line in enumerate(lines, 1) if needle in line), 1)


def _requirement(spec: str) -> Tuple[str, str]:
    """("django", "3.2.0") for an exact pin, ("django", "") for a range, ("", "") for anything else."""
    spec = spec.split("#", 1)[0].split(";", 1)[0].split(" --", 1)[0].strip().rstrip("\\").strip()
    match = _REQUIREMENT.match(spec)
    if not match or "://" in spec:
        return "", ""
    name, rest = match.groups()
    pin = _PIN.match(rest.strip())
    return _normalized(name), pin.group(1) if pin and "*" not in rest else ""


def parse_manifest(text: str, path: Path, name: str) -> Tuple[List[Dependency], int]:
    """The pinned dependencies of one manifest, and how many entries had no exact version."""
    lines = text.splitlines()
    pinned: List[Dependency] = []
    unpinned = 0

    def add(package: str, version: str, line: int) -> None:
        nonlocal unpinned
        if version:
            pinned.append(Dependency(_normalized(package), version, name, line))
        else:
            unpinned += 1

    if path.name in ("uv.lock", "poetry.lock"):
        for package in tomllib.loads(text).get("package", []):
            source = package.get("source", {})
            if "editable" in source or "virtual" in source or "version" not in package:
                continue
            add(package["name"], package["version"], _line_of(lines, f'name = "{package["name"]}"'))
    elif path.name == "Pipfile.lock":
        data = json.loads(text)
        for section in ("default", "develop"):
            for package, entry in data.get(section, {}).items():
                add(package, str(entry.get("version", "")).lstrip("="), _line_of(lines, f'"{package}"'))
    elif path.name == "pyproject.toml":
        # A lock file next to it lists the same packages with the versions really installed.
        if any((path.parent / lock).is_file() for lock in LOCK_FILES):
            return [], 0
        project = tomllib.loads(text).get("project", {})
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values()]
        for spec in (spec for group in groups for spec in group):
            package, version = _requirement(spec)
            if package:
                add(package, version, _line_of(lines, spec))
    else:
        for number, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith(("#", "-")):
                continue
            package, version = _requirement(line)
            if package:
                add(package, version, number)
    return pinned, unpinned


def _version_key(version: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _fixed_version(advisory: dict, dependency: Dependency) -> str:
    """The first release after the installed one that the advisory says is fixed."""
    fixed = [
        event["fixed"]
        for affected in advisory.get("affected", [])
        if _normalized(affected.get("package", {}).get("name", "")) == dependency.name
        for span in affected.get("ranges", []) if span.get("type") == "ECOSYSTEM"
        for event in span.get("events", []) if "fixed" in event
    ]
    later = [v for v in fixed if _version_key(v) > _version_key(dependency.version)]
    return min(later, key=_version_key, default="")


def _query(session, packages: List[Tuple[str, str]]) -> dict:
    """(name, version) -> advisory ids."""
    found = {}
    for start in range(0, len(packages), BATCH):
        batch = packages[start:start + BATCH]
        response = session.post(f"{OSV_URL}/querybatch", timeout=TIMEOUT, json={"queries": [
            {"package": {"name": name, "ecosystem": "PyPI"}, "version": version} for name, version in batch]})
        response.raise_for_status()
        for package, result in zip(batch, response.json().get("results", [])):
            ids = [vuln["id"] for vuln in result.get("vulns", [])]
            if ids:
                found[package] = ids
    return found


def check_dependencies(dependencies: List[Dependency], session=None) -> List[Finding]:
    """One finding per vulnerable package and file, listing its advisories. Raises when OSV cannot be read."""
    session = session or requests.Session()
    found = _query(session, sorted({(d.name, d.version) for d in dependencies}))
    advisories: dict = {}
    for ids in found.values():
        for advisory_id in ids:
            if advisory_id not in advisories and len(advisories) < MAX_ADVISORIES:
                response = session.get(f"{OSV_URL}/vulns/{advisory_id}", timeout=TIMEOUT)
                response.raise_for_status()
                advisories[advisory_id] = response.json()

    findings = {}
    for dependency in dependencies:
        ids = found.get((dependency.name, dependency.version))
        if not ids:
            continue
        # OSV often holds one flaw twice, under a GHSA and a PYSEC id that name each other.
        flaws, seen = [], set()
        for advisory_id in ids:
            advisory = advisories.get(advisory_id, {"id": advisory_id})
            names = {advisory_id, *advisory.get("aliases", [])}
            if not advisory.get("withdrawn") and not names & seen:
                flaws.append(advisory)
            seen |= names
        if not flaws:
            continue

        severities = [_SEVERITY.get(str((a.get("database_specific") or {}).get("severity", "")).upper())
                      for a in (advisories.get(i, {}) for i in ids)]
        severity = min((s for s in severities if s), key=SEVERITY_ORDER.index, default="medium")
        fixes = [_fixed_version(a, dependency) for a in flaws]
        fixed = max((f for f in fixes if f), key=_version_key, default="")
        labels = [next((n for n in a.get("aliases", []) if n.startswith("CVE-")), a["id"]) for a in flaws]
        package = f"{dependency.name} {dependency.version}"
        findings[(dependency.file, package)] = Finding(
            id=make_finding_id(dependency.file, dependency.name, f"{RULE_ID}:{dependency.version}", dependency.line),
            kind="vulnerability", category=RULE_ID, cwe="CWE-1395", severity=severity, confidence="high",
            title=f"{package} has {len(flaws)} known " + ("vulnerability" if len(flaws) == 1 else "vulnerabilities"),
            explanation="; ".join(f"{label}: {a.get('summary') or 'no summary'}" for label, a in zip(labels, flaws))[:2000],
            scenario="The flaws are public, so an attacker who sees the version in use can follow the advisory.",
            fix=(f"Upgrade {dependency.name} to {fixed} or later." if fixed
                 else f"No fixed release is listed for {dependency.name}: check the advisory."),
            file=dependency.file, symbol=dependency.name, start_line=dependency.line, end_line=dependency.line,
            evidence=package, detector="rule", rule_id=RULE_ID,
        )
    return list(findings.values())
