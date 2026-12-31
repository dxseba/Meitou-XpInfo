"""Run GutenStructure's Meitou checker on this port's actual project and manifest."""
import json
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
tools = root.parent / "checker"
sys.path.insert(0, str(tools))
from scripts import meitou_compat as compat

out = root.parent / "results"
cache = root.parent / "releases"
tool = root.parent / "refcheck/RefCheck.dll"
mods = []
for manifest in sorted([*root.glob("mods/*/meitou.json"), *root.glob("*/meitou.json")]):
    folder = manifest.parent
    if folder.name == "Brutality" and (root / "Brutality.Stock").is_dir():
        continue  # legacy engine project, not the Workshop build
    text = re.sub(r"^\s*//.*$", "", manifest.read_text("utf-8-sig"), flags=re.M)
    info = json.loads(text)
    project, = folder.glob("*.csproj")
    mod = compat.Mod(folder.name, manifest, info.get("gameVersion", ""))
    target = root.parent / "built" / mod.folder
    subprocess.run(["dotnet", "build", str(project), "-c", "Release", "--no-dependencies",
                    "-o", str(target), "-p:NuGetAudit=false"], check=True)
    mod.assemblies = [target / name for name in info["assemblies"]]
    if not mod.assemblies or not all(a.is_file() for a in mod.assemblies):
        raise RuntimeError(f"Missing declared DLL for {manifest}")
    mods.append(mod)
if not mods:
    raise RuntimeError("No mod projects found")

full, nightly = compat.parse_tags(compat.remote_tags(compat.MEITOU))
if not full:
    raise RuntimeError("No Meitou releases found")
checks, apis, unavailable = [], {}, []
for kind, version in compat.targets(full, nightly, [m.game_version for m in mods]):
    try:
        folder = compat.download(version, cache)
    except (OSError, ValueError, compat.zipfile.BadZipFile) as exc:
        unavailable.append((kind, f"Could not check {version.tag}: {exc}"))
        continue
    apis[version.tag] = compat.api_version(tool, folder)
    for name, assembly in compat.assemblies(mods, [], version):
        missing, stamps = compat.refcheck(tool, assembly, folder)
        checks.append(compat.Check(version.tag, kind, name, missing, stamps))
admitted = {m.folder: (r.tag if (r := compat.newest_admitted(full, m.game_version)) else None) for m in mods}
outcome = compat.decide(mods, checks, full[-1], apis, admitted)
for kind, message in unavailable:
    outcome["warnings" if kind == "nightly" else "issues"].append(message)
if not checks:
    outcome["issues"].append("No assembly could be checked.")
for name in outcome["lifts"]:
    outcome["warnings"].append(f"Review the upper version limit for {name} manually.")
outcome["lifts"] = {}
compat.write(out, root, mods, checks, outcome, full[-1], [])
print("\n".join(compat.checks_table(checks) + compat.summary(outcome)))
