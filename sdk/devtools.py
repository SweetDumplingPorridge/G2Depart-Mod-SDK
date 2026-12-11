"""Run the SDK's R72 developer checks against isolated game candidates."""

import argparse
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
TOOLS = {
    "research-budget": ("r72_research_budget_probe.py", "Research transaction balance and repeat-purchase checks"),
    "research-popup": ("r72_research_popup_probe.py", "Native research dropdown and weapon-switch checks"),
    "legacy-magazine": ("r72_smg_save_probe.py", "Legacy SMG magazine migration through a save/reload"),
}
INSTRUMENTED = ("research-budget", "research-popup")
VERIFY_TOOLS = {
    "ai-ammo-save": ("r72_ai_ammo_runtime_readback.py", "Offline Heavy XL teammate ammo snapshot readback (verify only)"),
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debug", action="store_true", help="enable the developer tool entry point")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="list the available probes")
    run = commands.add_parser("run", help="run a probe in the isolated game")
    run.add_argument("tool", choices=TOOLS)
    run.add_argument("candidate", type=Path)
    run.add_argument("--points", type=int, choices=(4999, 5000, 10000), help="run one research-budget case")
    build = commands.add_parser("build", help="build an instrumented debug overlay")
    build.add_argument("tool", choices=INSTRUMENTED)
    build.add_argument("output", type=Path)
    verify = commands.add_parser("verify", help="recheck an existing verification folder")
    verify.add_argument("tool", choices=tuple(INSTRUMENTED) + tuple(VERIFY_TOOLS))
    verify.add_argument("scenario", type=Path)
    options = parser.parse_args(argv)

    if not options.debug:
        parser.error("Developer tools are disabled. Pass --debug before the command to enable them.")
    if options.action == "list":
        for name, (_, description) in {**TOOLS, **VERIFY_TOOLS}.items():
            print(f"{name}: {description}")
        return 0

    if options.action == "verify" and options.tool in VERIFY_TOOLS:
        script, _ = VERIFY_TOOLS[options.tool]
        command = [sys.executable, "-B", str(ROOT / "scripts" / script)]
        command.append(str(options.scenario.resolve()))
        return subprocess.run(command, cwd=ROOT, check=False).returncode

    script, _ = TOOLS[options.tool]
    command = [sys.executable, "-B", str(ROOT / "scripts" / script)]
    if options.action == "build":
        command += ["--output", str(options.output.resolve())]
        if options.tool == "research-popup":
            command.append("--switch-weapon")
    elif options.action == "verify":
        command += ["--verify-run", str(options.scenario.resolve())]
    else:
        if options.points is not None and options.tool != "research-budget":
            parser.error("--points is only available for research-budget")
        if options.tool in INSTRUMENTED:
            command.append("--run")
        command.append(str(options.candidate.resolve()))
        if options.points is not None:
            command += ["--points", str(options.points)]

    return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
