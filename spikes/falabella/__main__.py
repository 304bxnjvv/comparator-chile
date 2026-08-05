import argparse
import sys

from spikes.falabella import runner

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--products-per-category", type=int, default=2, choices=[1, 2])
    parser.add_argument("--delay-seconds", type=float, default=2)
    parser.add_argument("--timeout-seconds", type=int, default=15, choices=range(5, 31))
    parser.add_argument("--json-output", default="docs/reports/mp-02-falabella.json")
    parser.add_argument("--markdown-output", default="docs/reports/mp-02-falabella.md")
    args = parser.parse_args()
    sys.exit(runner.run(args))
