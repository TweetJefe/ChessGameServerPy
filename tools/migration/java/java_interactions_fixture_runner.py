"""Обновить адресные взаимодействия из frozen Java oracle; сравнить байты двух новых JVM."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import time
from collections import Counter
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
    output = ROOT / ".migration/interactions-fixture-runner"
    output.mkdir(parents=True, exist_ok=True)
    source = output / "JavaInteractionsFixtureRunner.java"
    helper = output / "JavaFinalFiveFixtureRunner.java"
    shutil.copyfile(ROOT / "tools/migration/java/java_final_five_fixture_runner.java", helper)
    shutil.copyfile(ROOT / "tools/migration/java/java_interactions_fixture_runner.java", source)
    subprocess.run(
        [
            exe("javac"),
            "-encoding",
            "UTF-8",
            "-cp",
            str(classes),
            "-d",
            str(output),
            str(helper),
            str(source),
        ],
        check=True,
    )
    command = [
        exe("java"),
        "-Dfile.encoding=UTF-8",
        "-cp",
        os.pathsep.join(map(str, (output, classes))),
        "JavaInteractionsFixtureRunner",
    ]
    runs = []
    seconds = []
    for _ in range(2):
        started = time.monotonic()
        result = subprocess.run(command, capture_output=True, check=False, timeout=90)
        seconds.append(round(time.monotonic() - started, 3))
        if result.returncode or result.stderr:
            raise SystemExit(result.stderr.decode("utf-8", errors="replace"))
        runs.append(result.stdout)
    if runs[0] != runs[1]:
        raise SystemExit("Fresh JVM stdout bytes differ")
    rows = [json.loads(line) for line in runs[0].decode("utf-8").splitlines()]
    if any(str(row["code"]).startswith("JAVA_EXCEPTION") for row in rows):
        raise SystemExit("Oracle contains exception observations")
    fixture = ROOT / "tests/fixtures/interactions_java_commands.ndjson"
    fixture.write_bytes(runs[0])
    print(
        json.dumps(
            {
                "fresh_jvms": 2,
                "stdout_byte_identical": True,
                "stderr_empty": True,
                "jvm_seconds": seconds,
                "sha256": hashlib.sha256(runs[0]).hexdigest(),
                "scenarios": len({row["scenario"] for row in rows}),
                "observations": len(rows),
                "accepted": sum(row["accepted"] is True for row in rows),
                "rejected": dict(Counter(row["code"] for row in rows if row["accepted"] is False)),
            }
        )
    )


if __name__ == "__main__":
    main()
