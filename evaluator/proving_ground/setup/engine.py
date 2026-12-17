"""The setup checks. Every candidate gets the same checks; vendor facts come
from the catalogue only. Each check returns pass, fail, decide, na or unknown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..catalog import Catalog, VendorSpec, as_list
from . import lang
from .model import DECIDE, FAIL, NA, PASS, UNKNOWN, CheckResult, ServiceConfig
from .plan import Plan
from .repo import RepoScan

# Cloud regions to coarse geographies (framework-neutral, vendor-neutral).
_GEO = [
    (re.compile(r"^(ap-south-|asia-south|centralindia|southindia|westindia|in-)"), "in"),
    (re.compile(r"^(us-|northamerica-|eastus|westus|centralus|southcentralus)"), "us"),
    (re.compile(r"^(eu-|europe-|westeurope|northeurope|uk)"), "eu"),
]


def geo_of_region(region: str) -> str | None:
    for pattern, geo in _GEO:
        if pattern.match(region.lower()):
            return geo
    return None


@dataclass
class AgentProfile:
    line: tuple[str, int] | None
    line_source: str
    languages: set[str]
    language_source: str
    scripts: dict[str, set[str]]
    geos: set[str]
    regions: list[str]
    peak: int | None
    preemptive: bool
    frontend_filters: list[ServiceConfig] = field(default_factory=list)
    pipeline_out_rate: int | None = None
    pipeline_in_rate: int | None = None
    framework: set[str] = field(default_factory=set)
    main_language: str | None = None
    tts_scripts: dict[str, set[str]] | None = None  # set by a recorded team decision

    @property
    def line_label(self) -> str:
        if not self.line:
            return "line"
        enc, rate = self.line
        if enc in {"mulaw", "alaw"} and rate == 8000:
            return "8 kHz G.711"
        return f"{enc} {rate / 1000:g} kHz"


def build_profile(scan: RepoScan, plan: Plan) -> AgentProfile:
    line, line_source = plan.line, "proving-ground.toml"
    if line is None and scan.framework.line:
        line, line_source = scan.framework.line, scan.framework.line_source
    scripts = lang.text_profile(scan.prompt_texts)
    if plan.agent.get("languages"):
        ordered = [lang.primary(lang.normalise_locale(x)) for x in plan.agent["languages"]]
        ordered = [x for x in ordered if x]
        languages = set(ordered)
        main = ordered[0] if ordered else None
        source = "proving-ground.toml"
    else:
        languages = set(scripts)
        main = "hi" if "hi" in languages else (sorted(languages)[0] if languages else None)
        source = "agent prompts"
    regions = list(plan.agent.get("regions") or [])
    geos = {g for g in (geo_of_region(r) for r in regions) if g}
    filters = [s for s in scan.services if s.arm == "bvc" and s.role == "primary"]
    return AgentProfile(
        line=line, line_source=line_source, languages=languages, language_source=source,
        scripts=scripts, geos=geos, regions=regions,
        peak=plan.agent.get("peak_concurrent_calls"),
        preemptive=scan.framework.preemptive_generation or bool(plan.agent.get(
            "preemptive_generation")),
        frontend_filters=filters,
        pipeline_out_rate=scan.framework.pipeline_out_rate,
        pipeline_in_rate=scan.framework.pipeline_in_rate,
        framework=scan.framework.frameworks,
        main_language=main,
        tts_scripts=({main: {plan.agent["tts_text_script"]}} if plan.agent.get("tts_text_script")
                     and main else None),
    )


# -- helpers -----------------------------------------------------------------

_ENC = {
    "mulaw": "mulaw", "ulaw": "mulaw", "pcm_mulaw": "mulaw", "mu-law": "mulaw", "pcmu": "mulaw",
    "alaw": "alaw", "pcm_alaw": "alaw", "a-law": "alaw", "pcma": "alaw",
    "pcm": "pcm", "linear16": "pcm", "pcm_s16le": "pcm", "pcm_f32le": "pcm", "s16le": "pcm",
    "wav": "wav", "mp3": "mp3", "opus": "opus", "ogg": "opus", "flac": "flac",
}


def norm_encoding(value) -> str | None:
    if value is None:
        return None
    return _ENC.get(str(value).strip().lower().replace("audioencoding.", ""))


def parse_format(value) -> tuple[str | None, int | None]:
    """'ulaw_8000' -> ('mulaw', 8000); 'mp3_22050_32' -> ('mp3', 22050)."""
    if value is None:
        return None, None
    parts = str(value).lower().split("_")
    enc = norm_encoding(parts[0])
    rate = next((int(p) for p in parts[1:] if p.isdigit() and int(p) >= 8000), None)
    return enc, rate


def effective(svc: ServiceConfig, spec: VendorSpec, catalog: Catalog, name: str):
    """(value, explicit) using code/plan value, then the binding default, then vendor default."""
    fv = svc.field(name)
    if fv is not None:
        return fv.value, True, fv
    binding = next((b for b in spec.bindings if b.key == svc.binding), None)
    if binding and name in binding.defaults:
        return binding.defaults[name], False, None
    return None, False, None


def output_format(svc, spec, catalog, profile, rate_field="sample_rate"):
    enc, enc_explicit, _ = effective(svc, spec, catalog, "encoding")
    rate, rate_explicit, _ = effective(svc, spec, catalog, rate_field)
    fmt, _, _ = effective(svc, spec, catalog, "format")
    if fmt is not None:
        f_enc, f_rate = parse_format(fmt)
        enc, rate = enc or f_enc, rate or f_rate
    enc = norm_encoding(enc) if enc is not None else None
    if rate is None and svc.framework == "pipecat":
        rate = profile.pipeline_out_rate if svc.arm == "tts" else profile.pipeline_in_rate
    default = (spec.get("output") or {}).get("default") or {}
    if svc.arm == "tts":
        enc = enc or default.get("encoding")
        rate = rate or default.get("sample_rate")
    return enc, rate


def _target_encoding(svc, spec, line_enc: str, section: str) -> str:
    """Framework services exchange PCM frames (the transport encodes G.711), so they
    should use PCM at the line rate. Hand-written clients use the line codec if offered."""
    if svc.framework in {"pipecat", "livekit"}:
        return "pcm"
    offered = (spec.get(section) or {}).get("encodings") or []
    return line_enc if line_enc in offered else "pcm"


def _r(check, svc, status, note="", fix=""):
    return CheckResult(check=check, service=svc.id, status=status, note=note, fix=fix)


def _host_of(svc: ServiceConfig) -> str | None:
    fv = svc.field("host")
    if fv is None or not isinstance(fv.value, str):
        return None
    return urlparse(fv.value).hostname or fv.value


# -- TTS checks ----------------------------------------------------------------


def tts_streaming(svc, spec, catalog, profile):
    if svc.transport == "websocket" and not svc.wrapped_by:
        return _r("tts.streaming", svc, PASS)
    was = "REST" if svc.transport in {"rest", "batch"} else svc.transport
    note = f"was {was}" + (f", wrapped in {svc.wrapped_by}" if svc.wrapped_by else "")
    ws = next((b.key for b in spec.bindings if b.framework == svc.framework
               and b.transport == "websocket"), None)
    fix = f"Use {ws}" if ws else "Use the vendor's WebSocket stream-input endpoint"
    return _r("tts.streaming", svc, FAIL, note, fix)


def tts_model_voice(svc, spec, catalog, profile):
    if svc.framework == "custom":
        return _r("tts.model_voice", svc, UNKNOWN, "hand-written client; checked at run time")
    problems = []
    model, explicit, fv = effective(svc, spec, catalog, "model")
    models = spec.get("models") or []
    if fv is not None and not fv.resolved and fv.value is None:
        problems.append(f"model from {fv.raw} (not visible)")
    elif model is None:
        if spec.get("model_required"):
            problems.append("model not set; the vendor falls back silently")
    elif models and model not in models:
        problems.append(f"unknown model {model}")
    voice_fv = svc.field("voice")
    vspec = spec.get("voice") or {}
    if svc.framework != "custom":
        if voice_fv is None:
            if vspec.get("required"):
                problems.append("voice not set")
        elif voice_fv.resolved and vspec.get("pattern") and not re.match(
                vspec["pattern"], str(voice_fv.value)):
            problems.append(f"voice id {voice_fv.value} is not a valid {spec.display} voice id")
    if svc.framework == "custom" and not problems:
        return _r("tts.model_voice", svc, UNKNOWN, "hand-written client; checked at run time")
    if any("not visible" in p for p in problems) and len(problems) == 1:
        return _r("tts.model_voice", svc, UNKNOWN, problems[0])
    if problems:
        return _r("tts.model_voice", svc, FAIL, "; ".join(problems),
                  "Set a valid model: " + ", ".join(models[:3]) if models else "")
    return _r("tts.model_voice", svc, PASS)


def _voice_locale(svc, spec):
    voice = svc.field("voice")
    pattern = (spec.get("voice") or {}).get("locale_from_id")
    if voice is not None and voice.resolved and pattern:
        m = re.match(pattern, str(voice.value))
        if m:
            return lang.normalise_locale(m.group("locale"))
    return None


def _tts_locale(svc, spec, catalog):
    """The locale the vendor will speak: the language parameter, else the voice id."""
    value, _, fv = effective(svc, spec, catalog, "language")
    if value is not None:
        return lang.normalise_locale(value), "language parameter"
    v = _voice_locale(svc, spec)
    return (v, "voice id") if v else (None, "")


def tts_locale(svc, spec, catalog, profile):
    if svc.framework == "custom":
        return _r("tts.locale", svc, UNKNOWN, "hand-written client; checked at run time")
    if not profile.languages:
        return _r("tts.locale", svc, UNKNOWN, "agent languages unknown; set [agent].languages")
    supported = set(spec.get("languages") or [])
    if supported and not profile.languages & supported:
        return _r("tts.locale", svc, FAIL, f"{spec.display} lists no voice for "
                  f"{', '.join(sorted(profile.languages))}")
    locale, source = _tts_locale(svc, spec, catalog)
    if locale is None:
        if spec.get("language_optional") or len(profile.languages) == 1:
            return _r("tts.locale", svc, PASS, "detected by the model")
        return _r("tts.locale", svc, FAIL, "locale not set for a multilingual agent",
                  f"Set the locale to {profile.main_language}")
    if lang.primary(locale) != profile.main_language:
        want = profile.main_language
        region = locale.split("-", 1)[1] if "-" in locale else None
        target = f"{want}-{region}" if region else want
        return _r("tts.locale", svc, FAIL, f"{locale}→{target}",
                  f"{locale} ({source}), but the agent's text is mainly {want}; "
                  f"set the locale to {target}")
    return _r("tts.locale", svc, PASS)


def tts_script(svc, spec, catalog, profile):
    if svc.framework == "custom":
        return _r("tts.script", svc, UNKNOWN, "hand-written client; checked at run time")
    expected = spec.get("voice_script") or {}
    locale = _voice_locale(svc, spec) or _tts_locale(svc, spec, catalog)[0]
    p = lang.primary(locale) or profile.main_language
    if p is None or p not in profile.languages:
        return _r("tts.script", svc, NA)
    script_source = profile.tts_scripts or profile.scripts
    if p not in script_source:
        return _r("tts.script", svc, UNKNOWN, "no agent text to read the script from")
    scripts = script_source[p]
    allowed = set(expected.get(p) or [])
    if not allowed or scripts <= allowed:
        return _r("tts.script", svc, PASS)
    got = "romanized" if "latin" in scripts else "/".join(sorted(scripts))
    return _r("tts.script", svc, DECIDE,
              f"the LLM writes {got} {p.upper()}; {spec.display} {p}-IN voices expect "
              f"{'/'.join(sorted(allowed)).title()}",
              "Decide: change the prompt's script, transliterate before TTS, or pick another voice")


def tts_format(svc, spec, catalog, profile):
    if not profile.line:
        return _r("tts.format", svc, UNKNOWN, "line format unknown; set [agent].line")
    if svc.framework == "custom":
        return _r("tts.format", svc, UNKNOWN, "hand-written client; checked at run time")
    line_enc, line_rate = profile.line
    enc, rate = output_format(svc, spec, catalog, profile)
    rates = (spec.get("output") or {}).get("sample_rates") or []
    if rate == line_rate and enc in {line_enc, "pcm"}:
        return _r("tts.format", svc, PASS)
    label = f"{(enc or '?').upper()} {rate / 1000:g}k" if rate else (enc or "?").upper()
    target_enc = _target_encoding(svc, spec, line_enc, "output")
    if rates and line_rate not in rates:
        return _r("tts.format", svc, FAIL, f"{label}; {spec.display} offers no "
                  f"{line_rate / 1000:g} kHz output", "Resampling is unavoidable; measure it")
    return _r("tts.format", svc, FAIL, f"{label}→{target_enc.upper()} {line_rate / 1000:g}k",
              f"Request {target_enc} at {line_rate} Hz directly")


def tts_tokenizer(svc, spec, catalog, profile):
    if not spec.get("splits_sentences"):
        return _r("tts.tokenizer", svc, NA)
    if svc.wrapped_by == "StreamAdapter":
        return _r("tts.tokenizer", svc, FAIL, "StreamAdapter splits sentences before the vendor",
                  "Use the vendor's streaming service without StreamAdapter")
    value, explicit, _ = effective(svc, spec, catalog, "tokenizer")
    if svc.framework == "custom":
        return _r("tts.tokenizer", svc, NA, "hand-written client")
    if value in (False, None) and (explicit or value is False):
        return _r("tts.tokenizer", svc, PASS)
    if value is None and not explicit:
        return _r("tts.tokenizer", svc, PASS)
    return _r("tts.tokenizer", svc, FAIL, "framework sentence aggregation on; "
              f"{spec.display} splits sentences itself", "Turn the framework tokenizer off")


def tts_context_order(svc, spec, catalog, profile):
    order = spec.get("context_order")
    if not order:
        return _r("tts.context_order", svc, NA)
    if svc.framework != "custom":
        return _r("tts.context_order", svc, NA, "framework service; covered by the adapter "
                  "contract test")
    fv = svc.field("context_order")
    if fv is None:
        return _r("tts.context_order", svc, UNKNOWN, "order not visible in code")
    if fv.value == "text_first":
        return _r("tts.context_order", svc, FAIL,
                  f"text sent before {order['config_key']}; plays in the default voice",
                  f"Send {order['config_key']} first on each context")
    return _r("tts.context_order", svc, PASS)


def connection_reuse(check):
    def run(svc, spec, catalog, profile):
        if svc.source == "plan":
            return _r(check, svc, NA, "built by the adapter pull request")
        if svc.per_turn:
            where = svc.per_turn_in or (svc.location.function if svc.location else None) \
                or "a per-turn handler"
            return _r(check, svc, FAIL, f"new connection per turn (in {where})",
                      "Build the service once per call and reuse it")
        return _r(check, svc, PASS)
    return run


def region(check):
    def run(svc, spec, catalog, profile):
        if not profile.geos:
            return _r(check, svc, UNKNOWN, "agent server region unknown; set [agent].regions")
        hosts = spec.hosts()
        if not hosts:
            return _r(check, svc, NA, "local")
        host = _host_of(svc) or spec.default_host()
        if host is None:
            return _r(check, svc, UNKNOWN, "host not set and no default pinned")
        geo_by_host = {h["host"]: h["geo"] for h in hosts}
        geo = geo_by_host.get(host)
        if geo is None:
            return _r(check, svc, UNKNOWN, f"{host} is not in the pinned limits")
        if geo in profile.geos or geo == "global":
            return _r(check, svc, PASS)
        nearest = [h for h in hosts if h["geo"] in profile.geos]
        open_ = [h["host"] for h in nearest if not h.get("restricted")]
        if open_:
            return _r(check, svc, FAIL, f"{host} ({geo}) but agents run in "
                      f"{', '.join(profile.regions)}", f"Use {open_[0]}")
        if nearest:
            return _r(check, svc, PASS, f"{nearest[0]['host']} exists for "
                      f"{nearest[0]['restricted']}")
        return _r(check, svc, PASS, f"nearest available host is {host}")
    return run


def concurrency(check):
    def run(svc, spec, catalog, profile):
        if not profile.peak:
            return _r(check, svc, UNKNOWN, "peak concurrent calls unknown")
        need = profile.peak * (2 if (svc.arm == "tts" and profile.preemptive) else 1)
        have = svc.account_concurrency or (spec.limits.get("concurrency") or {}).get(
            "plan_default")
        if not have:
            return _r(check, svc, UNKNOWN, "account concurrency unknown; ask the vendor")
        if have >= need:
            return _r(check, svc, PASS, f"{have} available for {need} at peak")
        return _r(check, svc, FAIL, f"{have} available, {need} needed at peak",
                  "Ask the vendor to raise the limit before shadow")
    return run


# -- STT checks ----------------------------------------------------------------


def stt_streaming(svc, spec, catalog, profile):
    if svc.transport != "websocket" or svc.wrapped_by:
        was = {"batch": "batch", "rest": "file upload"}.get(svc.transport, svc.transport)
        ws = next((b.key for b in spec.bindings if b.framework == svc.framework
                   and b.transport == "websocket"), None)
        return _r("stt.streaming", svc, FAIL, f"was {was}",
                  f"Use {ws}" if ws else "Use the vendor's streaming endpoint")
    if spec.get("partials"):
        value, explicit, _ = effective(svc, spec, catalog, "interim")
        if value is False:
            return _r("stt.streaming", svc, FAIL, "partials off", "Turn interim results on")
    return _r("stt.streaming", svc, PASS)


def stt_model_language(svc, spec, catalog, profile):
    model, _, fv = effective(svc, spec, catalog, "model")
    models = spec.get("models") or []
    if model is None and spec.get("model_required"):
        return _r("stt.model_language", svc, FAIL, "model not set")
    if model is None:
        return _r("stt.model_language", svc, UNKNOWN, "model not visible")
    if models and model not in models:
        return _r("stt.model_language", svc, FAIL, f"unknown model {model}")
    support = set((spec.get("model_languages") or {}).get(model) or [])
    missing = profile.languages - support if support else set()
    if missing:
        return _r("stt.model_language", svc, FAIL,
                  f"{model} does not cover {', '.join(sorted(missing))}",
                  "Pick a model that covers every agent language")
    family = (spec.get("model_hosts") or {}).get(model)
    host = _host_of(svc)
    if family and host:
        hosts = {h["host"]: h.get("model_family") for h in spec.hosts()}
        if hosts.get(host) and hosts[host] != family:
            right = next((h for h, f in hosts.items() if f == family), "?")
            return _r("stt.model_language", svc, FAIL, f"{model} on the {hosts[host]} host "
                      "(closes with 4002)", f"Use {right}")
    return _r("stt.model_language", svc, PASS, model if family else "")


def stt_encoding(svc, spec, catalog, profile):
    if not profile.line:
        return _r("stt.encoding", svc, UNKNOWN, "line format unknown")
    if svc.framework == "custom":
        return _r("stt.encoding", svc, UNKNOWN, "hand-written client")
    line_enc, line_rate = profile.line
    enc, rate = output_format(svc, spec, catalog, profile)
    inp = spec.get("input") or {}
    if enc is None:
        enc = "pcm"
    ok_enc = enc in {line_enc, "pcm"} and enc in (inp.get("encodings") or [enc])
    if rate == line_rate and ok_enc:
        return _r("stt.encoding", svc, PASS)
    got = f"{enc} {rate / 1000:g} kHz" if rate else f"{enc}, rate unset"
    return _r("stt.encoding", svc, FAIL, f"{got} on a {profile.line_label} line",
              f"Send {_target_encoding(svc, spec, line_enc, 'input')} at {line_rate} Hz")


def stt_language_hints(svc, spec, catalog, profile):
    value, explicit, fv = effective(svc, spec, catalog, "language")
    if not explicit:
        default = f" (default {value})" if value else ""
        return _r("stt.language_hints", svc, FAIL, f"language not set{default}",
                  "Set the language hint explicitly")
    if fv is not None and not fv.resolved and fv.value is None:
        return _r("stt.language_hints", svc, UNKNOWN, f"from {fv.raw}")
    named = lang.languages_of(value)
    if "multi" in named or "unknown" in named:
        return _r("stt.language_hints", svc, PASS, "multilingual")
    for key, covered in (spec.get("code_mixing") or {}).items():
        if key in named:
            named |= set(covered)
    missing = profile.languages - named
    if missing:
        return _r("stt.language_hints", svc, FAIL,
                  f"hint {value} but callers speak {'/'.join(sorted(profile.languages))}",
                  "Hint every language callers use, or a multilingual mode")
    return _r("stt.language_hints", svc, PASS)


def stt_endpointing(svc, spec, catalog, profile):
    if not spec.get("endpointing"):
        return _r("stt.endpointing", svc, NA)
    if svc.explicit("endpointing"):
        return _r("stt.endpointing", svc, PASS)
    return _r("stt.endpointing", svc, FAIL, "relies on the vendor default",
              "Set endpointing explicitly per language")


def stt_keywords(svc, spec, catalog, profile):
    if not spec.get("keywords"):
        return _r("stt.keywords", svc, NA, "unsupported")
    fv = svc.field("keywords")
    if fv is not None and (fv.value or not fv.resolved):
        n = len(fv.value) if isinstance(fv.value, list) else None
        return _r("stt.keywords", svc, PASS, f"{n} terms" if n else "")
    return _r("stt.keywords", svc, FAIL, "no product or account terms passed",
              "Pass the team's product and account terms")


def stt_bvc(svc, spec, catalog, profile):
    if not spec.get("bvc"):
        return _r("stt.bvc", svc, NA)
    value, _, _ = effective(svc, spec, catalog, "bvc")
    if value and profile.frontend_filters:
        names = ", ".join(f.binding.rsplit(".", 1)[-1] for f in profile.frontend_filters)
        return _r("stt.bvc", svc, DECIDE, f"bvc on and {names} already filters the audio",
                  "Keep one filter: do not stack two")
    return _r("stt.bvc", svc, PASS, "on" if value else "available")


# -- noise filter checks -------------------------------------------------------


def bvc_variant(svc, spec, catalog, profile):
    want = spec.get("telephony_variant")
    if not want or not profile.line or profile.line[1] > 8000:
        return _r("bvc.variant", svc, NA)
    if svc.variant == want:
        return _r("bvc.variant", svc, PASS)
    tel = next((b.key for b in spec.bindings if b.variant == want and
                b.framework == svc.framework), None)
    return _r("bvc.variant", svc, FAIL, "general model on an 8 kHz line",
              f"Use {tel}" if tel else "Use the telephony model")


TTS_CHECKS = [
    ("tts.streaming", "Streaming endpoint (WebSocket, text in chunks)", tts_streaming),
    ("tts.model_voice", "Model and voice valid", tts_model_voice),
    ("tts.locale", "Locale matches text language", tts_locale),
    ("tts.script", "Script matches voice", tts_script),
    ("tts.format", "Output format matches {line} line", tts_format),
    ("tts.tokenizer", "Framework tokenizer off where the vendor splits", tts_tokenizer),
    ("tts.context_order", "Voice settings sent before text", tts_context_order),
    ("tts.connection", "One connection reused across turns", connection_reuse("tts.connection")),
    ("tts.region", "Region nearest the agent servers", region("tts.region")),
    ("tts.concurrency", "Concurrency headroom at peak{peak}", concurrency("tts.concurrency")),
]
STT_CHECKS = [
    ("stt.streaming", "Streaming endpoint (WebSocket, partials on), not file upload",
     stt_streaming),
    ("stt.model_language", "Model and host match the language", stt_model_language),
    ("stt.encoding", "Input encoding matches line ({line_short})", stt_encoding),
    ("stt.language_hints", "Language hints set ({langs})", stt_language_hints),
    ("stt.endpointing", "Endpointing or turn settings explicit", stt_endpointing),
    ("stt.keywords", "Keyword boosting for product terms", stt_keywords),
    ("stt.bvc", "Background voice cancellation available", stt_bvc),
    ("stt.connection", "One connection reused across turns", connection_reuse("stt.connection")),
    ("stt.region", "Region nearest the agent servers", region("stt.region")),
    ("stt.concurrency", "Concurrency headroom at peak", concurrency("stt.concurrency")),
]
BVC_CHECKS = [
    ("bvc.variant", "Telephony model on an 8 kHz line", bvc_variant),
]
CHECKS = {"tts": TTS_CHECKS, "stt": STT_CHECKS, "bvc": BVC_CHECKS}


def check_titles(profile: AgentProfile) -> dict[str, str]:
    line_short = "?"
    if profile.line:
        enc, rate = profile.line
        line_short = f"{enc} {rate / 1000:g} kHz"
    fmt = {
        "line": profile.line_label,
        "line_short": line_short,
        "langs": ", ".join(sorted(profile.languages)) or "?",
        "peak": f" ({profile.peak} calls)" if profile.peak else "",
    }
    return {cid: title.format(**fmt) for arm in CHECKS.values() for cid, title, _ in arm}


def run_checks(services: list[ServiceConfig], catalog: Catalog,
               profile: AgentProfile) -> list[CheckResult]:
    results = []
    for svc in services:
        if svc.role not in {"primary", "fallback", "candidate"}:
            continue
        spec = catalog.spec(svc.arm, svc.vendor)
        if spec is None:
            continue
        for _, _, fn in CHECKS.get(svc.arm, []):
            results.append(fn(svc, spec, catalog, profile))
    return results


def mark_fixed(results: list[CheckResult], baseline: list[dict]) -> list[CheckResult]:
    """A check that failed in the baseline and passes now becomes 'fixed'.

    Services are matched by arm, vendor and source, so a fix that moves a line still
    counts. Nothing is marked fixed unless it passes now.
    """
    def key(service_id: str, check: str) -> tuple:
        arm, vendor, rest = service_id.split(":", 2)
        source = "plan" if rest.startswith("plan:") else "code"
        return arm, vendor, source, check
    before = {}
    for r in baseline:
        before.setdefault(key(r["service"], r["check"]), r)
    for r in results:
        prev = before.get(key(r.service, r.check))
        if prev and prev["status"] == FAIL and r.status == PASS:
            r.status, r.was = "fixed", prev.get("note", "")
    return results


__all__ = ["AgentProfile", "build_profile", "run_checks", "mark_fixed", "check_titles",
           "CHECKS", "as_list"]
