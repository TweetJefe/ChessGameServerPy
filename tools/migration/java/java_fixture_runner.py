"""Regenerate oracle fixtures without changing frozen Java sources (JDK 21+)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--java-home",
        type=Path,
        default=Path(os.environ["JAVA_HOME"]) if os.environ.get("JAVA_HOME") else None,
    )
    args = parser.parse_args()
    suffix = ".exe" if os.name == "nt" else ""

    def exe(name: str) -> str:
        return str(args.java_home / "bin" / (name + suffix)) if args.java_home else name

    baseline = ROOT / ".migration/java-baseline"
    classes = baseline / "engine/build/classes/java/main"
    if not classes.is_dir():
        raise SystemExit("Compile frozen engine first: gradlew :engine:classes (JDK 21+)")
    output = ROOT / ".migration/fixture-runner"
    output.mkdir(parents=True, exist_ok=True)
    source = output / "JavaFixtureRunner.java"
    shutil.copyfile(ROOT / "tools/migration/java/java_fixture_runner.java", source)
    subprocess.run([exe("javac"), "-cp", str(classes), "-d", str(output), str(source)], check=True)
    result = subprocess.run(
        [exe("java"), "-cp", os.pathsep.join(map(str, (output, classes))), "JavaFixtureRunner"],
        check=True,
        capture_output=True,
        text=True,
    )
    (ROOT / "tests/fixtures/java_moba_commands.ndjson").write_text(result.stdout, encoding="utf-8")


if __name__ == "__main__":
    main()
