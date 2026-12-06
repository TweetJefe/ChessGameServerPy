"""Regenerate new MatchDraft fixtures from the frozen Java classes (JDK 21+)."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--java-home",
        type=Path,
        default=Path(os.environ["JAVA_HOME"]) if os.environ.get("JAVA_HOME") else None,
    )
    args = parser.parse_args()
    suffix = ".exe" if os.name == "nt" else ""

    def exe(name):
        return str(args.java_home / "bin" / (name + suffix)) if args.java_home else name

    classes = ROOT / ".migration/java-baseline/engine/build/classes/java/main"
    output = ROOT / ".migration/draft-fixture-runner"
    output.mkdir(parents=True, exist_ok=True)
    source = output / "JavaDraftFixtureRunner.java"
    shutil.copyfile(ROOT / "tools/migration/java/java_draft_fixture_runner.java", source)
    subprocess.run(
        [exe("javac"), "-encoding", "UTF-8", "-cp", str(classes), "-d", str(output), str(source)],
        check=True,
    )
    result = subprocess.run(
        [
            exe("java"),
            "-cp",
            os.pathsep.join(map(str, (output, classes))),
            "JavaDraftFixtureRunner",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    (ROOT / "tests/fixtures/java_draft_commands.ndjson").write_text(result.stdout, encoding="utf-8")


if __name__ == "__main__":
    main()
