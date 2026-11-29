"""command line for the generator.

examples (run from the repository root):
  python -m member2_tools.generator generate --spec member2_tools/specs/transfer_api.yaml --out member2_tools/generated/cases_original.json
  python -m member2_tools.generator compare --before member2_tools/generated/cases_original.json --after member2_tools/generated/cases_modified.json --json-out cmp.json --md-out cmp.md
  python -m member2_tools.generator demo
"""
import argparse
import json
import sys
from pathlib import Path

from .compare import compare_reports, comparison_to_markdown
from .core import GeneratorError, generate_from_file, report_to_json, write_report

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ORIGINAL = ROOT / "specs" / "transfer_api.yaml"
DEFAULT_MODIFIED = ROOT / "specs" / "transfer_api_modified.yaml"
GENERATED = ROOT / "generated"


def _print_summary(report):
    s = report["summary"]
    print("spec: %s (%s)" % (report["spec"]["title"], report["spec"]["version"]))
    print("total cases: %d" % s["total_cases"])
    print("  by technique:", s["by_technique"])
    print("  by validity :", s["by_validity"])
    print("  by field    :", s["by_field"])


def cmd_generate(args):
    report = generate_from_file(args.spec)
    if args.out:
        write_report(report, args.out)
        print("written: %s" % args.out)
    else:
        sys.stdout.write(report_to_json(report))
    _print_summary(report) if args.out else None
    return 0


def cmd_compare(args):
    before = json.loads(Path(args.before).read_text(encoding="utf-8"))
    after = json.loads(Path(args.after).read_text(encoding="utf-8"))
    result = compare_reports(before, after)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print("written: %s" % args.json_out)
    md = comparison_to_markdown(result)
    if args.md_out:
        Path(args.md_out).write_text(md, encoding="utf-8")
        print("written: %s" % args.md_out)
    if not (args.json_out or args.md_out):
        print(md)
    print("totals:", result["totals"])
    return 0


def cmd_demo(args):
    """one shot: generate both reports and the comparison into member2_tools/generated/."""
    GENERATED.mkdir(parents=True, exist_ok=True)
    original = generate_from_file(DEFAULT_ORIGINAL)
    modified = generate_from_file(DEFAULT_MODIFIED)
    write_report(original, GENERATED / "cases_original.json")
    write_report(modified, GENERATED / "cases_modified.json")
    result = compare_reports(original, modified)
    (GENERATED / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (GENERATED / "comparison.md").write_text(comparison_to_markdown(result), encoding="utf-8")
    print("original:"); _print_summary(original)
    print("modified:"); _print_summary(modified)
    print("comparison totals:", result["totals"])
    print("files written to %s" % GENERATED)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="python -m member2_tools.generator",
                                description="ep / three-point bva test data from an openapi spec")
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="generate cases from one spec")
    g.add_argument("--spec", required=True)
    g.add_argument("--out", help="write json here (stdout if omitted)")
    g.set_defaults(func=cmd_generate)

    c = sub.add_parser("compare", help="compare two generated json reports")
    c.add_argument("--before", required=True)
    c.add_argument("--after", required=True)
    c.add_argument("--json-out")
    c.add_argument("--md-out")
    c.set_defaults(func=cmd_compare)

    d = sub.add_parser("demo", help="regenerate original, modified and comparison files")
    d.set_defaults(func=cmd_demo)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except GeneratorError as exc:
        print("generator error: %s" % exc, file=sys.stderr)
        return 2
