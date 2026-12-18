import argparse
import json
import os
import sys
import unittest
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS_FILE = Path(__file__).with_name("test_weights.json")
SECONDS_PER_UNKNOWN_TEST = 0.5
SECONDS_PER_TEST_OVERHEAD = 0.05
SECONDS_PER_CLASS_OVERHEAD = 0.1


def class_suites(suite: unittest.TestSuite) -> Iterator[unittest.TestSuite]:
    if any(isinstance(item, unittest.TestCase) for item in suite):
        yield suite
        return
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from class_suites(item)


def suite_cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from suite_cases(item)
        else:
            yield item


def class_name(suite: unittest.TestSuite) -> str:
    first = next(suite_cases(suite))
    return f"{type(first).__module__}.{type(first).__qualname__}"


def keyed(suites: list[unittest.TestSuite]) -> list[tuple[str, str, unittest.TestSuite]]:
    seen: Counter[str] = Counter()
    rows = []
    for suite in suites:
        if not suite.countTestCases():
            continue
        name = class_name(suite)
        seen[name] += 1
        key = name if seen[name] == 1 else f"{name}#{seen[name]}"
        rows.append((key, name, suite))
    return rows


def load_weights(path: Path = WEIGHTS_FILE) -> dict[str, float]:
    if not path.exists():
        return {}
    return {name: float(seconds) for name, seconds in json.loads(path.read_text()).items()}


def assign(weighted: list[tuple[str, float]], total: int) -> dict[str, int]:
    loads = [0.0] * total
    owner: dict[str, int] = {}
    for key, weight in sorted(weighted, key=lambda item: (-item[1], item[0])):
        lightest = min(range(total), key=lambda index: (loads[index], index))
        loads[lightest] += weight
        owner[key] = lightest + 1
    return owner


def class_weight(name: str, tests: int, weights: dict[str, float]) -> float:
    measured = weights.get(name, tests * SECONDS_PER_UNKNOWN_TEST)
    return measured + tests * SECONDS_PER_TEST_OVERHEAD + SECONDS_PER_CLASS_OVERHEAD


def plan(suite: unittest.TestSuite, total: int, weights: dict[str, float]) -> list[list[unittest.TestSuite]]:
    rows = keyed(list(class_suites(suite)))
    weighted = {key: class_weight(name, part.countTestCases(), weights) for key, name, part in rows}
    owner = assign(list(weighted.items()), total)
    shards: list[list[tuple[float, str, unittest.TestSuite]]] = [[] for _ in range(total)]
    for key, _, part in rows:
        shards[owner[key] - 1].append((weighted[key], key, part))
    return [[part for _, _, part in sorted(shard, key=lambda item: (-item[0], item[1]))] for shard in shards]


def discover() -> unittest.TestSuite:
    os.chdir(ROOT)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return unittest.TestLoader().discover("tests", top_level_dir=".")


def case_ids(suites: list[unittest.TestSuite]) -> Counter[str]:
    return Counter(case.id() for suite in suites for case in suite_cases(suite))


def verify(suite: unittest.TestSuite, total: int, weights: dict[str, float]) -> list[str]:
    everything = case_ids([suite])
    shards = plan(suite, total, weights)
    problems = []
    union: Counter[str] = Counter()
    for index, shard in enumerate(shards, 1):
        ids = case_ids(shard)
        union.update(ids)
        if not ids:
            problems.append(f"shard {index} of {total} runs no tests")
    for name in sorted(set(everything) | set(union)):
        if everything[name] != union[name]:
            problems.append(f"{name}: discovered {everything[name]} time(s), run {union[name]} time(s) across {total} shards")
    return problems


def describe(suite: unittest.TestSuite, total: int, weights: dict[str, float]) -> str:
    shards = plan(suite, total, weights)
    rows = []
    for index, shard in enumerate(shards, 1):
        sizes = [class_weight(class_name(part), part.countTestCases(), weights) for part in shard if part.countTestCases()]
        estimate, longest = sum(sizes), max(sizes, default=0.0)
        rows.append(f"shard {index}: {len(shard)} classes, {case_ids(shard).total()} tests, about {estimate:.0f} test-seconds, longest class {longest:.0f}s")
    return "\n".join(rows)


IDS_DIR_VARIABLE = "SHARD_IDS_DIR"


def write_shard_ids(directory: Path, index: int, total: int, discovered: list[str], selected: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    record = {"index": index, "total": total, "discovered": discovered, "selected": selected}
    (directory / f"shard-{index}.json").write_text(json.dumps(record, indent=0) + "\n")


def covered(directory: Path) -> list[str]:
    records: dict[int, dict] = {}
    problems: list[str] = []
    for path in sorted(directory.glob("**/shard-*.json")):
        try:
            record = json.loads(path.read_text())
            index, total = int(record["index"]), int(record["total"])
            discovered, selected = Counter(record["discovered"]), Counter(record["selected"])
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{path.name}: unreadable ({error!r})")
            continue
        if path.stem != f"shard-{index}":
            problems.append(f"{path.name}: says it is shard {index}")
            continue
        if index in records:
            problems.append(f"{path.name}: a second file for shard {index}")
            continue
        records[index] = {"total": total, "discovered": discovered, "selected": selected}
    totals = {record["total"] for record in records.values()}
    if len(totals) > 1:
        problems.append(f"the shards disagree on the total: {sorted(totals)}")
    if not records and not problems:
        problems.append(f"no shard files in {directory}")
    if len(totals) == 1:
        (total,) = totals
        for index in range(1, total + 1):
            if index not in records:
                problems.append(f"shard {index} of {total} wrote no file")
        for index in sorted(set(records) - set(range(1, total + 1))):
            problems.append(f"shard {index} is outside 1..{total}")
    if records:
        first = min(records)
        reference = records[first]["discovered"]
        for index, record in sorted(records.items()):
            if record["discovered"] != reference:
                differing = sorted(set(record["discovered"].items()) ^ set(reference.items()))
                problems.append(f"shard {index} discovered different tests than shard {first}, e.g. {[name for name, _ in differing[:3]]}")
        selected: Counter[str] = Counter()
        for record in records.values():
            selected.update(record["selected"])
        for name in sorted(set(reference) | set(selected)):
            if reference[name] != selected[name]:
                problems.append(f"{name}: discovered {reference[name]} time(s), chosen {selected[name]} time(s) across the shards")
    return problems


def run_shard(index: int, total: int, arguments: list[str]) -> int:
    from unittest_parallel import main as parallel

    original = unittest.TestLoader.discover

    def discover_shard(self, *args, **kwargs):
        suite = original(self, *args, **kwargs)
        selected = unittest.TestSuite(plan(suite, total, load_weights())[index - 1])
        print(f"Shard {index} of {total}: {selected.countTestCases()} of {suite.countTestCases()} tests", file=sys.stderr)
        directory = os.environ.get(IDS_DIR_VARIABLE)
        if directory:
            write_shard_ids(Path(directory), index, total, sorted(case_ids([suite]).elements()), sorted(case_ids([selected]).elements()))
        return selected

    unittest.TestLoader.discover = discover_shard
    try:
        parallel.main(arguments)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else int(bool(stop.code))
    finally:
        unittest.TestLoader.discover = original
    return 0


def write_weights(directory: Path, destination: Path) -> int:
    seconds: Counter[str] = Counter()
    for report in sorted(directory.glob("**/*.json")):
        tests = json.loads(report.read_text()).get("tests", [])
        print(f"{report.name}: {len(tests)} tests, {sum(test['seconds'] for test in tests):.0f} test-seconds")
        for test in tests:
            seconds[f"{test['module']}.{test['class']}"] += test["seconds"]
    destination.write_text(json.dumps({name: round(value, 2) for name, value in sorted(seconds.items())}, indent=0, sort_keys=True) + "\n")
    print(f"{len(seconds)} classes, {sum(seconds.values()):.0f} test-seconds in {destination}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shard_tests")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("index", type=int)
    run.add_argument("total", type=int)
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    check = commands.add_parser("check")
    check.add_argument("totals", type=int, nargs="*", default=list(range(1, 13)))
    check.add_argument("--show", type=int, default=6)
    cover = commands.add_parser("covered")
    cover.add_argument("directory", type=Path)
    weights = commands.add_parser("weights")
    weights.add_argument("directory", type=Path)
    weights.add_argument("--to", type=Path, default=WEIGHTS_FILE)
    args = parser.parse_args(argv)
    if args.command == "weights":
        return write_weights(args.directory, args.to)
    if args.command == "covered":
        problems = covered(args.directory)
        print("every shard found the same tests and every test was chosen by exactly one shard" if not problems else "FAILED")
        for problem in problems[:20]:
            print(f"  {problem}")
        return 1 if problems else 0
    if args.command == "run":
        if not 1 <= args.index <= args.total:
            parser.error("index runs from 1 to total")
        rest = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
        return run_shard(args.index, args.total, rest)
    suite = discover()
    known = load_weights()
    failed = False
    for total in args.totals:
        problems = verify(suite, total, known)
        print(f"{total} shards: {'every test runs exactly once' if not problems else 'FAILED'}")
        for problem in problems[:20]:
            print(f"  {problem}")
        failed = failed or bool(problems)
    print(describe(suite, args.show, known))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
