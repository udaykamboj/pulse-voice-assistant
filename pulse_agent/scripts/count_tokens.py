import argparse
from pathlib import Path
from common import tokens, ENCODING

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    for name in args.files:
        print(f"{name}: {tokens(Path(name).read_text())} tokens ({ENCODING})")
