"""Read-only Studio-host probes. Never treat these as remote ComfyUI metrics."""
import csv
import ctypes as C
import io
import os
import shutil
import subprocess


class WindowsMemory:
    def __init__(self):
        if os.name != "nt":
            raise OSError("Windows counters unavailable on this host")
        self.pdh = C.WinDLL("pdh")
        self.query = C.c_void_p()
        self.counters = {}
        signatures = {
            "PdhOpenQueryW": [C.c_wchar_p, C.c_size_t, C.POINTER(C.c_void_p)],
            "PdhAddEnglishCounterW": [C.c_void_p, C.c_wchar_p, C.c_size_t, C.POINTER(C.c_void_p)],
            "PdhCollectQueryData": [C.c_void_p],
            "PdhCloseQuery": [C.c_void_p],
            "PdhGetFormattedCounterArrayW": [C.c_void_p, C.c_uint32, C.POINTER(C.c_uint32), C.POINTER(C.c_uint32), C.c_void_p],
        }
        for name, args in signatures.items():
            fn = getattr(self.pdh, name)
            fn.argtypes, fn.restype = args, C.c_uint32
        try:
            self.check(self.pdh.PdhOpenQueryW(None, 0, C.byref(self.query)))
            for key, counter in (("dedicated_bytes", "Dedicated Usage"), ("shared_bytes", "Shared Usage")):
                handle = C.c_void_p()
                self.check(self.pdh.PdhAddEnglishCounterW(self.query, "\\GPU Adapter Memory(*)\\" + counter, 0, C.byref(handle)))
                self.counters[key] = handle
            self.check(self.pdh.PdhCollectQueryData(self.query))
        except Exception:
            self.close()
            raise

    @staticmethod
    def check(code):
        if code:
            raise OSError(f"Windows PDH: 0x{code:08x}")

    def sample(self):
        class Value(C.Structure):
            # PDH_FMT_LARGE selects the 64-bit member of the aligned union.
            _fields_ = [("status", C.c_uint32), ("value", C.c_int64)]
        class Item(C.Structure):
            _fields_ = [("name", C.c_wchar_p), ("value", Value)]
        self.check(self.pdh.PdhCollectQueryData(self.query))
        adapters = {}
        for key, handle in self.counters.items():
            size, count = C.c_uint32(), C.c_uint32()
            code = self.pdh.PdhGetFormattedCounterArrayW(handle, 0x400, C.byref(size), C.byref(count), None)
            if code != 0x800007D2 or not 0 < size.value < 4*1024*1024:
                raise OSError(f"GPU counters unavailable: 0x{code:08x}")
            buf = C.create_string_buffer(size.value)
            self.check(self.pdh.PdhGetFormattedCounterArrayW(handle, 0x400, C.byref(size), C.byref(count), buf))
            items = C.cast(buf, C.POINTER(Item))
            for i in range(count.value):
                item = items[i]
                adapters.setdefault(item.name, {})[key] = item.value.value if item.value.status in (0, 1) else None
        return adapters

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = C.c_void_p()


def ram():
    if os.name != "nt":
        raise OSError("Host RAM probe currently requires Windows")
    class Memory(C.Structure):
        _fields_ = [("length", C.c_uint32), ("load", C.c_uint32)] + [
            (key, C.c_uint64) for key in ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
    value = Memory()
    value.length = C.sizeof(value)
    if not C.windll.kernel32.GlobalMemoryStatusEx(C.byref(value)):
        raise OSError("GlobalMemoryStatusEx failed")
    return {"total_bytes": value.total, "available_bytes": value.available}


def nvidia():
    exe = shutil.which("nvidia-smi")
    if not exe:
        raise OSError("nvidia-smi not found")
    keys = "index,uuid,name,driver_version,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw,clocks.sm"
    result = subprocess.run([exe, "--query-gpu=" + keys, "--format=csv,noheader,nounits"],
        capture_output=True, timeout=2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise OSError(result.stderr.decode("utf-8", "replace")[:500])
    devices = []
    for row in csv.reader(io.StringIO(result.stdout.decode("utf-8", "replace"))):
        if len(row) != 11:
            continue
        values = [v.strip() for v in row]
        device = dict(zip(("index", "uuid", "name", "driver"), values[:4]))
        for key, value, scale in zip(("total_bytes", "used_bytes", "free_bytes", "utilization_percent", "temperature_c", "power_w", "sm_clock_mhz"), values[4:], (1048576,1048576,1048576,1,1,1,1)):
            try:
                device[key] = float(value)*scale
            except ValueError:
                device[key] = None
        devices.append(device)
    if not devices:
        raise OSError("No NVIDIA metrics returned")
    return devices
