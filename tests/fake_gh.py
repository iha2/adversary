#!/usr/bin/env python3
"""Fake gh: answers from $FAKE_GH_DIR. Each call pops the next scenario state if `seq` exists."""
import json, os, sys
d = os.environ["FAKE_GH_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(args) + "\n")
def load(name):
    with open(os.path.join(d, name)) as f:
        return f.read()
step = 0
cp = os.path.join(d, "step")
if os.path.exists(cp):
    step = int(open(cp).read())
def pick(name):
    p = os.path.join(d, f"{name}.{step}.json")
    return load(os.path.basename(p)) if os.path.exists(p) else load(f"{name}.json")
if args[:2] == ["pr", "view"]:
    print(pick("view"))
    if os.path.exists(os.path.join(d, "advance")):
        open(cp, "w").write(str(step + 1))
elif args[:2] == ["pr", "checks"]:
    print(pick("checks")); sys.exit(int(os.environ.get("FAKE_CHECKS_EXIT", "0")))
elif args[:2] == ["api", "graphql"]:
    q = next(a for a in args if a.startswith("query="))
    print(pick("threads") if "reviewThreads" in q else '{"data":{}}')
elif args[:2] == ["api", "user"]:
    print("adv-bot")
elif args[:2] == ["issue", "view"]:
    print(load("issue.json"))
elif args[:2] == ["pr", "comment"]:
    pass
else:
    sys.stderr.write("fake gh: unknown " + " ".join(args)); sys.exit(1)
