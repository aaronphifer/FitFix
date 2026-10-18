# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Send a generated STL to this Orca process's existing file-open listener.

Windows uses WM_COPYDATA; Linux uses the session D-Bus AnotherInstance method.
Protocol verified against official v2.5.0-alpha InstanceCheck.cpp / GUI_App.cpp.
No file associations, second slicer process, keyboard input or print commands.
"""
import sys
import threading
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


def instance_open_payload(path):
    # Orca's unescape_strings_cstyle protocol skips argv[0]. Quoted arguments
    # protect spaces and semicolons; backslashes and quotes use C-style escaping.
    args=['orca-slicer',str(path)]
    if any('\x00' in a or '\n' in a or '\r' in a for a in args):
        raise FitFixError('The generated model path contains an unsupported character.')
    return ';'.join('"'+a.replace('\\','\\\\').replace('"','\\"')+'"' for a in args)


def model_send_available():
    return sys.platform=='win32' or (sys.platform.startswith('linux') and shutil.which('dbus-send') is not None)


def send_model_to_this_orca(path):
    if threading.current_thread() is threading.main_thread():
        raise FitFixError('The model handoff must run on a background worker.')
    if sys.platform.startswith('linux'):
        return send_linux_model(path)
    if sys.platform=='win32':
        from ctypes import WinDLL
        return send_windows_model(path,WinDLL('user32',use_last_error=True),WinDLL('kernel32',use_last_error=True))
    raise FitFixError('Sending is available on Windows and Linux in this build. Use the saved model path to import manually.')


def send_linux_model(path, runner=None, own_pid=None, executable=None):
    """Pin the exact current process's D-Bus owner before sending once.

    AnotherInstance deliberately sends no reply. A successful send means the
    request was queued on the session bus, not that placement has completed.
    Dependencies are injectable for offline routing/timeout tests.
    """
    path=Path(path)
    if path.suffix.lower()!='.stl' or not path.is_file():
        raise FitFixError('The saved STL is missing. Save the model again before sending.')
    payload=instance_open_payload(path.resolve())
    executable=executable or shutil.which('dbus-send')
    if not executable:raise FitFixError('The Linux dbus-send tool is unavailable. Use the saved model path to import manually.')
    runner=runner or subprocess.run
    own_pid=os.getpid() if own_pid is None else own_pid
    deadline=time.monotonic()+5.
    def run(arguments):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise FitFixError('The import request timed out. Check the plate before retrying to avoid a duplicate. The saved model is still available.')
        try:
            result=runner([executable,'--session',*arguments],capture_output=True,text=True,
                          encoding='utf-8',timeout=remaining,check=False)
        except subprocess.TimeoutExpired:
            raise FitFixError('The import request timed out. Check the plate before retrying to avoid a duplicate. The saved model is still available.') from None
        except OSError:
            raise FitFixError('Could not access the desktop session bus. The saved model is still available for manual import.') from None
        if result.returncode:
            raise FitFixError('The desktop session bus could not deliver the import request. Check the plate before retrying. The saved model is still available.')
        return result.stdout
    def query(method,*arguments):
        return run(['--print-reply','--reply-timeout=2000','--dest=org.freedesktop.DBus',
                    '/org/freedesktop/DBus','org.freedesktop.DBus.'+method,*arguments])
    prefix='com.orcaslicer.OrcaSlicer.InstanceCheck.Object'
    names=re.findall(r'string "('+re.escape(prefix)+r'[0-9]{1,20})"',query('ListNames'))
    if len(names)>64:raise FitFixError('Too many Orca import listeners to identify this window safely. Use manual import.')
    targets=[]
    for name in sorted(set(names)):
        reply=query('GetNameOwner','string:'+name)
        owners=re.findall(r'string "(:[0-9]+\.[0-9]+)"',reply)
        if len(owners)!=1:raise FitFixError('Could not identify the Orca import listener. Use manual import.')
        owner=owners[0]
        reply=query('GetConnectionUnixProcessID','string:'+owner)
        pids=re.findall(r'uint32 ([0-9]+)',reply)
        if len(pids)!=1:raise FitFixError('Could not verify the Orca import listener process. Use manual import.')
        if int(pids[0])==own_pid:targets.append((name,owner))
    if len(targets)!=1:
        raise FitFixError('Could not identify exactly one import listener in this Orca process. The saved model is still available for manual import.')
    name,owner=targets[0]
    suffix=name[len(prefix):]
    # Pin the unique owner: never activate another app or route to a new owner
    # if the well-known name changes between the checks and the send.
    run(['--type=method_call','--dest='+owner,
         '/com/orcaslicer/OrcaSlicer/InstanceCheck/Object'+suffix,
         name+'.AnotherInstance','string:'+payload])
    return {'requested':True,'destination':'this Orca process; its selected plate','model_path':str(path),'transport':'session D-Bus'}


def send_windows_model(path,user32,kernel32):
    # API objects are passed separately so the exact window routing can be
    # exercised offline without sending messages to the desktop.
    import ctypes
    from ctypes import wintypes
    path=Path(path)
    if path.suffix.lower()!='.stl' or not path.is_file():
        raise FitFixError('The saved STL is missing. Save a corrected copy again before sending.')
    class CopyData(ctypes.Structure):
        _fields_=[('kind',ctypes.c_size_t),('size',wintypes.DWORD),('data',ctypes.c_void_p)]
    user32.EnumWindows.argtypes=[ctypes.c_void_p,wintypes.LPARAM]
    user32.EnumWindows.restype=wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype=wintypes.DWORD
    user32.GetClassNameW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    user32.GetClassNameW.restype=ctypes.c_int
    user32.GetPropW.argtypes=[wintypes.HWND,wintypes.LPCWSTR]
    user32.GetPropW.restype=wintypes.HANDLE
    kernel32.GetCurrentProcessId.argtypes=[]
    kernel32.GetCurrentProcessId.restype=wintypes.DWORD
    user32.SendMessageTimeoutW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM,wintypes.UINT,wintypes.UINT,ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype=ctypes.c_ssize_t
    own_pid=kernel32.GetCurrentProcessId();targets=[]
    def inspect(hwnd,_):
        pid=wintypes.DWORD();user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value!=own_pid:return True
        name=ctypes.create_unicode_buffer(256)
        if not user32.GetClassNameW(hwnd,name,len(name)) or name.value!='wxWindowNR':return True
        if not user32.GetPropW(hwnd,'Instance_Hash_Minor') or not user32.GetPropW(hwnd,'Instance_Hash_Major'):return True
        targets.append(hwnd);return True
    callback_type=getattr(ctypes,'WINFUNCTYPE',ctypes.CFUNCTYPE)
    callback=callback_type(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)(inspect)
    if not user32.EnumWindows(callback,0):
        raise FitFixError('Windows could not enumerate this Orca process’s windows. The saved model is still available for manual import.')
    if len(targets)!=1:
        raise FitFixError('Could not identify exactly one main window in this Orca process. The saved model is still available for manual import.')
    text=ctypes.create_unicode_buffer(instance_open_payload(path.resolve()))
    data=CopyData(1,ctypes.sizeof(text),ctypes.cast(text,ctypes.c_void_p))
    reply=ctypes.c_size_t()
    # The receiver queues normal file loading. Delivery is not confirmation
    # that parsing/placement has completed. Never retry automatically on timeout.
    delivered=user32.SendMessageTimeoutW(targets[0],0x004A,0,ctypes.addressof(data),0x0002,5000,ctypes.byref(reply))
    if not delivered:
        raise FitFixError('Orca did not acknowledge the import request within 5 seconds. Check the plate before retrying to avoid a duplicate. The saved model is still available.')
    return {'requested':True,'destination':'this Orca process; its selected plate','model_path':str(path)}
