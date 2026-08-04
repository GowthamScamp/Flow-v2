"""
PyInstaller entry point.

Deliberately a top-level script that does nothing but delegate. Pointing
PyInstaller straight at ``app/server.py`` runs that file as ``__main__``, which
detaches it from the ``app`` package and makes every relative import inside it
(``from .main import app``) fail with "attempted relative import with no known
parent package". Importing through the package here keeps ``app`` a real package
in the frozen build, exactly as it is from a checkout.
"""

from __future__ import annotations

import multiprocessing
import sys

if __name__ == "__main__":
    # Required before importing the application: killable PDF extraction uses a
    # spawned worker, and frozen Windows children must be intercepted before
    # they can parse the server's command-line arguments again.
    multiprocessing.freeze_support()
    from app.server import main

    sys.exit(main())
