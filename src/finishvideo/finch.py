"""Offline FINCH storyboards, estimates and shot-specific approval receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def parse_finch(argv):
    parser = argparse.ArgumentParser(prog="finishvideo finch",
        epilog="Use finishvideo finch blackbird --help for local Wan and Blender renders.")
    parser.set_defaults(command="finch")
    parser.add_argument("project", type=Path)
    parser.add_argument("--media", type=Path, help="defaults to project directory")
    parser.add_argument("--cut", help="select one storyboard (default: list all)")
    parser.add_argument("--strategy", help="select one estimate (default: list all)")
    parser.add_argument("--preview", type=Path, help="render local MP4 without paid calls")
    parser.add_argument("--approve", action="append", default=[], metavar="SHOT=TOKEN",
                        help="include this exact quote in a local handoff, repeat per shot")
    parser.add_argument("--handoff", type=Path, help="write approved job descriptions only")
    return parser.parse_args(argv)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def credits(value):
    require(type(value) is int and value >= 0, "expected nonnegative whole credits")
    return value


def timeline(project, cut):
    result = []
    start = 0
    for key in project["cuts"][cut]:
        shot = project["shots"][key]
        seconds = shot["seconds"]
        require(type(seconds) in (int, float) and 0 < seconds <= 600
                and seconds * 24 % 1 == 0, f"invalid duration: {key}")
        require(isinstance(shot.get("action"), str), f"missing action: {key}")
        if "source" in shot:
            require(isinstance(shot["source"], str) and shot["source"], f"bad source: {key}")
        end = 0
        for a, b, label, line in shot.get("captions", []):
            require(0 <= end <= a < b <= seconds and isinstance(label, str)
                    and isinstance(line, str), f"invalid caption: {key}")
            end = b
        result.append((start, key, shot))
        start += seconds
    require(result, "empty cut")
    return result


def estimate(project, cut, strategy):
    require(isinstance(project["strategies"][strategy], list), "expected quote list")
    require(strategy == "local" or project["strategies"][strategy], "unpriced strategy")
    require(strategy != "local" or not project["strategies"][strategy], "local must be free")
    selected = {key for _, key, _ in timeline(project, cut)}
    used = sum(credits(v) for v in project["spent"].values())
    cap = credits(project["budget"])
    low = high = 0
    jobs = {}
    seen = set()
    for quote in project["strategies"][strategy]:
        group = quote["shots"]
        require(isinstance(group, list) and group and len(set(group)) == len(group)
                and set(group) <= project["shots"].keys(), "invalid quote group")
        if not selected.intersection(group):
            continue
        require(not seen.intersection(group), "duplicate shot charge")
        seen.update(group)
        require(isinstance(quote["range"], list), "expected a price range")
        lo, hi = map(credits, quote["range"])
        require(lo <= hi, "reversed estimate")
        low += lo
        high += hi
        # A bundle cannot authorize a single member, even for a shorter edit.
        if len(group) == 1 and lo == hi:
            key = group[0]
            for field in ("provider", "model", "resolution"):
                require(isinstance(quote.get(field), str) and quote[field].strip(),
                        f"missing {field} for {key}")
            job = dict(brief=project["brief"], cut=cut, strategy=strategy, unit=project["unit"], budget=cap,
                       spent=used, shot=project["shots"][key], quote=quote)
            raw = json.dumps(job, sort_keys=True, allow_nan=False).encode()
            jobs[key] = (hashlib.sha256(raw).hexdigest()[:16], job)
    if strategy != "local" and not seen:
        status = "no applicable quote"
    elif high + used > cap:
        status = "over cap at upper bound"
    elif not seen:
        status = "local only"
    elif jobs.keys() != seen:
        status = "needs exact per-shot quotes"
    else:
        status = "needs approval"
    return dict(low=low, high=high, used=used, cap=cap, status=status, jobs=jobs)


def handoff(plan, approvals):
    require(plan["status"] == "needs approval", plan["status"])
    expected = {f"{key}={token}" for key, (token, _) in plan["jobs"].items()}
    require(set(approvals) == expected and len(approvals) == len(expected),
            "missing, duplicate or stale approval")
    return {"approvals": approvals, "jobs": [job for _, job in plan["jobs"].values()],
            "total_including_spent": plan["used"] + plan["high"]}


def run_finch(args):
    try:
        project = json.loads(args.project.read_text(encoding="utf-8"))
        require(not (args.handoff and args.preview), "choose preview or handoff")
        require(bool(args.approve) == bool(args.handoff), "pair --approve with --handoff")
        require(not args.handoff or (args.strategy and args.cut), "select a cut and strategy")
        require(not args.preview or (args.cut and not args.strategy),
                "preview needs --cut and always uses local media, omit --strategy")
        require(project["cuts"] and project["strategies"], "missing cuts or strategies")
        print(project["brief"])
        for cut in [args.cut] if args.cut else project["cuts"]:
            shots = timeline(project, cut)
            print(f"\n{cut} ({sum(s['seconds'] for _, _, s in shots):g}s)")
            for start, key, shot in shots:
                print(f"  {start:5.2f}s  {key}: {shot['action']} [{shot.get('source', 'card')}]")
            for name in [args.strategy] if args.strategy else project["strategies"]:
                plan = estimate(project, cut, name)
                cost = f"+{plan['low']}–{plan['high']}"
                if plan["status"] == "no applicable quote":
                    cost = "unknown"
                print(f"  {name}: {cost} {project['unit']}, "
                      f"spent {plan['used']}, cap {plan['cap']} ({plan['status']})")
                if plan["status"] == "needs approval":
                    for key, (token, job) in plan["jobs"].items():
                        print(f"    {key}={token} {json.dumps(job['quote'])}")
        if args.handoff:
            receipt = handoff(plan, args.approve)
            with args.handoff.open("x", encoding="utf-8") as out:
                json.dump(receipt, out, indent=2)
        if args.preview:
            from finishvideo.finch_render import preview

            preview(shots, args.media or args.project.parent, args.preview)
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit(f"error: {exc}") from exc
