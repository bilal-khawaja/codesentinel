"""Credentials left in files that are not Python: .env, YAML, JSON, scripts and the like.

Python is covered by the AST rule in rules.py. These files are only read here: they are never ingested,
never sent to the LLM, and the secret itself is never stored, only its line and the name it was given."""
import re
from pathlib import Path
from typing import List, Optional

from .models import Finding, make_finding_id
from .rules import KNOWN_CREDENTIAL, NOT_A_SECRET_NAME, PLACEHOLDER, RULE_INFO, SECRET_NAME

RULE_ID = "secret-in-file"

_CONFIG_SUFFIXES = {".env", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".conf", ".properties"}
_OTHER_SUFFIXES = {".txt", ".md", ".rst", ".sh", ".ps1", ".bat", ".tf", ".tfvars", ".xml", ".js", ".ts",
                   ".jsx", ".tsx", ".java", ".go", ".rb", ".php", ".cs", ".sql", ".pem", ".key"}
_EXAMPLE_NAME = re.compile(r"example|sample|template", re.I)

# Formats beyond the ones the Python rule knows.
_MORE_CREDENTIALS = re.compile(
    r"github_pat_[A-Za-z0-9_]{40,}|sk-(?:proj|svcacct)-[A-Za-z0-9_-]{20,}|sk_live_[A-Za-z0-9]{20,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}")
_URL_PASSWORD = re.compile(
    r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?)(?:\+\w+)?://[^:\s/@\"']*:([^@\s/\"']+)@")
_ASSIGNMENT = re.compile(r"""^\s*(?:export\s+|-\s+)?["']?([\w.-]+)["']?\s*[:=]\s*(.+?)\s*,?\s*$""")


def is_config(path: Path) -> bool:
    name = path.name.lower()
    return path.suffix.lower() in _CONFIG_SUFFIXES or name == ".env" or name.startswith(".env.")


def is_scannable(path: Path) -> bool:
    return is_config(path) or path.suffix.lower() in _OTHER_SUFFIXES or path.name.startswith("Dockerfile")


def _is_secret_value(value: str) -> bool:
    """Whether a config value looks like a real credential and not a reference or a stand-in."""
    if len(value) < 8 or any(c.isspace() for c in value) or PLACEHOLDER.match(value):
        return False
    if value.startswith(("$", "%", "<", "{", "[", "/", "./", "http://", "https://")) or "{{" in value:
        return False
    if re.search(r"change.?me|replace|your[_-]|example|placeholder|x{4,}|\*{3,}", value, re.I):
        return False
    # One plain word ("password: required") is prose or a setting.
    return not value.isalpha() or len(value) >= 16


def _assigned_secret(line: str) -> Optional[str]:
    match = _ASSIGNMENT.match(line)
    if not match:
        return None
    name, value = match.groups()
    if not SECRET_NAME.search(name) or NOT_A_SECRET_NAME.search(name):
        return None
    if value[0] in "\"'":
        value = value[1:].split(value[0], 1)[0]
    else:
        value = value.split(" #", 1)[0].strip()
    return name if _is_secret_value(value) else None


def scan_secrets(text: str, path: Path, name: str) -> List[Finding]:
    """`name` is the stored file name the findings are filed under."""
    info = RULE_INFO["hardcoded-secret"]
    check_assignments = is_config(path) and not _EXAMPLE_NAME.search(path.name)
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        url = _URL_PASSWORD.search(line)
        if KNOWN_CREDENTIAL.search(line) or _MORE_CREDENTIALS.search(line):
            evidence, confidence = 'known credential format "***"', "high"
        elif url and _is_secret_value(url.group(1)):
            evidence, confidence = 'password in a connection URL "***"', "medium"
        elif check_assignments and (assigned := _assigned_secret(line)):
            evidence, confidence = f'{assigned} = "***"', "medium"
        else:
            continue
        findings.append(Finding(
            id=make_finding_id(name, None, RULE_ID, number), kind="vulnerability", category=info.category,
            cwe=info.cwe, severity=info.severity, confidence=confidence, title=info.title,
            explanation="A password, key or token is written into a file in the project.",
            scenario=info.scenario, fix=info.fix, file=name, start_line=number, end_line=number,
            evidence=evidence, detector="rule", rule_id=RULE_ID,
        ))
    return findings
