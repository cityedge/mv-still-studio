"""Track a batch and its descendants in a Windows job, including detached child consoles."""
import ctypes
from ctypes import wintypes as w
from contextlib import contextmanager
import os
import socket
import subprocess
import _winapi


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
P = ctypes.POINTER
create_job = api(kernel, "CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
assign = api(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
in_job = api(kernel, "IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, P(w.BOOL))
query_job = api(kernel, "QueryInformationJobObject", w.BOOL, w.HANDLE, w.INT, w.LPVOID, w.DWORD, P(w.DWORD))
process_times = api(kernel, "GetProcessTimes", w.BOOL, w.HANDLE, *([P(w.FILETIME)] * 4))
resume = api(kernel, "ResumeThread", w.DWORD, w.HANDLE)
tcp_table = api(ctypes.WinDLL("iphlpapi"), "GetExtendedTcpTable", w.DWORD,
                w.LPVOID, P(w.DWORD), w.BOOL, w.ULONG, w.DWORD, w.ULONG)


def start(batch, log):
    # Assign the shell before it executes even its first line. Its lifetime can
    # be shorter than the service's when the batch uses START or another batch.
    job = create_job(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        exe = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")
        env = dict(os.environ, MV_STUDIO_BATCH=str(batch), MV_STUDIO_BATCH_LOG=str(log))
        # One expansion inside quotes also handles spaces, %, ! and & in filenames.
        cmd = r'cmd.exe /d /v:off /s /c ""%MV_STUDIO_BATCH%" <nul >"%MV_STUDIO_BATCH_LOG%" 2>&1"'
        process, thread, _, _ = _winapi.CreateProcess(
            exe, cmd, None, None, False, 0x4 | _winapi.CREATE_NO_WINDOW, env,
            str(batch.parent), subprocess.STARTUPINFO())  # CREATE_SUSPENDED
        try:
            if not assign(job, process) or resume(thread) == 0xffffffff:
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            _winapi.TerminateProcess(process, 1)
            raise
        finally:
            _winapi.CloseHandle(thread)
            _winapi.CloseHandle(process)
        return job
    except BaseException:
        _winapi.CloseHandle(job)
        raise


def active(job):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION ends with four DWORD counters.
    class Accounting(ctypes.Structure):
        _fields_ = [("times", ctypes.c_longlong * 4), ("faults", w.DWORD),
                    ("total", w.DWORD), ("active", w.DWORD), ("terminated", w.DWORD)]
    info = Accounting()
    if not query_job(job, 1, ctypes.byref(info), ctypes.sizeof(info), None):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.active


close_job = _winapi.CloseHandle


def listener_pids(host, port):
    """Read Windows' IPv4/IPv6 listener table for this address (including wildcard binds)."""
    ipv6 = ":" in host
    family = socket.AF_INET6 if ipv6 else socket.AF_INET
    wanted = socket.inet_pton(family, host)
    # MIB_TCPROW_OWNER_PID / MIB_TCP6ROW_OWNER_PID, in the SDK field order.
    addr_offset, port_offset, pid_offset, stride = (0, 20, 52, 56) if ipv6 else (4, 8, 20, 24)
    size = w.DWORD()
    while True:
        data = ctypes.create_string_buffer(size.value)
        code = tcp_table(data, ctypes.byref(size), False, family, 3, 0)  # OWNER_PID_LISTENER
        if code != 122:  # ERROR_INSUFFICIENT_BUFFER, also possible if table grows
            break
    if code:
        raise ctypes.WinError(code)
    raw = data.raw
    pids = set()
    for i in range(int.from_bytes(raw[:4], "little")):
        row = memoryview(raw)[4+i*stride:4+(i+1)*stride]
        addr = bytes(row[addr_offset:addr_offset+len(wanted)])
        if addr in (wanted, bytes(len(wanted))) and int.from_bytes(row[port_offset:port_offset+2], "big") == port:
            pids.add(int.from_bytes(row[pid_offset:pid_offset+4], "little"))
    return pids


def serving_pids(peer, port):
    pids = listener_pids(peer, port)
    if ":" not in peer and not pids:
        pids = listener_pids("::ffff:" + peer, port)
    return pids


@contextmanager
def owned_process(job, pids, saved, for_stop=False):
    handle = None
    pid = next(iter(pids)) if len(pids) == 1 else None
    if pid and (job or saved.get("pid") == pid):
        rights = 0x1000 | 0x100000  # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        try:
            handle = _winapi.OpenProcess(rights | int(for_stop), False, pid)
        except (PermissionError, ProcessLookupError):
            pass
        except OSError as exc:
            if exc.winerror != 87:  # process exited before OpenProcess
                raise
    try:
        belongs = w.BOOL()
        if handle and job and not in_job(handle, job, ctypes.byref(belongs)):
            raise ctypes.WinError(ctypes.get_last_error())
        identity = {}
        if handle:
            times = [w.FILETIME() for _ in range(4)]
            if not process_times(handle, *(ctypes.byref(t) for t in times)):
                raise ctypes.WinError(ctypes.get_last_error())
            identity = {"pid": pid, "created": times[0].dwHighDateTime << 32 | times[0].dwLowDateTime}
        owned = handle and (belongs.value or identity == saved)
        yield (handle, identity) if owned else (None, {})
    finally:
        if handle:
            _winapi.CloseHandle(handle)


def stop(handle):
    # The pinned handle always names the same process, even if Windows recycles its PID.
    _winapi.TerminateProcess(handle, 0)
    if _winapi.WaitForSingleObject(handle, 5000) != 0:
        raise ValueError("終了を確認できませんでした / Process exit could not be confirmed")
