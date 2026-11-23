"""Optional process-local OCR scheduling on hybrid Windows CPUs."""
from contextlib import contextmanager
import ctypes
import struct
import sys


def _performance_core_mask(kernel, allowed, minimum_cores):
    size = ctypes.c_ulong()
    kernel.GetSystemCpuSetInformation(None, 0, ctypes.byref(size), None, 0)
    if not size.value:
        return 0
    buffer = ctypes.create_string_buffer(size.value)
    if not kernel.GetSystemCpuSetInformation(buffer, size, ctypes.byref(size), None, 0):
        return 0
    offset = 0
    classes = {}
    while offset + 8 <= size.value:
        length, kind = struct.unpack_from("<II", buffer, offset)
        if length < 8 or offset + length > size.value:
            return 0
        if kind == 0 and length >= 20:
            group, logical, physical, _, _, efficiency = struct.unpack_from("<HBBBBB", buffer, offset + 12)
            if group != 0:
                return 0
            if logical < ctypes.sizeof(ctypes.c_size_t) * 8 and allowed & (1 << logical):
                cores = classes.setdefault(efficiency, {})
                cores[physical] = cores.get(physical, 0) | (1 << logical)
        offset += length
    if len(classes) < 2:
        return 0
    cores = classes[max(classes)]
    return sum(cores.values()) if len(cores) >= minimum_cores else 0


@contextmanager
def prefer_performance_cores(minimum_cores):
    """Yield the selected Windows logical CPU count, or zero on normal scheduling."""
    if sys.platform != "win32":
        yield 0
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if not hasattr(kernel, "GetSystemCpuSetInformation"):
        yield 0
        return
    kernel.GetSystemCpuSetInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
        ctypes.c_void_p, ctypes.c_ulong,
    ]
    mask_ptr = ctypes.POINTER(ctypes.c_size_t)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.GetProcessAffinityMask.argtypes = [ctypes.c_void_p, mask_ptr, mask_ptr]
    kernel.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    process = kernel.GetCurrentProcess()
    allowed, system = ctypes.c_size_t(), ctypes.c_size_t()
    selected = 0
    if kernel.GetProcessAffinityMask(process, ctypes.byref(allowed), ctypes.byref(system)):
        candidate = _performance_core_mask(kernel, allowed.value, minimum_cores)
        if candidate and kernel.SetProcessAffinityMask(process, candidate):
            selected = candidate
    try:
        yield selected.bit_count()
    finally:
        if selected:
            kernel.SetProcessAffinityMask(process, allowed.value)
