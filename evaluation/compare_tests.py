"""Regression guard comparing baseline vs final pytest passed-test IDs.

Usage:
    venv\\Scripts\\python.exe evaluation\\compare_tests.py
    venv\\Scripts\\python.exe evaluation\\compare_tests.py --baseline evaluation/baseline_results.txt --current evaluation/final_results.txt
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_PASSED_RE = re.compile(r"^PASSED\s+(\S.*)$")
_FAILED_RE = re.compile(r"^FAILED\s+(\S.*)$")
_SKIPPED_RE = re.compile(r"^SKIPPED\s+\[(\d+)\]")


def parse_results(path: Path) -> tuple[set[str], set[str], int]:
    passed: set[str] = set()
    failed: set[str] = set()
    skipped = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        m_pass = _PASSED_RE.match(line)
        if m_pass:
            passed.add(m_pass.group(1).strip())
            continue
        m_fail = _FAILED_RE.match(line)
        if m_fail:
            failed.add(m_fail.group(1).split(" - ", 1)[0].strip())
            continue
        m_skip = _SKIPPED_RE.match(line)
        if m_skip:
            skipped += int(m_skip.group(1))
    return passed, failed, skipped


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--baseline", type=Path, default=Path("evaluation/baseline_results.txt")
    )
    parser.add_argument(
        "--current", type=Path, default=Path("evaluation/current_results.txt")
    )
    args = parser.parse_args()

    if not args.baseline.is_file():
        print(f"ERROR: baseline file not found: {args.baseline}", file=sys.stderr)
        return 2
    if not args.current.is_file():
        print(f"ERROR: current file not found: {args.current}", file=sys.stderr)
        return 2

    b_pass, b_fail, b_skip = parse_results(args.baseline)
    c_pass, c_fail, c_skip = parse_results(args.current)

    missing_passed = sorted(b_pass - c_pass)
    newly_failed = sorted(c_fail - b_fail)
    newly_passed = sorted(c_pass - b_pass)

    print(
        f"Baseline: passed={len(b_pass)} failed={len(b_fail)} skipped={b_skip}"
    )
    print(
        f"Current:  passed={len(c_pass)} failed={len(c_fail)} skipped={c_skip}"
    )
    print(f"Newly passed: {len(newly_passed)}")
    print(f"Missing previously-passed: {len(missing_passed)}")
    print(f"Newly failed: {len(newly_failed)}")

    if missing_passed:
        print("\nREGRESSION - Previously passed tests no longer passing:")
        for tid in missing_passed:
            print(f"  - {tid}")
    if newly_failed:
        print("\nREGRESSION - Newly failing tests:")
        for tid in newly_failed:
            print(f"  - {tid}")

    if missing_passed or newly_failed:
        return 1
    print("\nOK: Zero regressions against baseline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
