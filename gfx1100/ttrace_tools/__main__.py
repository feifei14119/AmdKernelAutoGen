"""Read existing profiler output without running the target."""
import argparse
import json
from pathlib import Path

from . import analyze, decode, parse_att_directory
from .decoder import read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--summary", action="store_true", help="aggregate all dispatches")
    mode.add_argument("--causal", action="store_true", help="estimate per-wave stall chains")
    parser.add_argument("--edges", type=Path, help="JSON array of dependencies in PC coordinates")
    parser.add_argument("--profile", choices=["gfx11"], help="infer possible wait-counter dependencies")
    parser.add_argument("--details", action="store_true", help="include each node and incoming edges")
    args = parser.parse_args()
    if not args.causal and (args.profile or args.edges or args.details):
        parser.error("--profile, --edges and --details require --causal")
    result = (parse_att_directory if args.summary else decode)(args.directory)
    if args.causal:
        edges = read(args.edges) if args.edges else []
        if not isinstance(edges, list) or any(not isinstance(e, dict)
                                               or not {"producer", "consumer", "kind"} <= e.keys()
                                               for e in edges):
            parser.error("--edges expects a list of producer, consumer and kind records")
        result = analyze(result, edges=edges, profile=args.profile, details=args.details)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
