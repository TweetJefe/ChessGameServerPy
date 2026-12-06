"""Regenerate final five heroes fixtures from the frozen executable Java baseline (JDK 21+)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java-home", type=Path, default=os.environ.get("JAVA_HOME"))
    args = parser.parse_args()
    suffix = ".exe" if os.name == "nt" else ""

    def exe(name: str) -> str:
        return str(Path(args.java_home) / "bin" / (name + suffix)) if args.java_home else name

    classes = ROOT / ".migration/java-baseline/engine/build/classes/java/main"
    if not classes.is_dir():
        raise SystemExit("Compile frozen engine first: gradlew :engine:classes (JDK 21+)")
    output = ROOT / ".migration/final_five-fixture-runner"
    output.mkdir(parents=True, exist_ok=True)
    source = output / "JavaFinalFiveFixtureRunner.java"
    shutil.copyfile(ROOT / "tools/migration/java/java_final_five_fixture_runner.java", source)
    subprocess.run(
        [exe("javac"), "-encoding", "UTF-8", "-cp", str(classes), "-d", str(output), str(source)],
        check=True,
    )
    result = subprocess.run(
        [
            exe("java"),
            "-cp",
            os.pathsep.join(map(str, (output, classes))),
            "JavaFinalFiveFixtureRunner",
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(result.stderr)
    again = subprocess.run(
        [
            exe("java"),
            "-cp",
            os.pathsep.join(map(str, (output, classes))),
            "JavaFinalFiveFixtureRunner",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.stderr:
        print(result.stderr, end="")
    if again.stderr != result.stderr:
        raise SystemExit("Fresh JVM diagnostic observations differ")
    if again.stdout != result.stdout:
        raise SystemExit("Fresh JVM observations differ")
    (ROOT / "tests/fixtures/final_five_java_commands.ndjson").write_text(
        result.stdout, encoding="utf-8"
    )


if __name__ == "__main__":
    main()
