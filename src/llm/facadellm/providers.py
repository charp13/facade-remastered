"""Model providers: claude (official anthropic SDK), ollama (local HTTP), none.

complete(role, system, user, schema, deadline_s, cancel) -> Result, or raises ProviderError(reason) where reason is one
of the END fallback tokens: timeout | refusal | invalid | error | disabled.
"""
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("facade-llm")

MAX_TOKENS = {"nlu": 4096, "answer": 4096, "rerank": 4096, "director": 8192}


class ProviderError(Exception):
    def __init__(self, reason, detail="", model="-"):
        super().__init__("%s: %s" % (reason, detail))
        self.reason = reason
        self.detail = detail
        self.model = model


class Result:
    def __init__(self, obj, model, ms, usage=None):
        self.obj = obj
        self.model = model
        self.ms = ms
        self.usage = usage or {}


class NoneProvider:
    name = "none"

    def auth(self):
        return "n/a"

    def model_for(self, role, cfg):
        return "-"

    def complete(self, role, system, user, schema, deadline_s, cancel=None):
        raise ProviderError("disabled", "provider none")

    def warm(self, system):
        pass

    def close(self):
        pass


# ----------------------------------------------------------------------------------------------------------- Claude
class ClaudeProvider:
    """Official SDK, one warm zero-argument client (credentials from ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / an
    `ant auth login` profile, resolved by the SDK). max_retries=0 and a per-request timeout = remaining deadline."""
    name = "claude"
    FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(self, cfg):
        self.cfg = cfg
        self.client = None
        self.client_error = None
        self.lock = threading.Lock()
        self._make_client()

    def _make_client(self):
        try:
            import anthropic  # noqa: F401  (imported lazily: ~0.3 s)
            self._anthropic = anthropic
            self.client = anthropic.Anthropic(max_retries=0)
        except Exception as e:  # bad profile file etc.
            self.client = None
            self.client_error = "%s: %s" % (type(e).__name__, e)
            log.warning("claude client could not be created: %s", self.client_error)

    def auth(self):
        """ok if the SDK resolved any credential at construction (no network call), else missing."""
        c = self.client
        if c is None:
            return "missing"
        try:
            if getattr(c, "api_key", None) or getattr(c, "auth_token", None) or getattr(c, "credentials", None):
                return "ok"
        except Exception:
            pass
        return "missing"

    def model_for(self, role, cfg):
        return cfg["models"]["director" if role == "director" else ("nlu" if role == "nlu" else "answer")]

    def warm(self, system):
        pass  # max_tokens:0 pre-warm is rejected together with output_config.format; first call writes the cache

    def complete(self, role, system, user, schema, deadline_s, cancel=None):
        cfg = self.cfg
        model = self.model_for(role, cfg)
        effort = cfg["effort"]["director" if role == "director" else ("nlu" if role == "nlu" else "answer")]
        if self.client is None or self.auth() != "ok":
            raise ProviderError("error", "auth-missing", model)
        anthropic = self._anthropic
        kwargs = dict(
            model=model,
            max_tokens=MAX_TOKENS.get(role, 4096),
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            timeout=max(0.2, deadline_s),
        )
        is_haiku = model.startswith("claude-haiku")
        if is_haiku and effort in ("low", "medium", "high"):
            kwargs["thinking"] = {"type": "disabled"}   # Haiku 5.5 accepts disabled at effort <= high
        # Opus 5.5 / Sonnet 5.5: thinking omitted (adaptive; Opus 5.5 cannot disable it), depth via effort.
        use_fallbacks = bool(cfg.get("fallbacks", True)) and not is_haiku  # Haiku 5.5 has no server-side fallback
        t0 = time.monotonic()
        try:
            if use_fallbacks:
                resp = self.client.beta.messages.create(betas=[self.FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.APITimeoutError as e:
            raise ProviderError("timeout", str(e), model)
        except anthropic.AuthenticationError as e:
            raise ProviderError("error", "auth: %s" % getattr(e, "message", e), model)
        except anthropic.PermissionDeniedError as e:
            raise ProviderError("error", "permission: %s" % getattr(e, "message", e), model)
        except anthropic.NotFoundError as e:
            raise ProviderError("error", "not-found: %s" % getattr(e, "message", e), model)
        except anthropic.RateLimitError as e:
            raise ProviderError("error", "rate-limit: %s" % getattr(e, "message", e), model)
        except anthropic.BadRequestError as e:
            raise ProviderError("error", "bad-request: %s" % getattr(e, "message", e), model)
        except anthropic.APIStatusError as e:
            raise ProviderError("error", "status-%s: %s" % (e.status_code, getattr(e, "message", e)), model)
        except anthropic.APIConnectionError as e:
            raise ProviderError("error", "connection: %s" % e, model)
        except Exception as e:  # e.g. TypeError "Could not resolve authentication method"
            raise ProviderError("error", "%s: %s" % (type(e).__name__, e), model)
        ms = int((time.monotonic() - t0) * 1000)
        served = getattr(resp, "model", None) or model
        usage = {}
        u = getattr(resp, "usage", None)
        if u is not None:
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                usage[k] = getattr(u, k, None)
        log.info("claude %s %s %d ms stop=%s usage=%s", role, served, ms, resp.stop_reason, usage)
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            raise ProviderError("refusal", "category=%s" % cat, served)
        if resp.stop_reason == "max_tokens":
            raise ProviderError("invalid", "max_tokens", served)
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        if not text:
            raise ProviderError("invalid", "no text block", served)
        try:
            obj = json.loads(text)
        except ValueError:
            raise ProviderError("invalid", "json: %s" % text[:200], served)
        return Result(obj, served, ms, usage)

    def close(self):
        try:
            if self.client is not None:
                self.client.close()
        except Exception:
            pass


# ----------------------------------------------------------------------------------------------------------- Ollama
class OllamaProvider:
    """Local Ollama /api/chat with `format` = JSON schema, stream:false (stdlib urllib)."""
    name = "ollama"

    def __init__(self, cfg):
        self.cfg = cfg
        self.url = cfg["ollama"]["url"]
        self.model = cfg["ollama"]["model"]
        self.think_ok = True
        self.warm_state = "cold"
        self._starting = threading.Lock()
        self._next_start = 0.0

    def _start_server(self):
        """Nothing answers at the url: start Ollama without a window (at most one attempt a minute). Blocking."""
        with self._starting:
            if time.monotonic() < self._next_start:
                return
            self._next_start = time.monotonic() + 60
            try:
                from .brain import ensure_ollama
                ensure_ollama(self.url, lambda s: log.info("%s", s))
            except Exception as e:
                log.warning("Ollama is not running and could not be started: %s", e)

    def auth(self):
        return "n/a"

    def model_for(self, role, cfg):
        return self.model

    def _options(self):
        return {"temperature": 0.2, "num_ctx": int(self.cfg["ollama"].get("num_ctx", 8192))}

    def _post(self, path, body, timeout):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        # no proxy for the local server
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def warm(self, system):
        """Load the model and pre-fill the (NLU) system prompt into the KV cache. Background thread."""
        if not self.cfg["ollama"].get("warm", True):
            return

        def run():
            self.warm_state = "loading"
            t0 = time.monotonic()
            self._start_server()
            try:
                body = {"model": self.model, "stream": False, "keep_alive": self.cfg["ollama"]["keep_alive"],
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": "ok"}],
                        "options": dict(self._options(), num_predict=1)}
                if self.think_ok and not self.cfg["ollama"].get("think", False):
                    body["think"] = False
                self._post("/api/chat", body, 600)
                self.warm_state = "warm"
                log.info("ollama warm-up of %s done in %d ms", self.model, (time.monotonic() - t0) * 1000)
            except Exception as e:
                self.warm_state = "failed"
                log.warning("ollama warm-up failed: %s", e)

        threading.Thread(target=run, name="ollama-warm", daemon=True).start()

    def complete(self, role, system, user, schema, deadline_s, cancel=None):
        body = {"model": self.model, "stream": False, "format": schema,
                "keep_alive": self.cfg["ollama"]["keep_alive"],
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": self._options()}
        if self.think_ok and not self.cfg["ollama"].get("think", False):
            body["think"] = False
        t0 = time.monotonic()
        try:
            try:
                d = self._post("/api/chat", body, max(0.2, deadline_s))
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")[:300]
                if e.code == 400 and "think" in msg and "think" in body:
                    self.think_ok = False
                    body.pop("think", None)
                    d = self._post("/api/chat", body, max(0.2, deadline_s - (time.monotonic() - t0)))
                else:
                    raise ProviderError("error", "http %d: %s" % (e.code, msg), self.model)
        except ProviderError:
            raise
        except (socket.timeout, TimeoutError) as e:
            raise ProviderError("timeout", str(e), self.model)
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
                raise ProviderError("timeout", str(e), self.model)
            if isinstance(getattr(e, "reason", None), ConnectionRefusedError):
                threading.Thread(target=self._start_server, name="ollama-start", daemon=True).start()
            raise ProviderError("error", "connection: %s" % e, self.model)
        except Exception as e:
            raise ProviderError("error", "%s: %s" % (type(e).__name__, e), self.model)
        ms = int((time.monotonic() - t0) * 1000)
        msg = (d.get("message") or {}).get("content", "")
        usage = {"prompt_eval_count": d.get("prompt_eval_count"), "eval_count": d.get("eval_count"),
                 "load_ms": int((d.get("load_duration") or 0) / 1e6)}
        log.info("ollama %s %s %d ms done=%s usage=%s", role, self.model, ms, d.get("done_reason"), usage)
        if d.get("done_reason") == "length":
            raise ProviderError("invalid", "length", self.model)
        try:
            obj = json.loads(msg)
        except ValueError:
            raise ProviderError("invalid", "json: %s" % msg[:200], self.model)
        return Result(obj, self.model, ms, usage)

    def close(self):
        pass


def make(cfg):
    p = cfg.get("provider", "none")
    if p == "claude":
        return ClaudeProvider(cfg)
    if p == "ollama":
        return OllamaProvider(cfg)
    return NoneProvider()
