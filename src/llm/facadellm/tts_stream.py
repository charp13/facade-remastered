"""Streaming playback and mouth levels for speech that arrives in chunks.

StreamPlayer   gapless playback of int16/float mono chunks through the Windows waveOut API (ctypes, no extra packages;
               Windows converts any sample rate), with volume, stereo position, a light room reverb and a click-free stop.
MouthTracker   mouth-open levels 0-9 per 50 ms while the audio is still arriving; same scale as tts.mouth_levels().
"""
import ctypes
import logging
import threading
import time
from ctypes import wintypes

import numpy as np

log = logging.getLogger("facade-llm")

BLOCK_MS = 20
QUEUED = 5              # blocks handed to Windows ahead of time (100 ms): safe against Python hiccups


OUT_RATE = 48000        # what practically every Windows device runs at: Windows must not convert the rate itself
_FIR = {}


def _table(src, dst):
    """Polyphase table of a Kaiser windowed sinc, about 90 dB stop band: (up, down, half, taps[up, 2*half])."""
    g = int(np.gcd(src, dst))
    up, down = dst // g, src // g
    if (up, down) not in _FIR:
        half = 32                                               # zero crossings on each side
        fc = min(1.0, dst / float(src)) * 0.955                 # leave room for the transition band
        k = np.arange(-half, half)[None, :] + 1 - (np.arange(up) / float(up))[:, None]     # distance in input samples
        w = np.i0(9.0 * np.sqrt(np.clip(1 - (k / half) ** 2, 0, 1))) / np.i0(9.0)
        h = fc * np.sinc(fc * k) * w
        _FIR[(up, down)] = (half, (h / h.sum(1, keepdims=True)).astype(np.float32))
    return (up, down) + _FIR[(up, down)]


class Resampler:
    """Streaming sample rate conversion: feed() chunks, then finish(). float32 in, float32 out, no clicks at the seams."""

    def __init__(self, src, dst):
        self.same = src == dst
        self.up, self.down, self.half, self.h = _table(src, dst)
        self.buf = np.zeros(self.half - 1, np.float32)
        self.pos = 0                    # next output sample, in 1/up input samples from the start of buf's payload
        self.n_in = self.n_out = 0

    def feed(self, x, last=False):
        x = np.asarray(x, dtype=np.float32)
        if self.same:
            return x
        self.n_in += len(x)
        self.buf = np.concatenate([self.buf, x] + ([np.zeros(self.half + 1, np.float32)] if last else []))
        n = max(0, ((len(self.buf) - 2 * self.half + 1) * self.up - 1 - self.pos) // self.down + 1)
        if last:
            n = min(n, int(np.ceil(self.n_in * self.up / float(self.down))) - self.n_out)
        if n <= 0:
            return np.zeros(0, np.float32)
        at = self.pos + np.arange(n, dtype=np.int64) * self.down
        win = np.lib.stride_tricks.sliding_window_view(self.buf, 2 * self.half)
        out = np.empty(n, np.float32)
        for a in range(0, n, 32768):
            i = at[a: a + 32768]
            out[a: a + 32768] = np.einsum("ij,ij->i", win[i // self.up], self.h[i % self.up])
        self.pos += n * self.down
        cut = self.pos // self.up
        self.buf = self.buf[cut:]
        self.pos -= cut * self.up
        self.n_out += n
        return out

    def finish(self):
        return self.feed(np.zeros(0, np.float32), last=True)


def resample(x, src, dst):
    """The whole clip at another sample rate. float32 in, float32 out."""
    x = np.asarray(x, dtype=np.float32)
    return x if src == dst or not len(x) else Resampler(src, dst).feed(x, last=True)


class _WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                ("dwUser", ctypes.c_void_p), ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


class _WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class _MMTIME(ctypes.Structure):
    _fields_ = [("wType", ctypes.c_uint), ("sample", wintypes.DWORD), ("pad", wintypes.DWORD)]


class _WaveOut:
    """One waveOut device handle with a ring of fixed blocks."""
    DONE = 1

    def __init__(self, sample_rate, block, count):
        self.mm = mm = ctypes.WinDLL("winmm")
        self.k32 = k32 = ctypes.WinDLL("kernel32")
        k32.CreateEventW.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        mm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.POINTER(_WAVEFORMATEX),
                                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
        for f in ("waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"):
            getattr(mm, f).argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), ctypes.c_uint]
        for f in ("waveOutReset", "waveOutClose"):
            getattr(mm, f).argtypes = [ctypes.c_void_p]
        mm.waveOutGetPosition.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MMTIME), ctypes.c_uint]
        self.event = k32.CreateEventW(None, False, False, None)
        self.h = ctypes.c_void_p()
        fmt = _WAVEFORMATEX(1, 2, sample_rate, sample_rate * 4, 4, 16, 0)
        rc = mm.waveOutOpen(ctypes.byref(self.h), 0xFFFFFFFF, ctypes.byref(fmt), self.event, None, 0x50000)
        if rc:
            k32.CloseHandle(self.event)
            raise OSError("no audio output device (waveOutOpen %d)" % rc)
        self.block = block
        self.buf = [np.zeros((block, 2), "<i2") for _ in range(count)]
        self.hdr = []
        for b in self.buf:
            hd = _WAVEHDR(lpData=b.ctypes.data, dwBufferLength=b.nbytes)
            mm.waveOutPrepareHeader(self.h, ctypes.byref(hd), ctypes.sizeof(hd))
            self.hdr.append(hd)
        self.next = 0
        self.written = 0        # blocks
        self.free = count

    def reclaim(self):
        n = len(self.hdr)
        while self.free < n:
            i = (self.next + self.free) % n            # oldest queued block
            if not self.hdr[i].dwFlags & self.DONE:
                break
            self.free += 1

    def write(self, pcm):
        i = self.next
        self.buf[i][:] = pcm
        self.hdr[i].dwFlags &= ~self.DONE
        rc = self.mm.waveOutWrite(self.h, ctypes.byref(self.hdr[i]), ctypes.sizeof(_WAVEHDR))
        if rc:
            raise OSError("waveOutWrite %d" % rc)
        self.next = (i + 1) % len(self.hdr)
        self.free -= 1
        self.written += 1

    def wait(self, ms):
        self.k32.WaitForSingleObject(self.event, ms)

    def position(self):
        """Samples that have been played."""
        t = _MMTIME(wType=2)
        if self.mm.waveOutGetPosition(self.h, ctypes.byref(t), ctypes.sizeof(t)) or t.wType != 2:
            return max(0, (self.written - (len(self.hdr) - self.free)) * self.block)
        return t.sample

    def fade_queued(self, fade):
        """Fade out inside the blocks Windows has not played yet. Returns the sample at which it is silent."""
        self.reclaim()
        n = len(self.hdr)
        first = self.written - (n - self.free)
        start = self.position() + int(0.6 * self.block)
        for k in range(first, self.written):
            i = (self.next + self.free + (k - first)) % n
            idx = np.arange(self.block) + k * self.block - start
            g = np.clip(1.0 - idx / float(fade), 0.0, 1.0)
            self.buf[i][:] = (self.buf[i] * g[:, None]).astype("<i2")
        return start + fade

    def close(self):
        mm = self.mm
        mm.waveOutReset(self.h)
        for hd in self.hdr:
            mm.waveOutUnprepareHeader(self.h, ctypes.byref(hd), ctypes.sizeof(hd))
        mm.waveOutClose(self.h)
        self.k32.CloseHandle(self.event)


class Room:
    """A furnished living room: six early reflections and a short soft tail, as one FIR per ear (block convolution)."""

    def __init__(self, sample_rate, block, amount=0.25, pan=0.0):
        sr = sample_rate
        pan = float(np.clip(pan, -1, 1))
        amount = float(np.clip(amount, 0, 1))
        n = int(sr * 0.32)
        ir = np.zeros((n, 2), np.float32)
        a = (pan * 0.7 + 1) * np.pi / 4                 # constant power; never fully in one ear
        itd = int(abs(pan) * 0.0004 * sr)
        ir[itd if pan > 0 else 0, 0] = np.cos(a) * np.sqrt(2)
        ir[itd if pan < 0 else 0, 1] = np.sin(a) * np.sqrt(2)
        if amount > 0:
            rng = np.random.RandomState(7)
            for k, (ms, g) in enumerate(((7.1, .50), (11.3, .42), (16.9, .34), (23.0, .28), (31.7, .22), (41.0, .17))):
                for c in (0, 1):
                    i = int((ms + rng.uniform(-1.2, 1.2)) * sr / 1000)
                    side = 1 + (0.3 if (k + c) % 2 else -0.3)
                    ir[i, c] += amount * g * side
            t = np.arange(n) / sr
            tail = rng.randn(n, 2) * np.exp(-6.9 * t / 0.28)[:, None]
            f = np.fft.rfftfreq(2 * n, 1.0 / sr)          # soft furnishings: the tail loses its treble
            tail = np.fft.irfft(np.fft.rfft(tail, 2 * n, axis=0) / np.sqrt(1 + (f / 2600.0) ** 2)[:, None], 2 * n, axis=0)[:n]
            tail[: int(sr * 0.012)] = 0
            tail *= amount * 0.42 / np.sqrt((tail ** 2).sum(0).mean())
            ir += tail.astype(np.float32)
        else:
            ir = ir[: itd + 1]
        self.block = block
        self.nfft = 1 << int(np.ceil(np.log2(block + len(ir))))
        self.H = np.fft.rfft(ir, self.nfft, axis=0)
        self.tail = np.zeros((self.nfft, 2), np.float32)
        self.tail_ms = 1000.0 * len(ir) / sr if amount > 0 else 0

    def __call__(self, mono):
        y = np.fft.irfft(np.fft.rfft(mono, self.nfft)[:, None] * self.H, self.nfft, axis=0)
        self.tail += y.astype(np.float32)
        out = self.tail[: self.block].copy()
        self.tail[: -self.block] = self.tail[self.block:]
        self.tail[-self.block:] = 0
        return out


class StreamPlayer:
    """Plays one line while it is still being synthesised.

        p = StreamPlayer(engine.sample_rate, volume=80, pan=-0.3, room=0.25)
        p.start(on_started=lambda: ..., on_ended=lambda stopped: ...)
        for chunk in engine.synth_stream(...): p.write(chunk)
        p.finish()                      # returns at once; on_ended(False) fires when the last sound has been heard
        p.stop()                        # ~15 ms fade; on_ended(True)

    on_started fires when the first sample is audible (the moment mouth frame 0 belongs to), not when it is queued.
    Callbacks run on the player's thread and fire exactly once each; on_started may never fire if stopped before any
    audio. If synthesis falls behind, silence is inserted and position_ms() stands still, so mouth levels stay in sync.
    prebuffer_ms: audio collected before starting (0 = start on the first chunk; use ~250 when the engine is slow).
    """

    def __init__(self, sample_rate, volume=100, pan=0.0, room=0.0, prebuffer_ms=0, on_ended=None):
        self.src_rate = int(sample_rate)
        self.sample_rate = OUT_RATE         # everything behind write() runs at the rate of the sound card
        self._rs = Resampler(self.src_rate, OUT_RATE)
        self._block = self.sample_rate * BLOCK_MS // 1000
        self._gain = max(0, min(100, volume)) / 100.0
        self._cur_gain = self._gain
        self._pan, self._room_amount = pan, room
        self._pre = int(prebuffer_ms * self.sample_rate / 1000)
        self._lock = threading.Condition()
        self._chunks, self._have = [], 0
        self._finished = self._stop = False
        self._on_started, self._on_ended = None, on_ended
        self._map = []              # (device sample where a run of source audio starts, source sample)
        self._src_done = 0          # source samples handed to the device
        self._final_pos = None
        self._out = None
        self._thread = None
        self.underruns = 0
        self.error = None
        self.ended = threading.Event()

    # -- producer side
    def start(self, on_started=None, on_ended=None):
        if self._thread:
            raise RuntimeError("StreamPlayer can be started once")
        self._on_started = on_started
        self._on_ended = on_ended or self._on_ended
        self._thread = threading.Thread(target=self._run, name="stream-player", daemon=True)
        self._thread.start()
        return self

    def write(self, chunk):
        """int16 or float (-1..1) mono samples. Never blocks. Ignored after stop()/finish()."""
        a = np.asarray(chunk)
        a = a.astype(np.float32) / 32768.0 if a.dtype.kind == "i" else a.astype(np.float32)
        with self._lock:
            if self._stop or self._finished or not len(a):
                return
            self._put(self._rs.feed(a.reshape(-1)))

    def _put(self, a):
        if len(a):
            self._chunks.append(a)
            self._have += a.size
        self._lock.notify_all()

    def finish(self):
        with self._lock:
            if not self._finished and not self._stop and not self._rs.same:
                self._put(self._rs.finish())
            self._finished = True
            self._lock.notify_all()

    def stop(self, wait=False):
        with self._lock:
            self._stop = True
            self._lock.notify_all()
        if wait and self._thread and self._thread is not threading.current_thread():
            self._thread.join(1.0)

    def set_volume(self, volume):
        self._gain = max(0, min(100, volume)) / 100.0

    def position_ms(self):
        """Milliseconds of the line that have been heard so far."""
        if self._final_pos is not None:
            return self._final_pos
        with self._lock:
            out, runs = self._out, list(self._map)
            if out is None or not runs:
                return 0
            pos = out.position()
        src = 0
        for i, (dev, s, n) in enumerate(runs):
            if pos > dev:
                src = s + min(pos - dev, n)
        return int(src * 1000 / self.sample_rate)

    @property
    def queued_ms(self):
        """Milliseconds received but not yet handed to the sound card."""
        return int(self._have * 1000 / self.sample_rate)

    # -- player thread
    def _take(self, n):
        out = np.zeros(n, np.float32)
        got = 0
        while got < n and self._chunks:
            c = self._chunks[0]
            k = min(n - got, len(c))
            out[got: got + k] = c[:k]
            got += k
            if k == len(c):
                self._chunks.pop(0)
            else:
                self._chunks[0] = c[k:]
        self._have -= got
        return out, got

    def _run(self):
        stopped, started = True, False
        try:
            with self._lock:
                while not (self._stop or self._finished or (self._have and self._have >= self._pre)):
                    self._lock.wait(1.0)
                if self._stop or not self._have:
                    stopped = self._stop
                    return
            out = _WaveOut(self.sample_rate, self._block, QUEUED)
            room = Room(self.sample_rate, self._block, self._room_amount, self._pan)
            try:
                with self._lock:
                    self._out = out
                started = [False]
                stopped = self._loop(out, room, started)
                self._final_pos = self.position_ms()
            finally:
                with self._lock:
                    self._out = None
                    out.close()
        except Exception as e:
            self.error = str(e)
            log.warning("audio playback failed: %s", e)
        finally:
            self.ended.set()
            if self._on_ended:
                try:
                    self._on_ended(stopped)
                except Exception:
                    log.exception("on_ended")

    def _loop(self, out, room, started):
        tail = int(np.ceil(room.tail_ms / BLOCK_MS))
        last_audio_end = None       # device sample after the last source sample
        dry = False
        while True:
            out.reclaim()
            self._check_started(out, started)
            if self._stop:
                end = out.fade_queued(int(self.sample_rate * 0.015))
                t0 = time.monotonic()
                while out.position() < end and time.monotonic() - t0 < 0.15:
                    time.sleep(0.003)
                return True
            if last_audio_end is not None and out.position() >= last_audio_end + int(0.6 * room.tail_ms * self.sample_rate / 1000):
                return False
            if not out.free:
                out.wait(BLOCK_MS)
                continue
            with self._lock:
                x, got = self._take(self._block)
                fin = self._finished and not self._have
                if got:
                    dev = out.written * self._block
                    if self._map and self._map[-1][0] + self._map[-1][2] == dev:
                        d, s, n = self._map[-1]
                        self._map[-1] = (d, s, n + got)
                    else:
                        self._map.append((dev, self._src_done, got))
                    self._src_done += got
                    dry = False
                elif not fin:
                    # nothing to play yet: keep a little silence queued so the device does not stop
                    if not dry:
                        dry = True
                        self.underruns += 1
                    if len(out.hdr) - out.free >= 2:
                        self._lock.wait(0.01)
                        continue
            if fin and last_audio_end is None:
                last_audio_end = out.written * self._block + got
            if fin and not got:
                if tail <= 0:
                    out.wait(BLOCK_MS)
                    continue
                tail -= 1
            y = room(x)
            g = np.linspace(self._cur_gain, self._gain, self._block, dtype=np.float32)[:, None]
            self._cur_gain = self._gain
            y = y * g
            peak = float(np.abs(y).max())
            if peak > 0.89:                             # soft knee, no hard clipping
                y = np.where(np.abs(y) > 0.7, np.sign(y) * (0.7 + 0.29 * np.tanh((np.abs(y) - 0.7) / 0.29)), y)
            out.write((y * 32767.0).astype("<i2"))

    def _check_started(self, out, started):
        if not started[0] and self._map and out.position() > self._map[0][0]:
            started[0] = True
            if self._on_started:
                try:
                    self._on_started()
                except Exception:
                    log.exception("on_started")


class MouthTracker:
    """Incremental version of tts.mouth_levels: feed(chunk) returns the levels (0-9) of every completed frame; finish()
    returns the rest, ending with a closed mouth (0). Frame i belongs at audible start + i * frame_ms.

    The whole-clip version scales to the 90th percentile of the line's loud frames. Here that percentile is taken over
    the frames so far together with a few typical ones (ref_db), whose weight fades as real frames arrive."""

    def __init__(self, sample_rate, frame_ms=50, gate_db=-42.0, ref_db=-19.0, prior=8):
        self.frame_ms, self.gate = frame_ms, float(gate_db)
        self._n = max(1, int(sample_rate * frame_ms / 1000))
        self._rest = np.zeros(0, np.float32)
        self._voiced = []
        self._prior = [float(ref_db)] * prior
        self._prev = 0.0
        self._last = 0
        self.count = 0

    def _level(self, frame, close=False):
        db = 20.0 * np.log10(float(np.sqrt(np.mean(frame ** 2))) + 1e-9)
        x = 0.0
        if db > self.gate:
            self._voiced.append(db)
            keep = self._prior[: max(0, len(self._prior) - len(self._voiced) // 2)]
            ref = max(float(np.percentile(self._voiced + keep, 90)), self.gate + 12.0)
            x = min(1.0, (db - self.gate) / (ref - self.gate))
        self._prev = 0.7 * x + 0.3 * self._prev if x >= self._prev else 0.5 * x + 0.5 * self._prev
        self.count += 1
        return 0 if close else int(round(min(1.0, self._prev) * 9))

    def feed(self, chunk):
        a = np.asarray(chunk)
        a = a.astype(np.float32) / 32768.0 if a.dtype.kind == "i" else a.astype(np.float32)
        a = np.concatenate([self._rest, a.reshape(-1)])
        k = len(a) // self._n
        self._rest = a[k * self._n:]
        return [self._level(a[i * self._n:(i + 1) * self._n]) for i in range(k)]

    def finish(self):
        frame = np.zeros(self._n, np.float32)
        frame[: len(self._rest)] = self._rest
        self._rest = self._rest[:0]
        return [self._level(frame, close=True)]
