"""Shared by the learning experiments (docs/learn): the repository on the import path and one way to finish."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
sys.path.insert(1,str(ROOT/'tools'))  # tools that import each other by file name


def parser(description):
    p=argparse.ArgumentParser(description=description,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--json',action='store_true',help='also print the numbers as one JSON line (the test reads it)')
    return p


def finish(args,result):
    if args.json:
        print(f'peak_mb={peak_mb():.0f}',file=sys.stderr)
        print(json.dumps(result))


def peak_mb():
    """Largest memory this process has used, in MB."""
    if sys.platform!='win32':
        status=Path('/proc/self/status')  # ru_maxrss would also count the program that started this one
        if status.exists():return int(next(l for l in status.read_text().splitlines() if l.startswith('VmHWM')).split()[1])/1024
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024 if sys.platform!='darwin' else 1024**2)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(n,ctypes.c_size_t) for n in
            ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
             'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
    counters=Counters();counters.cb=ctypes.sizeof(counters)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);psapi=ctypes.WinDLL('psapi',use_last_error=True)
    kernel.GetCurrentProcess.restype=wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):raise ctypes.WinError(ctypes.get_last_error())
    return counters.PeakWorkingSetSize/1024**2
