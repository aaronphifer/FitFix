# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
"""Send a generated STL to this Orca process's existing file-open listener.

Windows uses WM_COPYDATA; Linux calls the session D-Bus AnotherInstance method.
Protocol checked against OrcaSlicer v2.5.2 InstanceCheck.cpp / GUI_App.cpp.
No file associations, second slicer process, keyboard input or print commands.

Linux talks to the session bus over its Unix socket with a minimal built-in
D-Bus client instead of running dbus-send. OrcaSlicer approves a plugin's
process launches by their exact command line, and every send names a new
file, so a dbus-send call could never stay approved. A socket is approved by
its path, which stays the same across sends and sessions.
"""
import sys
import threading
import os
import socket
import struct
import time
from pathlib import Path


def instance_open_payload(path):
    # Orca's unescape_strings_cstyle protocol skips argv[0]. Quoted arguments
    # protect spaces and semicolons; backslashes and quotes use C-style escaping.
    args=['orca-slicer',str(path)]
    if any('\x00' in a or '\n' in a or '\r' in a for a in args):
        raise FitFixError('The generated model path contains an unsupported character.')
    return ';'.join('"'+a.replace('\\','\\\\').replace('"','\\"')+'"' for a in args)


# ---------- session bus address and connection ----------

def _unescape_bus_value(value):
    out=bytearray();i=0;raw=value.encode()
    while i<len(raw):
        if raw[i:i+1]==b'%' and i+2<len(raw)+0 and len(raw[i+1:i+3])==2:
            out.append(int(raw[i+1:i+3],16));i+=3
        else:out.append(raw[i]);i+=1
    return out.decode()


def session_bus_address(environ=None):
    """The session bus socket: a filesystem path, or '\0'-prefixed abstract name. None if unknown."""
    env=os.environ if environ is None else environ
    for entry in env.get('DBUS_SESSION_BUS_ADDRESS','').split(';'):
        if not entry.startswith('unix:'):continue
        params={}
        for part in entry[5:].split(','):
            if '=' in part:
                key,value=part.split('=',1);params[key]=_unescape_bus_value(value)
        if params.get('path'):return params['path']
        if params.get('abstract'):return '\0'+params['abstract']
    runtime=env.get('XDG_RUNTIME_DIR')
    if runtime and os.path.exists(os.path.join(runtime,'bus')):return os.path.join(runtime,'bus')
    return None


def open_send_channel(timeout=2.):
    """Open what a send needs. Call on the UI thread, where Orca can ask for permission inline.

    Linux returns a connected session-bus socket; other platforms need nothing (None).
    """
    if not sys.platform.startswith('linux'):return None
    address=session_bus_address()
    if not address:raise FitFixError('No desktop session bus was found. Use the saved model path to import manually.')
    try:
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    except PermissionError:
        raise FitFixError(PERMISSION_HINT) from None
    try:
        sock.settimeout(timeout);sock.connect(address)
    except PermissionError:
        sock.close();raise FitFixError(PERMISSION_HINT) from None
    except OSError:
        sock.close();raise FitFixError('Could not reach the desktop session bus. The saved model is still available for manual import.') from None
    return sock


PERMISSION_HINT=('OrcaSlicer needs your OK before FitFix can hand files to it. '
                 'Choose Yes when OrcaSlicer asks, then press Send again. The saved model is still available.')


def model_send_available():
    if sys.platform=='win32':return True
    return sys.platform.startswith('linux') and session_bus_address() is not None


def send_model_to_this_orca(path, channel=None):
    if threading.current_thread() is threading.main_thread():
        raise FitFixError('The model handoff must run on a background worker.')
    if sys.platform.startswith('linux'):
        return send_linux_model(path, channel)
    if sys.platform=='win32':
        from ctypes import WinDLL
        return send_windows_model(path,WinDLL('user32',use_last_error=True),WinDLL('kernel32',use_last_error=True))
    raise FitFixError('Sending is available on Windows and Linux in this build. Use the saved model path to import manually.')


# ---------- minimal D-Bus wire protocol (little-endian writer, both-endian reader) ----------

_METHOD_CALL,_METHOD_RETURN,_ERROR=1,2,3
_NO_REPLY_EXPECTED=0x1


class _BusError(Exception):
    pass


class _Writer:
    def __init__(self):self.b=bytearray()
    def align(self,n):self.b+=b'\0'*((-len(self.b))%n)
    def byte(self,v):self.b.append(v)
    def u32(self,v):self.align(4);self.b+=struct.pack('<I',v)
    def string(self,s):data=s.encode();self.u32(len(data));self.b+=data+b'\0'
    def signature(self,s):data=s.encode();self.byte(len(data));self.b+=data+b'\0'
    def variant(self,code,value):
        self.signature(code)
        {'s':self.string,'o':self.string,'g':self.signature,'u':self.u32}[code](value)


def _message(serial, destination, path, interface, member, args=(), no_reply=False):
    """One method call whose arguments are all strings."""
    body=_Writer()
    for value in args:body.string(value)
    fields=[(1,'o',path),(3,'s',member),(6,'s',destination)]
    if interface:fields.insert(1,(2,'s',interface))
    if args:fields.append((8,'g','s'*len(args)))
    w=_Writer()
    w.b+=b'l';w.byte(_METHOD_CALL);w.byte(_NO_REPLY_EXPECTED if no_reply else 0);w.byte(1)
    w.u32(len(body.b));w.u32(serial)
    w.u32(0);length_at=len(w.b)-4;w.align(8);start=len(w.b)
    for code,kind,value in fields:
        w.align(8);w.byte(code);w.variant(kind,value)
    struct.pack_into('<I',w.b,length_at,len(w.b)-start)
    w.align(8)
    return bytes(w.b+body.b)


class _Reader:
    def __init__(self,data,little):self.data=data;self.pos=0;self.end='<' if little else '>'
    def align(self,n):self.pos+=(-self.pos)%n
    def byte(self):v=self.data[self.pos];self.pos+=1;return v
    def u32(self):
        self.align(4);v=struct.unpack_from(self.end+'I',self.data,self.pos)[0];self.pos+=4;return v
    def string(self):
        n=self.u32();v=self.data[self.pos:self.pos+n].decode('utf-8','replace');self.pos+=n+1;return v
    def signature(self):
        n=self.byte();v=self.data[self.pos:self.pos+n].decode('ascii','replace');self.pos+=n+1;return v
    def value(self,code):
        if code in 's o':return self.string()
        if code=='g':return self.signature()
        if code=='u':return self.u32()
        if code=='i':return struct.unpack(self.end+'i',struct.pack(self.end+'I',self.u32()))[0]
        if code=='y':return self.byte()
        if code=='b':return bool(self.u32())
        if code=='v':return self.value(self.signature())
        raise _BusError('unsupported D-Bus type '+code)
    def array_of(self,code):
        n=self.u32()
        if code in 'xtd':self.align(8)
        end=self.pos+n;items=[]
        while self.pos<end:items.append(self.value(code))
        return items


def _parse_body(reader, signature):
    out=[];i=0
    while i<len(signature):
        code=signature[i]
        if code=='a':
            out.append(reader.array_of(signature[i+1]));i+=2
        else:
            out.append(reader.value(code));i+=1
    return out


class _Bus:
    """A blocking D-Bus connection over an already-connected Unix socket."""

    def __init__(self,sock,deadline):
        self.sock=sock;self.deadline=deadline;self.serial=0;self.buffer=b''

    def _timeout(self):
        remaining=self.deadline-time.monotonic()
        if remaining<=0:raise socket.timeout()
        self.sock.settimeout(remaining)

    def _send(self,data):
        self._timeout();self.sock.sendall(data)

    def _recv(self,n):
        while len(self.buffer)<n:
            self._timeout();chunk=self.sock.recv(65536)
            if not chunk:raise _BusError('the session bus closed the connection')
            self.buffer+=chunk
        data,self.buffer=self.buffer[:n],self.buffer[n:]
        return data

    def authenticate(self):
        uid=str(os.getuid()).encode().hex().encode()
        self._send(b'\0AUTH EXTERNAL '+uid+b'\r\n')
        line=b''
        while not line.endswith(b'\r\n'):
            line+=self._recv(1)
            if len(line)>512:raise _BusError('unexpected session bus greeting')
        if not line.startswith(b'OK '):raise _BusError('the session bus refused authentication')
        self._send(b'BEGIN\r\n')

    def _read_message(self):
        head=self._recv(16)
        little=head[0:1]==b'l'
        if head[0:1] not in (b'l',b'B'):raise _BusError('malformed session bus message')
        end='<' if little else '>'
        kind=head[1];body_length,serial,fields_length=struct.unpack(end+'III',head[4:16])
        padded=fields_length+((-(16+fields_length))%8)
        rest=self._recv(padded+body_length)
        reader=_Reader(head+rest,little);reader.pos=16
        stop=16+fields_length;fields={}
        while reader.pos<stop:
            reader.align(8);code=reader.byte();fields[code]=reader.value(reader.signature())
        body=_Reader(rest[padded:],little)
        return kind,fields,body

    def call(self,destination,path,interface,member,args=(),no_reply=False):
        self.serial+=1;serial=self.serial
        self._send(_message(serial,destination,path,interface,member,args,no_reply))
        if no_reply:return None
        while True:
            kind,fields,body=self._read_message()
            if fields.get(5)!=serial or kind not in (_METHOD_RETURN,_ERROR):continue  # signals, other replies
            values=_parse_body(body,fields.get(8,''))
            if kind==_ERROR:raise _BusError(str(fields.get(4,'D-Bus error'))+(': '+str(values[0]) if values else ''))
            return values


_BUS=('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus')
_PREFIX='com.orcaslicer.OrcaSlicer.InstanceCheck.Object'


def send_linux_model(path, channel, own_pid=None, timeout=5.):
    """Pin this exact process's AnotherInstance listener, then ask it once to open the model.

    ``channel`` is a connected session-bus socket from open_send_channel(); this
    closes it. AnotherInstance sends no reply, so success means the request was
    queued on the bus, not that placement finished. Never retried automatically.
    """
    try:
        path=Path(path)
        if path.suffix.lower()!='.stl' or not path.is_file():
            raise FitFixError('The saved STL is missing. Save the model again before sending.')
        payload=instance_open_payload(path.resolve())
        if channel is None:raise FitFixError('No desktop session bus was found. Use the saved model path to import manually.')
        own_pid=os.getpid() if own_pid is None else own_pid
        bus=_Bus(channel,time.monotonic()+timeout)
        try:
            bus.authenticate()
            bus.call(*_BUS,'Hello')
            names=[n for n in bus.call(*_BUS,'ListNames')[0] if n.startswith(_PREFIX) and n[len(_PREFIX):].isdigit()]
            if len(names)>64:raise FitFixError('Too many Orca import listeners to identify this window safely. Use manual import.')
            targets=[]
            for name in sorted(set(names)):
                owner=bus.call(*_BUS,'GetNameOwner',(name,))[0]
                if not (isinstance(owner,str) and owner.startswith(':')):
                    raise FitFixError('Could not identify the Orca import listener. Use manual import.')
                pid=bus.call(*_BUS,'GetConnectionUnixProcessID',(owner,))[0]
                if pid==own_pid:targets.append((name,owner))
        except socket.timeout:
            raise FitFixError('The session bus did not answer in time. Nothing was sent. The saved model is still available.') from None
        except (OSError,_BusError):
            raise FitFixError('Could not access the desktop session bus. The saved model is still available for manual import.') from None
        if len(targets)!=1:
            raise FitFixError('Could not identify exactly one import listener in this Orca process. The saved model is still available for manual import.')
        name,owner=targets[0];suffix=name[len(_PREFIX):]
        # Address the unique owner, so a name that changed hands since the check never receives it.
        try:
            bus.call(owner,'/com/orcaslicer/OrcaSlicer/InstanceCheck/Object'+suffix,name,'AnotherInstance',(payload,),no_reply=True)
        except socket.timeout:
            raise FitFixError('The import request timed out. Check the plate before retrying to avoid a duplicate. The saved model is still available.') from None
        except (OSError,_BusError):
            raise FitFixError('The desktop session bus could not deliver the import request. Check the plate before retrying. The saved model is still available.') from None
        try:
            # The bus handles messages in order: once it answers this, the request above was routed.
            bus.call(*_BUS,'GetId')
        except (OSError,_BusError,socket.timeout):
            pass
        return {'requested':True,'destination':'this Orca process; its selected plate','model_path':str(path),'transport':'session D-Bus'}
    finally:
        if channel is not None:
            try:channel.close()
            except OSError:pass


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
