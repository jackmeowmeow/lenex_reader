#!/usr/bin/env python3
"""Export every event in a LENEX meet into a separate Italian Wikipedia draft."""

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from wikipedia_export import export_pages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Plain XML LENEX file (.xml or .lef)")
    parser.add_argument("--output", default="wiki_pages", help="Output directory (default: wiki_pages)")
    parser.add_argument("--config", help="JSON with article metadata, name mappings and source URLs")
    parser.add_argument("--competition-title", help="Italian competition page title")
    parser.add_argument("--source-url", help="Public official results URL used by all drafts")
    parser.add_argument("--overwrite", action="store_true", help="Replace generated files in the output directory")
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8")) if args.config else {}
        if not isinstance(config, dict):
            raise ValueError("Config must be a JSON object.")
        if args.competition_title:
            config["competition_title"] = args.competition_title
        if args.source_url:
            config["source_url"] = args.source_url
        report, _ = export_pages(args.input, args.output, config, args.overwrite)
    except (OSError, ValueError, ET.ParseError, KeyError, TypeError) as error:
        print(f"Export failed: {error}", file=sys.stderr)
        return 1
    print(f'Exported {report["page_count"]} event pages from {report["round_count"]} rounds '
          f'and {report["result_count"]} results to {args.output}.')
    print("See index.html and review_report.json. No Wikipedia pages were published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
