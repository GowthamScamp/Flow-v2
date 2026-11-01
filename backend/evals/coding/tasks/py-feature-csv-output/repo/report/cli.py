import argparse

from report.models import load_rows
from report.render import render_text


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    args = parser.parse_args(argv)
    print(render_text(load_rows(args.path)))
    return 0
