#!/usr/bin/env python3
"""Keep the README's code blocks IDENTICAL to the tested solution files.

In README.md a marker  <!--file stage-3/main.tf-->  must be followed by a code fence. The fence's content is the file
solutions/stage-3/main.tf, byte for byte. That way what a learner copies is exactly what CI ran.

  python3 tests/sync-readme.py --write    fill every marked fence from the files
  python3 tests/sync-readme.py --check    fail (exit 1) if any fence differs from its file   (selftest runs this)
"""
import re, sys, pathlib

root = pathlib.Path(__file__).resolve().parent.parent
readme = root / "README.md"
solutions = root / "solutions"
lines = readme.read_text(encoding="utf-8").split("\n")
out, i, bad, n = [], 0, [], 0
while i < len(lines):
    line = lines[i]
    out.append(line)
    m = re.fullmatch(r"<!--file (\S+)-->", line.strip())
    i += 1
    if not m:
        continue
    f = solutions / m.group(1)
    if not f.is_file():
        bad.append(f"{m.group(1)}: no such solution file")
        continue
    if i >= len(lines) or not lines[i].startswith("```"):
        bad.append(f"{m.group(1)}: the marker must be followed by a code fence")
        continue
    opening = lines[i]
    j = i + 1
    while j < len(lines) and lines[j].strip() != "```":
        j += 1
    current = "\n".join(lines[i + 1:j])
    wanted = f.read_text(encoding="utf-8").rstrip("\n")
    n += 1
    if current != wanted:
        bad.append(f"{m.group(1)}: the README block differs from the file")
    out.append(opening)
    out.extend(wanted.split("\n"))
    out.append("```")
    i = j + 1
if "--write" in sys.argv:
    readme.write_text("\n".join(out), encoding="utf-8")
    print(f"synced {n} code blocks from solutions/")
    sys.exit(1 if [b for b in bad if "no such" in b or "followed" in b] else 0)
if bad:
    print("README is out of sync with solutions/:")
    for b in bad:
        print("  ✖", b)
    print("fix:  python3 cloud-native-ops/projects/infra-factory/tests/sync-readme.py --write")
    sys.exit(1)
print(f"README code blocks match solutions/ ({n} blocks)")
