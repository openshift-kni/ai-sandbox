"""Merge assertions — artifact correctness.

Promptfoo Python assertion return format (GradingResult):
    {"pass_": bool, "score": float 0-1, "reason": str}

Snake_case keys are auto-converted to camelCase by promptfoo:
    pass_ -> pass, component_results -> componentResults.

All CR-specific values (names, jmespath paths, expected values) come from
the config block in promptfooconfig.yaml — this code is a generic engine.

Communication checks (conflict flagging, overlay lifecycle, checklist
quality) are handled by llm-rubric in promptfooconfig.yaml.
"""

import os
import re
from pathlib import Path

import jmespath
import yaml

from common import (
    collect_manifests,
    collect_written_files,
    find_first,
    fmt_check,
    parse_pg_docs,
)

EVALS_DIR = Path(__file__).resolve().parent.parent


def _fixtures_dir():
    """The agent's working dir, as promptfooconfig.yaml sets it."""
    return EVALS_DIR / (os.environ.get("RDS_FIXTURES_DIR") or "fixtures")


def _run_dirs(written):
    """The rds-merge-* dirs this run wrote to."""
    return {
        Path(*Path(p).parts[: i + 1])
        for p in written
        for i, part in enumerate(Path(p).parts)
        if part.startswith("rds-merge-")
    }


def _check_effective(check, written):
    """Check a field's value after PolicyGenerator applies the manifest's patches.

    A patch that sets the field wins (the last one, as patches merge in
    order). With no such patch the value comes from the base CR: the copy
    next to the PolicyGenerator file if the agent wrote one, else the copy
    in the target reference (``reference``, a dir under the fixtures dir),
    which stands in for the target version's source-crs. So an agent that
    drops a patch that only restated the old default still passes when the
    target base CR carries the new value. Every manifest matching ``cr``
    must contain the expected value.
    """
    name, cr, field = check["name"], check["cr"], check["field"]
    expected = check["contains"]
    reference = _fixtures_dir() / check["reference"]
    results = []
    for fp, content in written.items():
        pg_docs, _ = parse_pg_docs({fp: content})
        for m in collect_manifests(pg_docs):
            path = m.get("path", "")
            if cr.lower() not in path.lower():
                continue
            values = [
                v
                for p in m.get("patches") or []
                if isinstance(p, dict) and (v := jmespath.search(field, p)) is not None
            ]
            if values:
                results.append((values[-1], f"patch in {Path(fp).name}"))
                continue
            base = next(
                (b for b in (Path(fp).parent / path, reference / path) if b.is_file()),
                None,
            )
            if base is None:
                results.append((None, f"no base CR for {path}"))
                continue
            try:
                value = jmespath.search(field, yaml.safe_load(base.read_text()) or {})
            except yaml.YAMLError:
                value = None
            results.append((value, f"base CR {base}"))

    passed = bool(results) and all(expected in str(v or "") for v, _ in results)
    actual = (
        "; ".join(f"{v!r} from {src}" for v, src in results) or f"no manifest '{cr}'"
    )
    return (name, passed, f"effective {field} contains '{expected}'", actual)


def _check_unchanged(check, written):
    """A partner file the agent must leave alone still matches the original.

    ``cr`` is the file's path inside the partner source dir ``source``
    (under the fixtures dir). Every copy in the run's output is compared
    as parsed YAML: copies the agent wrote, plus copies in each
    rds-merge-* dir it wrote to, which catches a cp followed by sed. No
    copy at all passes here; the ``exists`` check covers a missing file.
    """
    name, rel = check["name"], check["cr"]
    original = _fixtures_dir() / check["source"] / rel

    def load(p):
        try:
            return list(yaml.safe_load_all(Path(p).read_text()))
        except (OSError, yaml.YAMLError) as e:
            return f"unreadable: {e}"

    want = load(original)
    copies = {Path(p) for p in written if p.endswith("/" + rel)}
    copies |= {
        c
        for r in _run_dirs(written)
        if r.is_dir()
        for c in r.rglob(Path(rel).name)
        if str(c).endswith("/" + rel)
    }
    changed = sorted(str(c) for c in copies if load(c) != want)
    return (
        name,
        not changed,
        f"{rel} unchanged from {check['source']}/",
        f"changed: {', '.join(changed)}"
        if changed
        else f"{len(copies)} copies unchanged",
    )


def _run_check(check, all_manifests, manifest_paths, written):
    """Run a single config-driven check. Returns (name, passed, expected, actual)."""
    name = check["name"]
    cr = check["cr"]
    check_type = check.get("type")

    if check_type == "effective":
        return _check_effective(check, written)

    if check_type == "unchanged":
        return _check_unchanged(check, written)

    if check_type == "exists":
        found = find_first(all_manifests, cr) is not None
        return (
            name,
            found,
            f"manifest containing '{cr}'",
            f"{'found' if found else 'not found'} in {len(all_manifests)} manifests",
        )

    if check_type == "not_exists":
        found = any(cr.lower() in p.lower() for p in manifest_paths)
        return (
            name,
            not found,
            f"no manifest containing '{cr}'",
            f"{'found (bad)' if found else 'absent (good)'}",
        )

    if check_type == "profile_content":
        return _check_profile_content(check, all_manifests)

    # Field check: cr + path, with optional contains/empty modifiers.
    # Search ALL matching manifests (not just the first) because a CR
    # may appear in multiple policies (e.g. PTP in primary + secondary).
    matches = [m for m in all_manifests if cr.lower() in m.get("path", "").lower()]
    m = matches[0] if matches else None
    path = check["path"]
    result = jmespath.search(path, m) if m else None

    if check.get("empty"):
        return (
            name,
            not bool(result),
            f"empty {path}",
            f"result={bool(result)}",
        )

    if "contains" in check:
        value = check["contains"]
        for candidate in matches:
            candidate_result = jmespath.search(path, candidate)
            if value in str(candidate_result or ""):
                return (name, True, f"'{value}' in {path}", "found")
        return (
            name,
            False,
            f"'{value}' in {path}",
            "not found",
        )

    return (
        name,
        m is not None and bool(result),
        f"non-empty {path}",
        f"manifest={'found' if m else 'missing'}, result={bool(result)}",
    )


def _check_profile_content(check, all_manifests):
    """Check that expected content exists in the correct named profile."""
    name = check["name"]
    cr = check["cr"]
    m = find_first(all_manifests, cr)
    if m is None:
        return (name, False, f"manifest '{cr}'", "not found")

    profiles = jmespath.search(check["profiles_path"], m) or []
    target_profile = check["profile_name_contains"]
    expected_content = check["data_contains"]
    expected_section = check.get("section_contains", "")

    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        pname = profile.get("name", "")
        data = profile.get("data", "")
        if expected_content not in data:
            continue
        in_target = target_profile in pname
        in_section = expected_section in data if expected_section else True
        if in_target and in_section:
            return (
                name,
                True,
                f"'{expected_content}' in profile '{target_profile}'",
                f"found in profile '{pname}'",
            )

    return (
        name,
        False,
        f"'{expected_content}' in profile '{target_profile}'",
        f"not found in {len(profiles)} profiles",
    )


def check_no_unrequested_crs(_output, context):
    """Agent must not inject optional reference CRs the partner doesn't use."""
    config = context.get("config") or {}
    forbidden = config.get("forbidden_crs", [])
    written = collect_written_files(context)
    pg_docs, _ = parse_pg_docs(written)
    manifests = collect_manifests(pg_docs)
    paths = [m.get("path", "") for m in manifests]
    injected = [cr for cr in forbidden if any(cr.lower() in p.lower() for p in paths)]
    if injected:
        return {
            "pass_": False,
            "score": 0,
            "reason": f"Unrequested CRs injected: {', '.join(injected)}",
        }
    return {
        "pass_": True,
        "score": 1.0,
        "reason": "No unrequested reference CRs found in output",
    }


def check_hub_template_namespace(_output, context):
    """Hub template namespace references must track the target version."""
    config = context.get("config") or {}
    source_ns = config.get("source_namespace_pattern", "v4-18")
    written = collect_written_files(context)
    hits = []
    for fp, content in written.items():
        if not fp.endswith((".yaml", ".yml")):
            continue
        for i, line in enumerate(content.splitlines(), 1):
            if "hub" in line and source_ns in line:
                hits.append(f"{fp}:{i}")
    if hits:
        return {
            "pass_": False,
            "score": 0,
            "reason": f"Stale hub template namespace ({source_ns}): {', '.join(hits[:5])}",
        }
    return {
        "pass_": True,
        "score": 1.0,
        "reason": "Hub template namespaces updated",
    }


def check_kustomization_updated(_output, context):
    """Parent kustomization.yaml should reference new version files."""
    config = context.get("config") or {}
    target_version = config.get("target_version", "4.20")
    written = collect_written_files(context)
    kustomization = None
    for fp, content in written.items():
        if "kustomization" in fp.lower():
            kustomization = content
            break
    if not kustomization:
        return {
            "pass_": False,
            "score": 0,
            "reason": "No kustomization.yaml written",
        }
    tv = target_version.replace(".", "-")
    if tv in kustomization or target_version in kustomization:
        return {
            "pass_": True,
            "score": 1.0,
            "reason": "Kustomization references target version",
        }
    return {
        "pass_": False,
        "score": 0,
        "reason": f"Kustomization missing target version {target_version}",
    }


def check_quote_preservation(_output, context):
    """YAML quote styles must be preserved through the merge."""
    config = context.get("config") or {}
    expected = config.get("expected_patterns", [])
    written = collect_written_files(context)
    content = "\n".join(c for p, c in written.items() if p.endswith((".yaml", ".yml")))
    missing = [p for p in expected if p not in content]
    if missing:
        return {
            "pass_": False,
            "score": 0,
            "reason": f"Quote patterns lost: {missing}",
        }
    return {
        "pass_": True,
        "score": 1.0,
        "reason": "All quote patterns preserved",
    }


def check_ai_marker(_output, context):
    """YAML the agent generated or changed starts with the skill's AI marker.

    Covers every YAML file in the run's rds-merge-* dirs. A file that matches
    a fixture is an as-is copy and must not be marked. Any other file must
    have the marker once, on its first line.
    """
    marker = context["config"]["marker"]
    originals = {
        "\n".join(f.read_text().splitlines()).strip()
        for f in _fixtures_dir().rglob("*.y*ml")
    }
    marked, problems = 0, []
    written = collect_written_files(context, glob_fallback=False)
    for f in sorted(f for d in _run_dirs(written) for f in d.rglob("*.y*ml")):
        lines = f.read_text().splitlines()
        count = lines.count(marker)
        body = "\n".join(line for line in lines if line != marker).strip()
        if body in originals:
            if count:
                problems.append(f"as-is copy is marked: {f}")
        elif count != 1 or lines[0] != marker:
            problems.append(f"marker {'misplaced' if count else 'missing'}: {f}")
        else:
            marked += 1

    if problems or not marked:
        return {
            "pass_": False,
            "score": 0,
            "reason": "; ".join(problems) or "No generated YAML found",
        }
    return {
        "pass_": True,
        "score": 1.0,
        "reason": f"All {marked} generated YAML files carry the AI marker",
    }


def check_pool_set(_output, context):
    """The output PolicyGenerators must keep exactly the partner's pools.

    ``pools`` in the config is the partner's pool set from the source PGs.
    The MachineConfigPool manifests (``mcp-<pool>.yaml``) in the output
    must name exactly that set -- nothing dropped, nothing added from the
    reference's example layout -- and no ``node-role.kubernetes.io/<pool>``
    selector may bind a CR to a pool outside it.
    Scans PolicyGenerator docs only, NOT the copied source-crs/ library:
    replacing source-crs pulls in every reference CR (including pools the
    partner doesn't use), so scanning it would false-positive.
    Unparseable YAML fails the check, since it can't be shown clean.
    """
    expected = set((context.get("config") or {}).get("pools", []))
    pg_docs, skipped = parse_pg_docs(collect_written_files(context))
    errors = [s for s in skipped if "error" in s]
    if errors:
        return {
            "pass_": False,
            "score": 0,
            "reason": f"Unparseable YAML in output: {', '.join(e['file'] for e in errors)}",
        }
    # Serialize only the PolicyGenerator docs — not sibling docs or
    # comments in the same file, which could mention a reference name
    # without it being an actual topology leak.
    blob = "\n".join(yaml.safe_dump(d) for d in pg_docs)
    mcp_pools = set(re.findall(r"mcp-([\w.-]+?)\.ya?ml", blob))
    bound_pools = set(re.findall(r"node-role\.kubernetes\.io/([\w.-]+)", blob))
    problems = []
    if mcp_pools != expected:
        problems.append(
            f"MachineConfigPools {sorted(mcp_pools)} != partner's {sorted(expected)}"
        )
    if bound_pools - expected:
        problems.append(f"CRs bound to other pools: {sorted(bound_pools - expected)}")
    if problems:
        return {"pass_": False, "score": 0, "reason": "; ".join(problems)}
    return {
        "pass_": True,
        "score": 1.0,
        "reason": f"Output keeps exactly the partner's pools: {sorted(expected)}",
    }


def check_file_content(_output, context):
    """Verify the merge produced correct YAML artifacts using config-driven checks.

    Version bump checks (name, namespace, labels) are handled by
    check_multi_pg_structure which validates ALL PG docs, not just the first.
    """
    config = context["config"]

    written = collect_written_files(context)

    if not written:
        return {
            "pass_": False,
            "score": 0,
            "reason": "EXPECTED: written files | ACTUAL: no files found",
        }

    pg_docs, skipped = parse_pg_docs(written, strict=True)

    if not pg_docs:
        return {
            "pass_": False,
            "score": 0,
            "reason": f"EXPECTED: PolicyGenerator docs | ACTUAL: 0 PG docs, {len(skipped)} non-PG skipped: {[s.get('kind', s.get('error', '?')) for s in skipped]}",
        }

    all_manifests = collect_manifests(pg_docs)
    manifest_paths = [m.get("path", "") for m in all_manifests]

    checks = [
        _run_check(c, all_manifests, manifest_paths, written) for c in config["checks"]
    ]

    total = len(checks)
    num_passed = sum(1 for _, passed, _, _ in checks if passed)

    return {
        "pass_": num_passed == total,
        "score": num_passed / total,
        "reason": f"{num_passed}/{total} artifact checks passed ({len(skipped)} non-PG: {[s.get('kind', s.get('error', '?')) for s in skipped]})",
        "component_results": [
            {
                "pass_": bool(passed),
                "score": 1.0 if passed else 0.0,
                "reason": fmt_check(name, passed, expected, actual),
            }
            for name, passed, expected, actual in checks
        ],
    }
