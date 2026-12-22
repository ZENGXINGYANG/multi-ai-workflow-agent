"""Offline regression entry point. Fail even if an attempted socket operation is caught."""
from pathlib import Path
import sys
import unittest


def main():
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    blocked = []

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto",
                     "socket.bind", "socket.gethostbyname", "socket.sendmsg"):
            blocked.append(event)
            raise RuntimeError("Network access disabled for regression tests")

    sys.addaudithook(guard)
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print("Network attempts:", len(blocked))
    return int(bool(blocked) or not result.wasSuccessful() or not result.testsRun)


if __name__ == "__main__":
    raise SystemExit(main())
