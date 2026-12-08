"""Offline library for local models and coding agents: a command line and MCP tool servers."""

import os
import sys

__version__ = "0.1.0"


def load_numpy():
    """numpy, loaded on first use with one OpenBLAS thread.

    OpenBLAS (under numpy) reserves memory for every CPU thread when it loads: about 500 MB of committed memory per
    process on a 16-thread CPU, in the command line and in each MCP server, which do no large matrix work. The
    variable is removed again after the import, so the programs they start (the compute kernel, a project's tests,
    the user's scripts) get the machine's default. A value set by the user is kept as it is. numpy is not imported
    at start-up, since a keyword search does not need it and the import takes about a tenth of a second.
    """
    if "numpy" not in sys.modules and "OPENBLAS_NUM_THREADS" not in os.environ:
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        try:
            import numpy  # noqa: F401
        finally:
            del os.environ["OPENBLAS_NUM_THREADS"]
    import numpy

    return numpy
