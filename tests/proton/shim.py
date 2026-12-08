"""A stand-in Python for the proton hook lines' tests (test_proton_e2e.py).

A wrapper named python, python3 or py (py.cmd on Windows, for pwsh) starts
  <real python> -I -S shim.py <the wrapper's path> <the arguments it got>
and this does what PROTON_SHIM_<NAME> (PYTHON, PYTHON3 or PY) or else
PROTON_SHIM says:
  real       run as Python would (-c code, or a script and its arguments),
             with sys.executable the wrapper, as the launchers' probe expects
  py38       the same, as Python 3.8.10
  py2        refuse -I, as Python 2 does
  store      fail as the Windows Store alias does: no output, exit 9009
  noruntime  fail as py does with no Python installed
  out        answer the probe; for a script, print the bytes PROTON_SHIM_OUT
             (hex) and exit with PROTON_SHIM_RC (default 0)
  stdin      answer the probe; for a script, copy stdin to the file
             PROTON_SHIM_STDIN and print nothing
Every start is logged ("<name> <mode> <arguments>") to the file
PROTON_SHIM_LOG, if set.
"""

import os
import runpy
import sys


def main():
    wrapper, args = sys.argv[1], sys.argv[2:]
    # py-runtime/python is the Python a py wrapper reports, as py -3 reports
    # the python.exe it starts; it stands in for py.
    runtime = os.path.basename(os.path.dirname(wrapper)) == "py-runtime"
    name = "py" if runtime else os.path.splitext(os.path.basename(wrapper))[0]
    mode = os.environ.get("PROTON_SHIM_" + name.upper()) or os.environ.get("PROTON_SHIM", "real")
    log = os.environ.get("PROTON_SHIM_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write("%s %s %s\n" % (name, mode, " ".join(args)))
    if mode == "py2" and "-I" in args:
        sys.stderr.write("Unknown option: -I\n")
        return 2
    if mode == "store":
        return 9009
    if mode == "noruntime":
        sys.stderr.write("No suitable Python runtime found\n")
        return 103
    while args and args[0] in ("-3", "-I", "-S", "-X"):
        args = args[2:] if args[0] == "-X" else args[1:]
    if not args:
        return 2
    if mode == "py38":
        sys.version_info = (3, 8, 10, "final", 0)
    sys.executable = wrapper
    if name == "py" and not runtime and not wrapper.lower().endswith(".cmd"):
        sys.executable = os.path.join(os.path.dirname(wrapper), "py-runtime", "python")
    if args[0] == "-c":
        sys.argv = ["-c"] + args[2:]
        exec(args[1], {"__name__": "__main__"})
        return 0
    if mode == "out":
        sys.stdout.buffer.write(bytes.fromhex(os.environ.get("PROTON_SHIM_OUT", "")))
        sys.stdout.buffer.flush()
        return int(os.environ.get("PROTON_SHIM_RC", "0"))
    if mode == "stdin":
        with open(os.environ["PROTON_SHIM_STDIN"], "wb") as f:
            f.write(sys.stdin.buffer.read())
        return 0
    sys.argv = args
    runpy.run_path(args[0], run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
