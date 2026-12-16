"""Known vulnerabilities in the Python packages a project installs, looked up in OSV (https://osv.dev).

Only package names and versions leave the machine. Only exact versions can be checked: lock files
(uv.lock, poetry.lock, Pipfile.lock) and `name==version` lines. A version range is counted as unpinned."""
import json
import logging
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import requests

from .models import SEVERITY_ORDER, Finding, make_finding_id

logger = logging.getLogger(__name__)

RULE_ID = "vulnerable-dependency"
OSV_URL = "https://api.osv.dev/v1"
TIMEOUT = 30
BATCH = 500
MAX_ADVISORIES = 300

LOCK_FILES = ("uv.lock", "poetry.lock", "Pipfile.lock")
NPM_FILES = ("package.json", "package-lock.json")
_NPM_EXACT = re.compile(r"^=?v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)$")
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


@dataclass(frozen=True)
class Package:
    """One entry of a manifest, as written there."""
    name: str
    version: str  # exact version, "" when the manifest only gives a range
    spec: str  # the range or pin as declared, "" for a lock entry
    file: str
    line: int
    ecosystem: str = "PyPI"
    direct: Optional[bool] = None  # None when the manifest does not say


def is_manifest(path: Path) -> bool:
    return path.name in LOCK_FILES + NPM_FILES or path.name == "pyproject.toml" or _is_requirements(path)


def _is_requirements(path: Path) -> bool:
    return bool(_REQUIREMENTS.match(path.name)) or (path.suffix == ".txt" and path.parent.name == "requirements")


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


def read_packages(text: str, path: Path, name: str) -> List[Package]:
    """Every package one manifest names, with its exact version or the declared range."""
    lines = text.splitlines()
    packages: List[Package] = []

    def add(package: str, version: str, spec: str, line: int, direct: Optional[bool] = True,
            ecosystem: str = "PyPI") -> None:
        if ecosystem == "PyPI":
            package = _normalized(package)
        packages.append(Package(package, version, spec, name, line, ecosystem, direct))

    def add_requirement(requirement: str, line: int) -> None:
        package, version = _requirement(requirement)
        if package:
            spec = requirement.split("#", 1)[0].split(" --", 1)[0].strip().rstrip("\\").strip()
            add(package, version, spec, line)

    def add_runtime(runtime: str, spec: str, needle: str, ecosystem: str = "PyPI") -> None:
        exact = _NPM_EXACT.match(spec)
        add(runtime, exact.group(1) if exact else "", spec, _line_of(lines, needle), ecosystem=ecosystem)

    if path.name in ("uv.lock", "poetry.lock"):
        data = tomllib.loads(text)
        entries = data.get("package", [])
        roots = [e for e in entries if {"editable", "virtual"} & set(e.get("source", {}))]
        direct = set()
        for root in roots:
            groups = [root.get("dependencies", []), *root.get("optional-dependencies", {}).values(),
                      *root.get("dev-dependencies", {}).values()]
            direct |= {_normalized(d["name"]) for group in groups for d in group}
        if "requires-python" in data:
            add_runtime("python", data["requires-python"], "requires-python")
        for package in entries:
            if package in roots or "version" not in package:
                continue
            add(package["name"], package["version"], "", _line_of(lines, f'name = "{package["name"]}"'),
                _normalized(package["name"]) in direct if roots else None)
    elif path.name == "Pipfile.lock":
        data = json.loads(text)
        for section in ("default", "develop"):
            for package, entry in data.get(section, {}).items():
                add(package, str(entry.get("version", "")).lstrip("="), "", _line_of(lines, f'"{package}"'), None)
    elif path.name == "pyproject.toml":
        data = tomllib.loads(text)
        project = data.get("project", {})
        if "requires-python" in project:
            add_runtime("python", project["requires-python"], "requires-python")
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(),
                  *data.get("dependency-groups", {}).values()]
        for spec in (spec for group in groups for spec in group):
            if isinstance(spec, str):
                add_requirement(spec, _line_of(lines, spec))
        poetry = data.get("tool", {}).get("poetry", {})
        tables = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {}),
                  *(group.get("dependencies", {}) for group in poetry.get("group", {}).values())]
        for package, value in (item for table in tables for item in table.items()):
            spec = value.get("version", "") if isinstance(value, dict) else str(value)
            # Poetry reads a bare version as an exact pin.
            exact = _PIN.match(spec) or re.match(r"^(\d+\.\d+\.\d+)$", spec)
            add(package, exact.group(1) if exact and "*" not in spec else "", spec, _line_of(lines, package))
    elif path.name == "package.json":
        data = json.loads(text)
        for runtime, spec in data.get("engines", {}).items():
            add_runtime(runtime, str(spec), f'"{runtime}"', "npm")
        for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            for package, spec in data.get(section, {}).items():
                add_runtime(package, str(spec), f'"{package}"', "npm")
    elif path.name == "package-lock.json":
        data = json.loads(text)
        installed = data.get("packages")
        if installed is None:  # lockfileVersion 1
            for package, entry in data.get("dependencies", {}).items():
                add(package, entry.get("version", ""), "", 1, None, "npm")
        else:
            root = installed.get("", {})
            direct = {package for section in ("dependencies", "devDependencies", "optionalDependencies")
                      for package in root.get(section, {})}
            numbers = {line.strip().split('"')[1]: number for number, line in enumerate(lines, 1)
                       if line.strip().startswith('"node_modules/')}
            for key, entry in installed.items():
                if "node_modules/" not in key or "version" not in entry:
                    continue
                package = key.rsplit("node_modules/", 1)[1]
                add(package, entry["version"], "", numbers.get(key, 1),
                    package in direct and key == f"node_modules/{package}", "npm")
    else:
        for number, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith(("#", "-")):
                continue
            add_requirement(line, number)
    return packages


def parse_manifest(text: str, path: Path, name: str) -> Tuple[List[Dependency], int]:
    """The pinned Python dependencies of one manifest, and how many entries had no exact version."""
    # A lock file next to pyproject.toml lists the same packages with the versions really installed.
    if path.name == "pyproject.toml" and any((path.parent / lock).is_file() for lock in LOCK_FILES):
        return [], 0
    packages = [p for p in read_packages(text, path, name) if p.ecosystem == "PyPI" and p.name != "python"]
    pinned = [Dependency(p.name, p.version, p.file, p.line) for p in packages if p.version]
    return pinned, len(packages) - len(pinned)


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
