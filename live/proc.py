"""Child processes, started the same way on Windows and Linux."""
from __future__ import annotations

import os
import subprocess
from typing import Any

WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000


_job: Any = None


def _job_that_dies_with_us() -> Any:
    """A Windows job object set to kill its members when the last handle to it closes.

    Windows has no gentle way to end a process from outside: every stop is a hard kill, and a
    hard-killed hub would leave MediaMTX and ffmpeg sending the stream with nothing watching them.
    Children placed in this job end when the hub ends, however it ends.
    """
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]  # fmt: skip

    class Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_ulonglong * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]  # fmt: skip

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise OSError(ctypes.get_last_error(), "could not create the job object that ties children to the hub")
    return kernel32, job


def spawn(command: list[str], **options: Any) -> subprocess.Popen[Any]:
    """Start a child that opens no console window and does not get the terminal's Ctrl+C.

    Ctrl+C must reach the hub only, so that it can stop the children in order.
    """
    if not WINDOWS:
        options["process_group"] = 0
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, **options)
    global _job
    options["creationflags"] = NO_WINDOW
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, **options)
    if _job is None:
        _job = _job_that_dies_with_us()
    kernel32, job = _job
    kernel32.AssignProcessToJobObject(job, int(process._handle))  # type: ignore[attr-defined]
    return process


def stop(process: subprocess.Popen[Any], grace: float = 5.0) -> None:
    process.terminate()
    try:
        process.wait(grace)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
