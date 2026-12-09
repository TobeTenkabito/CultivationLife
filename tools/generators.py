"""Inspect the generator inventory and run its per-entry acceptance tests."""
import argparse
import ast
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "tools/generator_catalog.json"
FIELDS = {"id", "name", "group", "kind", "revision", "inputs", "output", "entries", "tests"}


@lru_cache(maxsize=None)
def python_symbols(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.update(f"{node.name}::{method.name}" for method in node.body
                         if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return names


def check_ref(ref, *, test=False):
    filename, sep, symbol = ref.partition("::" if test else ":")
    path = (ROOT / filename).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError(f"找不到源码 {ref}")
    if test and (not filename.startswith("tests/test_") or not sep or not symbol.split("::")[-1].startswith("test_")):
        raise ValueError(f"无效的测试入口 {ref}")
    if sep and (path.suffix != ".py" or symbol not in python_symbols(path)):
        raise ValueError(f"找不到函数 {ref}")


def inventory():
    document = json.loads(CATALOG.read_text(encoding="utf-8"))
    if (not isinstance(document, dict) or type(document.get("schema_version")) is not int
            or document["schema_version"] != 1 or not isinstance(document.get("generators"), list)
            or not document["generators"]):
        raise ValueError("生成器目录格式无效")
    rows = {}
    for row in document["generators"]:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("生成器登记字段不完整或有误")
        key = row["id"]
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9.-]+", key) or key in rows
                or type(row["revision"]) is not int or row["revision"] < 1):
            raise ValueError(f"生成器登记无效或编号重复 {key}")
        if any(not isinstance(row[field], str) or not row[field].strip()
               for field in ("name", "group", "kind", "inputs", "output")):
            raise ValueError(f"{key} 缺少玩法说明")
        for field in ("entries", "tests"):
            refs = row[field]
            if (not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs)
                    or len(refs) != len(set(refs))):
                raise ValueError(f"{key} 的 {field} 应为非空且不重复的入口列表")
            for ref in refs:
                check_ref(ref, test=field == "tests")
        rows[key] = row
    registered = {ref.split(":", 1)[0] for row in rows.values() for ref in row["entries"]}
    algorithms = ROOT / "cultivation_life/generators"
    missing = sorted(p.relative_to(ROOT).as_posix() for p in algorithms.rglob("*.py")
                     if p.name != "__init__.py" and p.relative_to(ROOT).as_posix() not in registered)
    if missing:
        raise ValueError("生成算法尚未登记：" + "、".join(missing))
    return rows


class TestResults:
    """Retain outcomes by full node ID, including parametrized cases and teardown."""

    def __init__(self):
        self.cases = {}
        self.selected = defaultdict(list)

    def pytest_collection_finish(self, session):
        for item in session.items:
            selector = item.nodeid.split("[", 1)[0]
            self.selected[selector].append(item.nodeid)
            self.cases[item.nodeid] = {}

    def pytest_deselected(self, items):
        for item in items:
            selector = item.nodeid.split("[", 1)[0]
            self.selected[selector].append(item.nodeid)
            self.cases[item.nodeid] = {"collection": "deselected"}

    def pytest_runtest_logreport(self, report):
        outcome = report.outcome
        if hasattr(report, "wasxfail"):
            outcome = "xpassed" if report.passed else "xfail"
        self.cases[report.nodeid][report.when] = outcome

    def passed(self, selector):
        cases = self.selected.get(selector, [])
        return bool(cases) and all(self.cases[node] == dict(setup="passed", call="passed", teardown="passed")
                                   for node in cases)


def verify(rows, report_path):
    import pytest

    selectors = list(dict.fromkeys(test for row in rows for test in row["tests"]))
    results = TestResults()
    exit_code = pytest.main(["-q", "--tb=short", "--rootdir", str(ROOT),
                             *(str(ROOT / selector) for selector in selectors)], plugins=[results])
    entries = []
    for row in rows:
        failed = [ref for ref in row["tests"] if not results.passed(ref)]
        entries.append(dict(id=row["id"], revision=row["revision"], passed=not failed,
                            tests={ref: results.selected.get(ref, []) for ref in row["tests"]}))
        print(f"{'FAIL' if failed else 'PASS'}  {row['id']}  {row['name']}", *failed)
    passed = sum(row["passed"] for row in entries)
    status = int(exit_code) or int(passed != len(entries))
    print(f"{passed}/{len(entries)} 项通过，共收集 {len(results.cases)} 个测试实例")
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(dict(verification_exit=status, pytest_exit=int(exit_code),
                                               generators=entries, cases=results.cases),
                                          ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="列出全部条目或按类别筛选")
    listing.add_argument("--group")
    sub.add_parser("show", help="查看稳定编号对应的说明、入口与验证用例").add_argument("id")
    sub.add_parser("check", help="静态校验目录及全部源码和测试引用")
    runner = sub.add_parser("verify", help="运行全部条目或指定编号对应的真实测试")
    runner.add_argument("ids", nargs="*")
    runner.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    try:
        rows = inventory()
        if args.command == "verify":
            selected = [rows[key] for key in dict.fromkeys(args.ids)] if args.ids else list(rows.values())
            return verify(selected, args.report)
        if args.command == "show":
            print(json.dumps(rows[args.id], ensure_ascii=False, indent=2))
        elif args.command == "check":
            print(f"{len(rows)} 项登记及其源码和测试入口均有效")
        else:
            for row in rows.values():
                if not args.group or args.group == row["group"]:
                    print(f"{row['id']:28} {row['group']} / {row['name']}")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    # Allow tests importing the game to run when the CLI is launched from elsewhere.
    sys.path.insert(0, str(ROOT))
    sys.exit(main())
