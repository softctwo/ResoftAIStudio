"""Run the installed model against the controlled taxonomy only."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import delta_reuse, local_model, reuse_patterns as library, runtime  # noqa: E402


def main():
    p = runtime.start()
    try:
        status = local_model.status()
        if not status["available"]:
            raise SystemExit(status["reason"])
        options = [
            dict(cause=name, checks=["mandatory"] if name == "人工调整" else ["proof", "rollup"])
            for name in list(library.PATTERNS)[:4]
        ]
        reply = delta_reuse.prioritize(options, True)
        print(status["model"], reply)
        assert reply["first"] in {v["cause"] for v in options} and not reply["warning"]
    finally:
        if p:
            p.terminate()
            p.wait(timeout=12)


if __name__ == "__main__":
    main()
