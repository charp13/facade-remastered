"""ctypes binding for qwen.dll (qwentts.cpp, public ABI 6 in qwen.h): Qwen3-TTS 12 Hz on ggml/CUDA, no PyTorch.

Only what the voice worker needs: load, extract a voice reference, stream a synthesis with cancel. One synthesis at a
time per context (the library owns its own compute thread; callbacks run there and must not block).
"""
import ctypes as C
import os

import numpy as np

ABI = 6
OK, CANCELLED = 0, -5

CANCEL_CB = C.CFUNCTYPE(C.c_bool, C.c_void_p)
CHUNK_CB = C.CFUNCTYPE(C.c_bool, C.POINTER(C.c_float), C.c_int, C.c_void_p)
LOG_CB = C.CFUNCTYPE(None, C.c_int, C.c_char_p, C.c_void_p)


class InitParams(C.Structure):
    _fields_ = [("abi_version", C.c_int), ("talker_path", C.c_char_p), ("codec_path", C.c_char_p),
                ("use_fa", C.c_bool), ("clamp_fp16", C.c_bool), ("max_batch", C.c_int),
                ("codec_chunk_sec", C.c_float), ("device", C.c_char_p)]


class Audio(C.Structure):
    _fields_ = [("samples", C.POINTER(C.c_float)), ("n_samples", C.c_int), ("sample_rate", C.c_int),
                ("channels", C.c_int)]


class VoiceRef(C.Structure):
    _fields_ = [("ref_spk_emb", C.POINTER(C.c_float)), ("ref_spk_dim", C.c_int),
                ("ref_codes", C.POINTER(C.c_int32)), ("ref_T", C.c_int), ("num_codebooks", C.c_int)]


class TtsParams(C.Structure):
    _fields_ = [("abi_version", C.c_int), ("text", C.c_char_p), ("lang", C.c_char_p), ("instruct", C.c_char_p),
                ("speaker", C.c_char_p), ("ref_audio_24k", C.POINTER(C.c_float)), ("ref_n_samples", C.c_int),
                ("ref_text", C.c_char_p), ("seed", C.c_int64), ("max_new_tokens", C.c_int),
                ("temperature", C.c_float), ("top_k", C.c_int), ("top_p", C.c_float),
                ("repetition_penalty", C.c_float), ("subtalker_temperature", C.c_float),
                ("subtalker_top_k", C.c_int), ("subtalker_top_p", C.c_float), ("dump_dir", C.c_char_p),
                ("cancel", CANCEL_CB), ("cancel_user_data", C.c_void_p), ("on_chunk", CHUNK_CB),
                ("on_chunk_user_data", C.c_void_p), ("ref_spk_emb", C.POINTER(C.c_float)),
                ("ref_spk_dim", C.c_int), ("ref_codes", C.POINTER(C.c_int32)), ("ref_T", C.c_int)]


def _b(s):
    return None if s is None else os.fspath(s).encode("utf-8")


class QwenError(RuntimeError):
    pass


class QwenTTS:
    sample_rate = 24000

    def __init__(self, bin_dir, talker, codec, device=None, log=None):
        bin_dir = os.path.abspath(bin_dir)
        os.add_dll_directory(bin_dir)
        # ggml looks its backends up next to the DLL; CUDA runtime DLLs live in the same folder
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        self.dll = d = C.CDLL(os.path.join(bin_dir, "qwen.dll"))
        d.qt_version.restype = d.qt_last_error.restype = d.qt_model_type.restype = C.c_char_p
        d.qt_init.restype = C.c_void_p
        d.qt_init.argtypes = [C.POINTER(InitParams)]
        d.qt_free.argtypes = [C.c_void_p]
        d.qt_model_type.argtypes = [C.c_void_p]
        d.qt_synthesize.argtypes = [C.c_void_p, C.POINTER(TtsParams), C.POINTER(Audio)]
        d.qt_extract_voice_ref.argtypes = [C.c_void_p, C.POINTER(C.c_float), C.c_int, C.POINTER(VoiceRef)]
        d.qt_log_set.argtypes = [LOG_CB, C.c_void_p]
        self._log_cb = LOG_CB(lambda lvl, msg, _u: log(lvl, msg.decode("utf-8", "replace")) if log else None)
        d.qt_log_set(self._log_cb, None)
        p = InitParams()
        d.qt_init_default_params(C.byref(p))
        if p.abi_version != ABI:
            raise QwenError("qwen.dll ABI %d, expected %d" % (p.abi_version, ABI))
        p.talker_path, p.codec_path, p.device = _b(talker), _b(codec), _b(device)
        self.ctx = d.qt_init(C.byref(p))
        if not self.ctx:
            raise QwenError("qt_init: " + self.last_error())
        self.model_type = d.qt_model_type(self.ctx).decode()
        self.version = d.qt_version().decode()

    def last_error(self):
        return (self.dll.qt_last_error() or b"").decode("utf-8", "replace")

    def extract_ref(self, pcm):
        """24 kHz mono float32 -> (speaker embedding float32[dim], codes int32[K, T])."""
        pcm = np.ascontiguousarray(pcm, dtype=np.float32)
        r = VoiceRef()
        if self.dll.qt_extract_voice_ref(self.ctx, pcm.ctypes.data_as(C.POINTER(C.c_float)), len(pcm), C.byref(r)):
            raise QwenError("extract: " + self.last_error())
        spk = np.ctypeslib.as_array(r.ref_spk_emb, (r.ref_spk_dim,)).copy()
        codes = np.ctypeslib.as_array(r.ref_codes, (r.num_codebooks, r.ref_T)).copy()
        self.dll.qt_voice_ref_free(C.byref(r))
        return spk, codes

    def synth(self, text, on_chunk, cancelled=None, ref=None, ref_text=None, instruct=None, speaker=None,
              lang="english", seed=-1, temperature=None, top_p=None, top_k=None, max_new_tokens=600,
              sub_temperature=None):
        """Blocking. on_chunk(float32 array) is called from the library's compute thread. Returns True when finished,
        False when cancelled."""
        p = TtsParams()
        self.dll.qt_tts_default_params(C.byref(p))
        p.text, p.lang, p.instruct, p.speaker = _b(text), _b(lang), _b(instruct), _b(speaker)
        p.seed, p.max_new_tokens = seed, max_new_tokens
        if temperature is not None:
            p.temperature = temperature
        if sub_temperature is not None:
            p.subtalker_temperature = sub_temperature
        if top_p is not None:
            p.top_p = top_p
        if top_k is not None:
            p.top_k = top_k
        if ref is not None:
            spk, codes = ref
            spk = np.ascontiguousarray(spk, dtype=np.float32)
            p.ref_spk_emb, p.ref_spk_dim = spk.ctypes.data_as(C.POINTER(C.c_float)), len(spk)
            if codes is not None and ref_text:
                codes = np.ascontiguousarray(codes, dtype=np.int32)
                p.ref_codes, p.ref_T = codes.ctypes.data_as(C.POINTER(C.c_int32)), codes.shape[1]
                p.ref_text = _b(ref_text)

        def chunk(ptr, n, _u):
            on_chunk(np.ctypeslib.as_array(ptr, (n,)).copy())
            return not (cancelled and cancelled())

        cb, ccb = CHUNK_CB(chunk), CANCEL_CB(lambda _u: bool(cancelled and cancelled()))
        p.on_chunk, p.cancel = cb, ccb
        out = Audio()
        rc = self.dll.qt_synthesize(self.ctx, C.byref(p), C.byref(out))
        if rc == CANCELLED:
            return False
        if rc != OK:
            raise QwenError("synthesize: %d %s" % (rc, self.last_error()))
        return True

    def close(self):
        if self.ctx:
            self.dll.qt_free(self.ctx)
            self.ctx = None
