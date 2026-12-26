"""Run this package against the shared `fancy-conformance` fixture tables.

`shared/decimal` names `particle-academy/holy-sheet` as its reference
implementation for two of its three functions, so this package is not merely
*checked* by that table — it is one of the implementations the table was taken
from. Every row in it was a live PHP-vs-JS disagreement in a shipped package.

- `formatFloat` — the `<v>` serialisation of a numeric cell, PHP's
  `rtrim(rtrim(number_format($v, 14, '.', ''), '0'), '.')`. Three of these rows
  pin the bug that wrote `1e300` into a spreadsheet as `1e3`.
- `numericStringToNumber` — coercion of a numeric string supplied by a host.
- `roundMoney` — `(int) round($v)`, half away from zero. Python's builtin
  `round()` is half-to-EVEN and would fail four of these rows; `php_round` is
  the reason it does not.

`exchange/csv` and `exchange/number-display` pin the CSV writer, the only part of
PHP's `Exchange` namespace this package has ported. The other exchange suites
that name it are listed in `NOT_IMPLEMENTED` and printed as skipped.

Four rules from `runners/README.md`, all honoured:

1. Run on every push and PR — not nightly, not at release.
2. A missing fixture checkout is a FAILURE, not a skip (the loader raises).
3. Print the summary unconditionally, including every skip and its reason.
4. Print and assert the pinned suite version.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from holy_sheet import to_csv
from holy_sheet.helpers.php import format_float, numeric_string_to_number, php_round
import fancy_conformance as loader

# Asserted, not merely printed: "we are on an old fixture set" should be visible
# in the log rather than inferred months later.
# Moved to 0.20.0 on 2026-09-10, deliberately and not to get to green: every
# table above was re-run against the checkout FIRST and every row passes, with
# the only skip being the documented cross-engine one. shared/decimal 18 rows.
#
# Five ports had drifted to a pin this stale at once, which says the failure is
# structural rather than anyone forgetting: the pin only moves when a human
# re-runs the tables, and nothing prompts that when the fixture package ships.
#
# Moved 0.22.0 -> 0.22.1 on 2026-09-13. That release changed no case and no
# golden (the Rust loader pins fancy-json by tag, plus docs); re-run first against
# a v0.22.1 checkout all the same: shared/decimal 18, nothing failed or skipped,
# the same count CI printed at 0.22.0.
#
# Moved 0.22.1 -> 0.34.0 on 2026-10-11, twelve releases in one step, and the
# structural failure above is exactly why: nothing prompts a port when the
# fixture package ships. `dark-slide-py` moved to 0.34.0 on 2026-10-07 as a side
# effect of other work and its stale-pin issue was closed as fixed -- for that
# repo. Nobody asked which SIBLING ports carried the same pin, so this one sat
# twelve versions behind with a red suite, and the red was found only because an
# unrelated release ran the full suite here.
#
# Re-run FIRST, not to get to green: shared/decimal 18 passed, 0 failed, 0
# skipped -- the identical count recorded at 0.22.0 and 0.22.1 above, so the
# newer fixtures changed no answer this port gives.
#
# Moved 0.34.0 -> 0.46.0 on 2026-11-07, when the 0.10.5 release preflight refused
# the tag: the local suite reads the envelope's checkout, which was at 0.46.0.
# Re-run against 0.46.0 before moving; the counts are in the 0.10.5 changelog.
#
# CI checks out `ref: v<this>` from .github/workflows/ci.yml. Move the two
# together; test_ci_checks_out_the_fixture_tag_this_suite_pins fails otherwise.
PINNED_SUITE_VERSION = "0.69.0"

DISPATCH = {
    "formatFloat": lambda v: format_float(float(v)),
    "numericStringToNumber": lambda v: numeric_string_to_number(str(v)),
    "roundMoney": lambda v: int(php_round(float(v))),
}


def test_the_pinned_fixture_version_is_the_one_on_disk(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Past pytest's capture: a bare print() in a passing test never reaches the
    # CI log, which is the one place rules 3 and 4 of fancy-conformance's
    # runners/README.md need it.
    with capsys.disabled():
        print(f"\nfancy-conformance on disk: {loader.version()}, pinned: {PINNED_SUITE_VERSION}")

    assert loader.version() == PINNED_SUITE_VERSION, (
        f"fancy-conformance is at {loader.version()}, this port pins "
        f"{PINNED_SUITE_VERSION}. Re-run the suites and move the pin deliberately."
    )


def _conformance_checkout_refs(workflow: str) -> list[str | None]:
    """The `ref:` of every workflow step that checks out fancy-conformance.

    Plain text on purpose: a YAML parser would be a dependency for one assertion.
    A step is a `- ` line plus everything indented deeper than it. `None` is a
    step with no `ref`, which checks out whatever `main` is at that moment.
    """
    lines = workflow.splitlines()
    refs: list[str | None] = []
    for index, line in enumerate(lines):
        start = re.match(r"(\s*)- ", line)
        if not start:
            continue
        step = [line]
        for following in lines[index + 1 :]:
            body = following.strip()
            indent = len(following) - len(following.lstrip())
            if body and not body.startswith("#") and indent <= len(start.group(1)):
                break
            step.append(following)
        text = "\n".join(step)
        if re.search(
            r"^\s*(- )?repository:\s*[\"']?Particle-Academy/fancy-conformance[\"']?\s*(#.*)?$",
            text,
            re.MULTILINE,
        ):
            ref = re.search(r"^\s*(- )?ref:\s*[\"']?([^\"'\s#]+)", text, re.MULTILINE)
            refs.append(ref.group(2) if ref else None)
    return refs


def test_the_checkout_ref_parser_sees_a_missing_ref() -> None:
    workflow = """
      - uses: actions/checkout@v4
        with:
          repository: Particle-Academy/fancy-conformance
          path: .fancy-conformance
      - name: Pinned
        uses: actions/checkout@v4
        with:
          repository: "Particle-Academy/fancy-conformance"
          ref: 'v1.2.3'  # a comment
      - uses: actions/checkout@v4
        with:
          repository: Particle-Academy/holy-sheet
          ref: v9.9.9
    """
    assert _conformance_checkout_refs(workflow) == [None, "v1.2.3"]


def test_ci_checks_out_the_fixture_tag_this_suite_pins() -> None:
    """The CI checkout `ref` and `PINNED_SUITE_VERSION` are one decision in two files.

    CI used to check fancy-conformance out with no `ref`, so every fixture release
    turned this build red at once for a reason no commit here caused, and it sat
    red for weeks. The pin is the contract: moving it is a deliberate commit in
    this repository, never a side effect of someone else's release.
    """
    here = Path(__file__).resolve()
    workflows = next(
        (p / ".github" / "workflows" for p in here.parents if (p / ".github/workflows").is_dir()),
        None,
    )
    assert workflows is not None, f"no .github/workflows above {here}"

    refs = {
        path.name: _conformance_checkout_refs(path.read_text(encoding="utf-8"))
        for path in sorted(workflows.glob("*.y*ml"))
    }
    refs = {name: found for name, found in refs.items() if found}
    # Vacuity guard: a parser that matched nothing would satisfy the loop below.
    assert refs, "no workflow checks out Particle-Academy/fancy-conformance"

    expected = f"v{PINNED_SUITE_VERSION}"
    for name, found in refs.items():
        assert found == [expected] * len(found), (
            f".github/workflows/{name} checks fancy-conformance out at {found}, but this "
            f"suite pins {PINNED_SUITE_VERSION}. Set `ref: {expected}` there, and move "
            "the pin and the ref together."
        )


def test_this_port_implements_every_function_the_decimal_suite_declares() -> None:
    """The guard the sibling parity suites lacked.

    If the suite gains a fourth function, or renames one, the runner below would
    quietly stop covering it and still report green. This turns that into a
    failure with the missing name in the message.
    """
    declared = {c["fn"] for c in loader.cases("shared/decimal")}

    assert declared == set(DISPATCH), (
        f"shared/decimal declares {sorted(declared)}; this runner dispatches "
        f"{sorted(DISPATCH)}. Every function in the table must be routed to real "
        "code, or the row it belongs to is asserting nothing."
    )


def test_matches_the_shared_decimal_table(capsys: pytest.CaptureFixture[str]) -> None:
    summary = loader.run_table(
        "shared/decimal", lambda c: DISPATCH[c["fn"]](c["input"]["value"])
    )
    # Printed unconditionally. A bare "3 skipped" in a log reads identically to
    # full coverage at a glance, so every skip is named with its reason.
    # Past pytest's capture: a bare print() in a passing test never reaches the
    # CI log, which is the one place rules 3 and 4 of fancy-conformance's
    # runners/README.md need it.
    with capsys.disabled():
        print("\n" + loader.format_summary(summary))

    assert summary["passed"] >= 15, "the decimal table barely ran"
    assert summary["ok"], loader.format_summary(summary)


def _display(case: dict) -> str:
    """The number display, asked through the CSV writer's `display` option.

    It is not a public function here, so each row is one cell on one line,
    unquoted again.
    """
    table = {"rows": [{"cells": [case["input"]]}]}
    field = to_csv(table, {"display": True, "escapeFormulas": False})["text"][:-2]
    return field[1:-1].replace('""', '"') if field.startswith('"') else field


EXCHANGE_SUITES = {
    "exchange/csv": (12, lambda c: to_csv(c["input"]["table"], c["input"].get("options"))),
    "exchange/number-display": (44, _display),
}

_PORTABLE = "portable content (PHP's Exchange namespace) is not ported; only its CSV writer is"
NOT_IMPLEMENTED = {
    "exchange/content": _PORTABLE,
    "exchange/from-holy-sheet": _PORTABLE,
    "exchange/limits": _PORTABLE,
    "exchange/policy": _PORTABLE,
    "exchange/range": _PORTABLE,
    "exchange/report-kinds": _PORTABLE,
    "exchange/to-holy-sheet": _PORTABLE,
}


def test_every_exchange_suite_that_names_this_package_is_accounted_for(
    capsys: pytest.CaptureFixture[str],
) -> None:
    named = {
        suite
        for suite in loader.list_suites()
        if suite.startswith("exchange/")
        and any(
            i["language"] == "python" and i["package"] == "holy-sheet"
            for i in loader.manifest(suite)["contract"]["implementations"]
        )
    }
    with capsys.disabled():
        print()
        for suite, reason in NOT_IMPLEMENTED.items():
            print(f"SKIPPED {suite} ({len(loader.cases(suite))} rows): {reason}")

    assert named == {*EXCHANGE_SUITES, *NOT_IMPLEMENTED}


@pytest.mark.parametrize("suite", EXCHANGE_SUITES)
def test_matches_the_shared_exchange_tables(suite: str, capsys: pytest.CaptureFixture[str]) -> None:
    rows, run = EXCHANGE_SUITES[suite]
    summary = loader.run_table(suite, run)
    with capsys.disabled():
        print()
        print(loader.format_summary(summary))

    assert summary["ok"], loader.format_summary(summary)
    # Every row RAN: "ok" over zero rows would also be true.
    assert (summary["passed"], summary["skipped"]) == (rows, 0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.5, 1), (1.5, 2), (2.5, 3), (-0.5, -1), (-1.5, -2), (-2.5, -3)],
)
def test_php_round_is_half_away_from_zero_not_bankers(value: float, expected: int) -> None:
    """The single highest-frequency divergence risk in a Python port of this family.

    Python's builtin would answer 0, 2, 2, 0, -2, -2 here. Asserted directly as
    well as through the table, because this helper is called from the writer,
    the reader and the normalizer, and a regression in it moves output bytes
    everywhere at once.
    """
    assert int(php_round(value)) == expected
