import argparse

from . import settings
from .catalog.service import warm_up


def main() -> None:
    argparse.ArgumentParser().parse_args()
    if settings.DEBUG:
        warm_up()


if __name__ == "__main__":
    main()
