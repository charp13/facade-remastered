"""Client for breeze-server.exe (Breeze-TTS-2.cpp): starts it, registers voices, streams lines. Standard library + numpy.

The server is a child of this process, listens on 127.0.0.1 only and is killed with it (job object of the sidecar)."""
import ctypes
import http.client
import json
import os
import socket
import subprocess
import time
import urllib.parse

import numpy as np

SR = 24000


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def die_with_us(proc):
    """Puts a child into a Windows job that ends when this process does, however it ends. Returns the job (keep it)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    h = k.CreateJobObjectW(None, None)
    info = (ctypes.c_byte * 144)()                                      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (x64)
    ctypes.cast(ctypes.byref(info, 16), ctypes.POINTER(ctypes.c_uint32))[0] = 0x2000          # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(h, 9, info, 144)
    k.AssignProcessToJobObject(h, int(proc._handle))
    return h


def _near(path, here):
    try:
        return os.path.relpath(path, here)
    except ValueError:                          # another drive
        return path


class BreezeError(RuntimeError):
    pass


class Breeze:
    sample_rate = SR

    def __init__(self, exe, model, voices_dir, log=None, args=(), wait=60, dll_dir=""):
        self.port = free_port()
        out = open(log, "wb") if log else subprocess.DEVNULL
        env = dict(os.environ)
        if dll_dir:                             # the CUDA libraries, shared with the other engine
            env["PATH"] = dll_dir + os.pathsep + env.get("PATH", "")
        # relative to its own folder: the program would misread letters such as "é" in the path of the installation
        here = os.path.dirname(os.path.abspath(exe))
        model, voices_dir = (_near(p, here) for p in (model, voices_dir))
        self.p = subprocess.Popen([exe, model, "--host", "127.0.0.1", "--port", str(self.port), "--ws-port", "-1",
                                   "--voices-dir", voices_dir] + list(args), stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=subprocess.STDOUT, cwd=os.path.dirname(exe), env=env, creationflags=0x08000000)
        self.job = die_with_us(self.p)
        t = time.monotonic()
        while True:
            if self.p.poll() is not None:
                raise BreezeError("the speech server stopped (%s)" % self.p.returncode)
            try:
                if self._json("GET", "/health", timeout=2).get("status") == "ok":
                    return
            except OSError:
                pass
            if time.monotonic() - t > wait:
                self.close()
                raise BreezeError("the speech server did not start in %d s" % wait)
            time.sleep(0.1)

    def _json(self, method, path, timeout=30):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path)
            return json.loads(c.getresponse().read() or b"{}")
        finally:
            c.close()

    def add_voice(self, name, wav_bytes, text):
        """Encodes a reference clip and keeps it as a saved voice (voices_dir/<name>.breeze)."""
        b = "----facadevoice"
        parts = [("ref_text", None, text.encode("utf-8")), ("name", None, name.encode()), ("ref_audio", "r.wav", wav_bytes)]
        body = b"".join(b"--%s\r\nContent-Disposition: form-data; name=\"%s\"%s\r\n\r\n%s\r\n" % (
            b.encode(), k.encode(), b"; filename=\"r.wav\"\r\nContent-Type: audio/wav" if f else b"", v) for k, f, v in parts)
        body += b"--%s--\r\n" % b.encode()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request("POST", "/v1/voices", body, {"Content-Type": "multipart/form-data; boundary=" + b})
        r = c.getresponse()
        d = r.read()
        c.close()
        if r.status >= 300:
            raise BreezeError("voice %s: %s" % (name, d[:200]))

    def stream(self, text, instruction=None, voice=None, cfg=1.0, seed=42, cancelled=None, **kw):
        """Generator of float32 chunks as they are made. Closing the generator stops the server's work."""
        f = dict(text=text, cfg_scale=cfg, seed=seed, split_chars=0, **kw)
        if instruction:
            f["instruction"] = instruction
        if voice:
            f["voice_id"] = voice
        body = urllib.parse.urlencode(f).encode("ascii")
        for attempt in range(40):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
            c.request("POST", "/v1/audio/speech", body, {"Content-Type": "application/x-www-form-urlencoded"})
            r = c.getresponse()
            if r.status != 409:
                break
            c.close()                       # a cancelled line is still finishing its frame
            if cancelled and cancelled():
                return
            time.sleep(0.03)
        try:
            if r.status != 200:
                raise BreezeError("speech: %d %s" % (r.status, r.read()[:200]))
            rest = b""
            while True:
                d = r.read1(65536)
                if not d:
                    break
                if cancelled and cancelled():
                    return
                d = rest + d
                k = len(d) & ~1
                rest = d[k:]
                if k:
                    yield np.frombuffer(d[:k], "<i2").astype(np.float32) / 32768.0
        finally:
            c.close()

    def say(self, *a, **k):
        x = list(self.stream(*a, **k))
        return np.concatenate(x) if x else np.zeros(0, np.float32)

    def close(self):
        try:
            self.p.kill()
            self.p.wait(3)
        except Exception:
            pass
