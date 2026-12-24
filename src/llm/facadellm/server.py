"""Dispatcher: parses `<OP> <id> <json>` lines, owns config/provider/corpus/TTS, runs requests on a worker pool."""
import glob
import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from . import PROTOCOL, cast as castmod, config as cfgmod, datypes, ops, providers, tts
from .corpus import Corpus
from .prompts import Prompts
from .protocol import Request, clean_text, token

log = logging.getLogger("facade-llm")

ROLE_DEADLINE = {"NLU": "nlu", "ANSWER": "answer", "BEAT": "director"}
SCENE_OPS = ("SCENE", "EV", "CUE", "ACTED")
HANDLERS = {"NLU": ops.handle_nlu, "ANSWER": ops.handle_answer, "BEAT": ops.handle_beat}


class AudioJob:
    def __init__(self, req, path, dur):
        self.req, self.path, self.dur = req, path, dur
        self.timer = None
        self.playing = False


class Server:
    def __init__(self, base, writer, shutdown_cb):
        self.base = base
        self.writer = writer
        self.shutdown_cb = shutdown_cb
        self.cfg, _ = cfgmod.normalize(cfgmod.deep_merge(cfgmod.DEFAULTS, {}))
        self.da = datypes.load(base)
        self.prompts = Prompts(base, self.da)
        self.corpus = Corpus(os.path.join(base, "data", "lines.jsonl"))
        self.audio_dir = os.path.join(base, "tmp", "tts")
        os.makedirs(self.audio_dir, exist_ok=True)
        for f in glob.glob(os.path.join(self.audio_dir, "*.wav")):
            self.remove_file(f)
        self.integrity = tts.integrity_level()
        self.last_error = "-"
        self.tts = castmod.Cast(self.cfg, self.audio_dir)
        if self.tts.name == "none":
            self.last_error = token(getattr(self.tts, "reason", "tts"))
        self.player = None
        try:
            self.player = tts.AudioPlayer()
        except Exception as e:
            log.warning("audio playback unavailable: %s", e)
        self.provider = providers.NoneProvider()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="req")
        self.lock = threading.Lock()
        self.requests = {}      # id -> Request (running or waiting for audio)
        self.audio = {}         # id -> AudioJob
        self.director_note = ""
        self.scene = None       # the live story engine, created on the first SCENE line
        log.info("process integrity level: %s; tts engine: %s", self.integrity, self.tts.name)
        log.info("system prompts: nlu %d chars (%d examples), answer %d chars, director %d chars",
                 len(self.prompts.nlu_system), self.prompts.n_examples, len(self.prompts.answer_system),
                 len(self.prompts.director_system))

    # ------------------------------------------------------------------------------------------------- status lines
    def tts_name(self):
        return self.tts.name if self.tts else "none"

    def ready_line(self):
        return "READY 0 %d provider=%s auth=%s corpus=%d tts=%s" % (
            PROTOCOL, self.cfg["provider"], self.provider.auth(), len(self.corpus), self.tts_name())

    def status_line(self):
        voices = "|".join(token(v) for v in (self.tts.voices() if self.tts else [])) or "-"
        return "STATUS 0 provider=%s auth=%s model=%s corpus=%d tts=%s voices=%s lastError=%s" % (
            self.cfg["provider"], self.provider.auth(), token(self.provider.model_for("nlu", self.cfg)),
            len(self.corpus), self.tts_name(), voices, token(self.last_error))

    def set_error(self, e):
        self.last_error = token(e, "-")

    # ----------------------------------------------------------------------------------------------------- dispatch
    def handle_line(self, line):
        line = line.strip()
        if not line:
            return
        parts = line.split(" ", 2)
        op = parts[0].upper()
        rid = 0
        if len(parts) > 1:
            try:
                rid = int(parts[1])
            except ValueError:
                self.writer.send("ERR 0 bad-id %s" % clean_text(parts[1], 40))
                return
        payload = {}
        if len(parts) > 2 and parts[2].strip():
            try:
                payload = json.loads(parts[2])
            except ValueError as e:
                self.writer.send("ERR %d bad-json %s" % (rid, clean_text(str(e), 200)))
                return
            if not isinstance(payload, dict):
                self.writer.send("ERR %d bad-json payload must be an object" % rid)
                return
        log.debug("-> %s %d", op, rid)
        if op == "PING":
            self.writer.send("PONG %d" % rid)
        elif op == "STATUS":
            self.writer.send(self.status_line())
        elif op == "CONFIG":
            self.on_config(rid, payload)
        elif op == "BYE":
            log.info("BYE received")
            self.shutdown_cb("bye")
        elif op == "CANCEL":
            self.on_cancel(rid)
        elif op == "PLAY":
            self.on_play(rid)
        elif op in SCENE_OPS:
            self.on_scene(op, rid, payload)
        elif op in HANDLERS:
            self.on_request(op, rid, payload)
        else:
            self.writer.send("ERR %d unknown-op %s" % (rid, clean_text(op, 40)))

    def on_scene(self, op, rid, payload):
        """Remaster mode (notes/remaster_spec.md §3): everything goes to the story engine's own thread, in order."""
        if self.scene is None:
            if op != "SCENE":
                return
            from .scene import SceneEngine
            from .slots import LinePlayer, Speech
            self.scene = SceneEngine(self.base, self.writer.send, lambda: self.cfg,
                                     Speech(lambda: self.tts, lambda: self.cfg, self.audio_dir), log_dir=self.log_dir())
            self.scene.use_voice = self.use_voice
            if os.environ.get("FACADE_SILENT") != "1":
                self.scene.player = LinePlayer(lambda: self.cfg)      # the game moves the mouth, the voice comes from here
        self.scene.handle(op, rid, payload)

    def use_voice(self, engine):
        """Another voice engine than the settings say, because a large local model needs the room; "" = as in the settings."""
        self.tts.use(engine)

    def log_dir(self):
        for h in logging.getLogger().handlers:
            n = getattr(getattr(h, "stream", None), "name", None)
            if isinstance(n, str) and os.path.isdir(os.path.dirname(n)):
                return os.path.dirname(n)
        return self.audio_dir

    def on_config(self, rid, payload):
        merged = cfgmod.deep_merge(self.cfg, payload)
        cfg, warns = cfgmod.normalize(merged)
        for w in warns:
            log.warning("config: %s", w)
            self.writer.send("LOG warn config: %s" % clean_text(w, 200))
        first = [castmod.spec(self.cfg, w) for w in castmod.WHO]
        old_prov = (self.cfg["provider"], self.cfg["ollama"]["url"], self.cfg["ollama"]["model"])
        self.cfg = cfg
        new_prov = (cfg["provider"], cfg["ollama"]["url"], cfg["ollama"]["model"])
        if new_prov != old_prov:
            try:
                self.provider.close()
            except Exception:
                pass
            self.provider = providers.make(cfg)
            # In remaster mode the story engine has its own model and the older helpers' model would only fill the GPU.
            # SCENE start follows CONFIG at once, so wait a moment and see.
            if cfg.get("mode") != "remaster":
                prov = self.provider

                def warm():
                    if self.scene is None and self.provider is prov:
                        prov.warm(self.prompts.nlu_system)
                t = threading.Timer(3.0, warm)
                t.daemon = True
                t.start()
        elif hasattr(self.provider, "cfg"):
            self.provider.cfg = cfg   # models / effort / deadlines take effect on the next request
        self.tts.update(cfg)
        now = [castmod.spec(cfg, w) for w in castmod.WHO]
        if now != first and self.tts.name == "none" and any(m != "none" for m, _ in now):
            self.set_error(self.tts.reason)
        for who, (model, voice) in zip(castmod.WHO, now):
            e = self.tts.of(who)[0]
            if model == "windows" and e.name == "sapi" and not e.find_voice(voice):
                msg = "voice %r for %s is not installed" % (voice, who)
                log.warning(msg)
                self.writer.send("LOG warn %s" % msg)
                self.set_error("voice-missing")
        log.info("config: provider=%s auth=%s models=%s effort=%s ollama=%s deadlines=%s tts=%s",
                 cfg["provider"], self.provider.auth(), cfg["models"], cfg["effort"], cfg["ollama"]["model"],
                 cfg["deadlines"], dict({w: ":".join(x) for w, x in zip(castmod.WHO, now)}, rate=cfg["tts"]["rate"], volume=cfg["tts"]["volume"]))
        self.writer.send("OK %d config" % rid)

    def on_request(self, op, rid, payload):
        if rid <= 0:
            self.writer.send("ERR %d bad-id request ids must be positive" % rid)
            return
        if op == "NLU" and not str(payload.get("text", "")).strip():
            self.writer.send("ERR %d bad-request missing text" % rid)
            return
        if op == "BEAT" and not isinstance(payload.get("candidates", []), list):
            self.writer.send("ERR %d bad-request candidates must be a list" % rid)
            return
        try:
            dl = int(payload.get("deadline_ms") or self.cfg["deadlines"][ROLE_DEADLINE[op]])
        except (TypeError, ValueError):
            dl = self.cfg["deadlines"][ROLE_DEADLINE[op]]
        dl = max(100, min(dl, 120000))
        with self.lock:
            if rid in self.requests:
                self.writer.send("ERR %d duplicate-id" % rid)
                return
            req = Request(self, op, rid, payload, dl)
            req.model = self.provider.model_for(ROLE_DEADLINE[op] if op != "ANSWER" else "answer", self.cfg)
            self.requests[rid] = req
        if self.cfg["provider"] == "none":
            req.emit_final([], "fallback", "disabled", "-")
            return
        req.start_timer()
        self.pool.submit(self._run, HANDLERS[op], req)

    def _run(self, fn, req):
        try:
            fn(self, req)
        except Exception:
            log.exception("handler crashed for %d", req.id)
            req.emit_final([], "fallback", "error", req.model)
        finally:
            if req.state == "running":  # handler returned without answering (cancelled mid-way)
                with self.lock:
                    if self.requests.get(req.id) is req and req.cancel_event.is_set():
                        self.requests.pop(req.id, None)

    def finish(self, req, status, reason):
        with self.lock:
            if self.requests.get(req.id) is req:
                del self.requests[req.id]
        if status != "ok" or req.state != "ended":
            self.drop_audio(req.id, quiet=True)

    def on_cancel(self, rid):
        with self.lock:
            req = self.requests.get(rid)
        job = self.audio.get(rid)
        if job and self.player:
            self.player.stop(rid)
        if req:
            was = req.cancel()
            log.info("CANCEL %d (%s, was %s)", rid, req.op, was)
        self.drop_audio(rid, quiet=True)

    # -------------------------------------------------------------------------------------------- generated audio
    def new_audio_path(self, rid):
        return os.path.join(self.audio_dir, "answer-%d.wav" % rid)

    @staticmethod
    def remove_file(path):
        try:
            os.remove(path)
        except OSError:
            pass

    def hold_audio(self, req, path, dur):
        job = AudioJob(req, path, dur)
        hold = int(self.cfg.get("audioHoldMs", 8000)) / 1000.0
        job.timer = threading.Timer(hold, self._audio_expired, args=(req.id,))
        job.timer.daemon = True
        with self.lock:
            self.audio[req.id] = job
        job.timer.start()

    def _audio_expired(self, rid):
        with self.lock:
            job = self.audio.get(rid)
            if not job or job.playing:
                return
            self.audio.pop(rid, None)
        self.remove_file(job.path)
        log.info("ANSWER %d: no PLAY within hold time, audio dropped", rid)
        self.writer.send("LOG warn answer %d dropped: no PLAY within %d ms" % (rid, self.cfg.get("audioHoldMs", 8000)))
        job.req.emit_final([], "fallback", "timeout", job.req.model)

    def drop_audio(self, rid, quiet=False):
        with self.lock:
            job = self.audio.pop(rid, None)
        if not job:
            return
        if job.timer:
            job.timer.cancel()
        if job.playing and self.player:
            self.player.stop(rid)
        self.remove_file(job.path)

    def on_play(self, rid):
        with self.lock:
            job = self.audio.get(rid)
            if job and not job.playing:
                job.playing = True
            else:
                job = None if not job else "busy"
        if job is None:
            self.writer.send("ERR %d no-audio nothing to play for this id" % rid)
            return
        if job == "busy":
            return
        if job.timer:
            job.timer.cancel()
        if not self.player:
            self.writer.send("ERR %d no-audio playback unavailable" % rid)
            self.drop_audio(rid)
            job.req.emit_final([], "fallback", "error", job.req.model)
            return
        self.player.play(rid, job.path, job.dur, self._played)
        self.writer.send("PLAYING %d %d" % (rid, job.dur))
        log.info("PLAY %d (%d ms)", rid, job.dur)

    def _played(self, rid, stopped, ms):
        with self.lock:
            job = self.audio.pop(rid, None)
        if not job:
            return
        self.remove_file(job.path)
        if job.req.cancel_event.is_set():
            return
        self.writer.send("DONE %d" % rid)
        job.req.emit_final([], "ok", model=job.req.model)

    # ---------------------------------------------------------------------------------------------------- shutdown
    def close(self):
        if self.scene:
            try:
                self.scene.close()
            except Exception:
                log.exception("scene close")
        if self.player:
            try:
                self.player.stop()
            except Exception:
                pass
        with self.lock:
            reqs = list(self.requests.values())
        for r in reqs:
            r.cancel_event.set()
        for rid in list(self.audio):
            self.drop_audio(rid, quiet=True)
        try:
            self.provider.close()
        except Exception:
            pass
        if self.tts:
            self.tts.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
