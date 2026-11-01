import argparse

from report.models import load_rows
from report.render import render_csv, render_text


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--format", choices=["text", "csv"], default="text")
    args = parser.parse_args(argv)
    render = render_csv if args.format == "csv" else render_text
    print(render(load_rows(args.path)))
    return 0
