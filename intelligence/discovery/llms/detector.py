"""AST-backed LLM provider discovery separating manifest config from active source usage.

Supports six providers without executing uploaded repository code:
    - OpenAI (``openai``, ``langchain-openai``)
    - Anthropic (``anthropic``, ``langchain-anthropic``)
    - Google Gemini (``google-genai``, ``google-generativeai``, ``langchain-google-genai``)
    - Ollama (``ollama``, ``langchain-ollama``, ``langchain_community`` Ollama symbols)
    - Hugging Face (``transformers``, ``huggingface_hub``, ``langchain-huggingface``)
    - Groq (``groq``, ``langchain-groq``)

Classification discipline:
    - ``SOURCE_CONFIRMED``: Verified SDK import paired with client initialization,
      model-loading factory, config call, or inference/generation call in executable code.
    - ``INFERRED``: Partial source signal only (e.g., SDK import without observed
      initialization/call, or provider HTTP endpoint literal without SDK binding).
    - ``CONFIGURATION_CONFIRMED``: Manifest declaration or env-template key name
      (never reads real ``.env`` files or exposes values).
    - Parse failures in one Python file never abort scanning; uncertainty is preserved
      in ``details``/``notes`` without fabricating detections.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from intelligence.detectors.pattern_matcher import (
    JS_TS_EXTENSIONS,
    _filter_non_python_lines,
)
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
    pick_manifest_version,
    sanitize_snippet,
    sanitize_version,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_MAX_SOURCE_EVIDENCE = 6
_MAX_IMPORT_EVIDENCE = 3
_MAX_CONFIG_EVIDENCE = 3
_MAX_EXPLICIT_MODELS = 15

_ENV_TEMPLATE_FILENAMES: frozenset[str] = frozenset(
    {".env.example", ".env.sample", ".env.template", "env.example", "env.sample"}
)
_JS_TS_EXTS: frozenset[str] = JS_TS_EXTENSIONS
_ENV_KEY_RE = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=")
_MODEL_KWARGS: frozenset[str] = frozenset(
    {"model", "model_name", "model_id", "repo_id", "pretrained_model_name_or_path"}
)
_SECRET_LIKE_MODEL_RE = re.compile(
    r"(?:REDACTED|(?<![A-Za-z0-9])sk-(?:proj|svcacct|ant)-[A-Za-z0-9_-]{12,}|"
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9]{12,}|"
    r"gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|://)"
)
# Require explicit Ollama port (11434), Ollama hostname with API path, or
# OLLAMA_HOST/OLLAMA_BASE_URL/OLLAMA_URL context tied to the endpoint path.
_OLLAMA_EXPLICIT_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z0-9.-]*ollama[a-z0-9.-]*|localhost|127\.0\.0\.1|0\.0\.0\.0|host\.docker\.internal):11434\b"
    r"|https?://[a-z0-9.-]*\bollama\b[a-z0-9.-]*(?::\d+)?/api/(?:generate|chat|embeddings)\b",
    re.IGNORECASE,
)
_OLLAMA_API_PATH_RE = re.compile(r"/api/(?:generate|chat|embeddings)\b", re.IGNORECASE)
_OLLAMA_CONFIG_CTX_RE = re.compile(r"\b(?:OLLAMA_HOST|OLLAMA_BASE_URL|OLLAMA_URL)\b")


@dataclass(frozen=True)
class _LLMProviderSpec:
    provider_id: str
    display_name: str
    dependency_names: tuple[str, ...]
    # module_prefix -> allowed symbol names (None means any symbol from that module)
    module_symbols: dict[str, frozenset[str] | None]
    client_classes: frozenset[str]
    direct_calls: frozenset[str] = frozenset()
    config_calls: frozenset[str] = frozenset()
    pretrained_classes: frozenset[str] = frozenset()
    pipeline_factories: frozenset[str] = frozenset()
    client_methods: frozenset[str] = frozenset()
    # Positional arg 0 is a model name ONLY for these symbols/methods.
    positional_model_callees: frozenset[str] = frozenset()
    env_template_keys: frozenset[str] = frozenset()
    js_packages: tuple[str, ...] = ()
    js_default_is_constructor: bool = False
    js_named_constructors: frozenset[str] = frozenset()
    js_namespace_calls: frozenset[str] = frozenset()
    js_client_methods: frozenset[str] = frozenset()
    active_note: str = ""


_PROVIDER_SPECS: tuple[_LLMProviderSpec, ...] = (
    _LLMProviderSpec(
        provider_id="ollama",
        display_name="Ollama",
        dependency_names=("ollama", "langchain-ollama"),
        module_symbols={
            "ollama": None,
            "langchain_ollama": frozenset({"ChatOllama", "OllamaLLM", "OllamaEmbeddings"}),
            "langchain_community.llms": frozenset({"Ollama"}),
            "langchain_community.chat_models": frozenset({"ChatOllama"}),
            "langchain_community.embeddings": frozenset({"OllamaEmbeddings"}),
        },
        client_classes=frozenset(
            {"Client", "AsyncClient", "ChatOllama", "OllamaLLM", "Ollama", "OllamaEmbeddings"}
        ),
        direct_calls=frozenset({"chat", "generate", "embeddings", "embed"}),
        client_methods=frozenset(
            {"chat", "generate", "embeddings", "embed", "invoke", "ainvoke", "stream", "astream"}
        ),
        env_template_keys=frozenset(
            {"OLLAMA_HOST", "OLLAMA_BASE_URL", "OLLAMA_URL", "OLLAMA_MODEL"}
        ),
        js_packages=("ollama",),
        js_default_is_constructor=True,
        js_named_constructors=frozenset({"Ollama"}),
        js_namespace_calls=frozenset({"chat", "generate", "embeddings", "embed"}),
        js_client_methods=frozenset({"chat", "generate", "embeddings", "embed"}),
        active_note="Active Ollama API/client usage confirmed in source.",
    ),
    _LLMProviderSpec(
        provider_id="openai",
        display_name="OpenAI SDK / Compatible API",
        dependency_names=("openai", "langchain-openai"),
        module_symbols={
            "openai": None,
            "langchain_openai": frozenset(
                {"ChatOpenAI", "AzureChatOpenAI", "OpenAI", "OpenAIEmbeddings", "AzureOpenAIEmbeddings"}
            ),
        },
        client_classes=frozenset(
            {
                "OpenAI",
                "AsyncOpenAI",
                "AzureOpenAI",
                "AsyncAzureOpenAI",
                "ChatOpenAI",
                "AzureChatOpenAI",
                "OpenAIEmbeddings",
                "AzureOpenAIEmbeddings",
            }
        ),
        direct_calls=frozenset(
            {
                "chat.completions.create",
                "completions.create",
                "responses.create",
                "embeddings.create",
                "ChatCompletion.create",
                "Completion.create",
            }
        ),
        client_methods=frozenset(
            {
                "chat.completions.create",
                "completions.create",
                "responses.create",
                "embeddings.create",
                "audio.transcriptions.create",
                "images.generate",
                "invoke",
                "ainvoke",
                "stream",
                "astream",
            }
        ),
        env_template_keys=frozenset(
            {
                "OPENAI_API_KEY",
                "OPENAI_BASE_URL",
                "OPENAI_ORG_ID",
                "OPENAI_MODEL",
                "AZURE_OPENAI_API_KEY",
                "AZURE_OPENAI_ENDPOINT",
            }
        ),
        js_packages=("openai", "@langchain/openai"),
        js_default_is_constructor=True,
        js_named_constructors=frozenset({"OpenAI", "AzureOpenAI", "ChatOpenAI", "AzureChatOpenAI"}),
        js_namespace_calls=frozenset({"OpenAI", "AzureOpenAI"}),
        js_client_methods=frozenset(
            {"chat.completions.create", "completions.create", "responses.create", "embeddings.create", "invoke", "stream"}
        ),
        active_note="Active OpenAI client invocation confirmed in source.",
    ),
    _LLMProviderSpec(
        provider_id="anthropic",
        display_name="Anthropic SDK",
        dependency_names=("anthropic", "langchain-anthropic"),
        module_symbols={
            "anthropic": None,
            "langchain_anthropic": frozenset({"ChatAnthropic", "ChatAnthropicMessages"}),
        },
        client_classes=frozenset(
            {
                "Anthropic",
                "AsyncAnthropic",
                "AnthropicBedrock",
                "AnthropicVertex",
                "ChatAnthropic",
                "ChatAnthropicMessages",
            }
        ),
        client_methods=frozenset(
            {
                "messages.create",
                "messages.stream",
                "messages.count_tokens",
                "beta.messages.create",
                "beta.messages.stream",
                "completions.create",
                "invoke",
                "ainvoke",
                "stream",
                "astream",
            }
        ),
        env_template_keys=frozenset(
            {"ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL"}
        ),
        js_packages=("@anthropic-ai/sdk", "@langchain/anthropic"),
        js_default_is_constructor=True,
        js_named_constructors=frozenset({"Anthropic", "ChatAnthropic"}),
        js_namespace_calls=frozenset({"Anthropic"}),
        js_client_methods=frozenset(
            {"messages.create", "messages.stream", "completions.create", "invoke", "stream"}
        ),
        active_note="Active Anthropic client invocation confirmed in source.",
    ),
    _LLMProviderSpec(
        provider_id="gemini",
        display_name="Google Gemini SDK",
        dependency_names=("google-genai", "google-generativeai", "langchain-google-genai"),
        module_symbols={
            "google.genai": None,
            "google.generativeai": None,
            "langchain_google_genai": frozenset(
                {"ChatGoogleGenerativeAI", "GoogleGenerativeAI", "GoogleGenerativeAIEmbeddings"}
            ),
        },
        client_classes=frozenset(
            {
                "Client",
                "GenerativeModel",
                "ChatGoogleGenerativeAI",
                "GoogleGenerativeAI",
                "GoogleGenerativeAIEmbeddings",
            }
        ),
        config_calls=frozenset({"configure"}),
        client_methods=frozenset(
            {
                "models.generate_content",
                "models.generate_content_stream",
                "models.embed_content",
                "aio.models.generate_content",
                "chats.create",
                "generate_content",
                "generate_content_async",
                "start_chat",
                "invoke",
                "ainvoke",
                "stream",
                "astream",
            }
        ),
        positional_model_callees=frozenset({"GenerativeModel"}),
        env_template_keys=frozenset(
            {"GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL", "GOOGLE_GEMINI_MODEL"}
        ),
        js_packages=("@google/genai", "@google/generative-ai", "@langchain/google-genai"),
        js_default_is_constructor=False,
        js_named_constructors=frozenset(
            {"GoogleGenAI", "GoogleGenerativeAI", "ChatGoogleGenerativeAI"}
        ),
        js_namespace_calls=frozenset({"GoogleGenAI", "GoogleGenerativeAI"}),
        js_client_methods=frozenset(
            {
                "models.generateContent",
                "models.generateContentStream",
                "getGenerativeModel",
                "generateContent",
                "chat.sendMessage",
                "invoke",
                "stream",
            }
        ),
        active_note="Active Gemini client invocation confirmed in source.",
    ),
    _LLMProviderSpec(
        provider_id="huggingface",
        display_name="Hugging Face",
        dependency_names=("transformers", "huggingface-hub", "langchain-huggingface"),
        module_symbols={
            "transformers": frozenset(
                {
                    "pipeline",
                    "AutoModelForCausalLM",
                    "AutoModelForSeq2SeqLM",
                    "AutoModel",
                    "AutoTokenizer",
                    "AutoProcessor",
                }
            ),
            "huggingface_hub": frozenset({"InferenceClient", "AsyncInferenceClient", "HfApi"}),
            "langchain_huggingface": frozenset(
                {
                    "HuggingFaceEndpoint",
                    "ChatHuggingFace",
                    "HuggingFacePipeline",
                    "HuggingFaceEmbeddings",
                }
            ),
        },
        client_classes=frozenset(
            {
                "pipeline",
                "InferenceClient",
                "AsyncInferenceClient",
                "HfApi",
                "HuggingFaceEndpoint",
                "ChatHuggingFace",
                "HuggingFacePipeline",
                "HuggingFaceEmbeddings",
            }
        ),
        pretrained_classes=frozenset(
            {
                "AutoModelForCausalLM",
                "AutoModelForSeq2SeqLM",
                "AutoModelForVision2Seq",
                "AutoModelForSequenceClassification",
                "AutoModel",
                "AutoTokenizer",
                "AutoProcessor",
            }
        ),
        pipeline_factories=frozenset({"pipeline"}),
        client_methods=frozenset(
            {
                "chat_completion",
                "text_generation",
                "feature_extraction",
                "summarization",
                "invoke",
                "ainvoke",
                "stream",
                "astream",
            }
        ),
        positional_model_callees=frozenset(
            {
                "InferenceClient",
                "AsyncInferenceClient",
                "from_pretrained",
            }
        ),
        env_template_keys=frozenset(
            {
                "HF_TOKEN",
                "HUGGINGFACE_API_TOKEN",
                "HUGGINGFACEHUB_API_TOKEN",
                "HF_HOME",
                "HF_MODEL",
                "HUGGINGFACE_MODEL",
            }
        ),
        js_packages=("@huggingface/inference",),
        js_default_is_constructor=False,
        js_named_constructors=frozenset({"HfInference"}),
        js_namespace_calls=frozenset({"HfInference"}),
        js_client_methods=frozenset(
            {"chatCompletion", "textGeneration", "featureExtraction", "summarization"}
        ),
        active_note="Active Hugging Face model-loading or inference usage confirmed in source.",
    ),
    _LLMProviderSpec(
        provider_id="groq",
        display_name="Groq",
        dependency_names=("groq", "langchain-groq"),
        module_symbols={
            "groq": None,
            "langchain_groq": frozenset({"ChatGroq"}),
        },
        client_classes=frozenset({"Groq", "AsyncGroq", "ChatGroq"}),
        client_methods=frozenset(
            {
                "chat.completions.create",
                "audio.transcriptions.create",
                "invoke",
                "ainvoke",
                "stream",
                "astream",
            }
        ),
        env_template_keys=frozenset({"GROQ_API_KEY", "GROQ_BASE_URL", "GROQ_MODEL"}),
        js_packages=("groq-sdk", "@langchain/groq"),
        js_default_is_constructor=True,
        js_named_constructors=frozenset({"Groq", "ChatGroq"}),
        js_namespace_calls=frozenset({"Groq"}),
        js_client_methods=frozenset(
            {"chat.completions.create", "audio.transcriptions.create", "invoke", "stream"}
        ),
        active_note="Active Groq client invocation confirmed in source.",
    ),
)

_SPEC_BY_ID: dict[str, _LLMProviderSpec] = {spec.provider_id: spec for spec in _PROVIDER_SPECS}


@dataclass
class _ProviderAccumulator:
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    inferred_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    explicit_models: set[str] = field(default_factory=set)
    manifest_versions: list[str | None] = field(default_factory=list)
    dynamic_model_refs: int = 0
    seen_ev_keys: set[tuple[str | None, int | None, str | None]] = field(default_factory=set)
    seen_dep_keys: set[tuple[str, str, str, int | None, str]] = field(default_factory=set)

    def _add(
        self,
        bucket: list[EvidenceItem],
        item: EvidenceItem,
        limit: int,
        kind: str,
    ) -> None:
        key = (item.file_path, item.line_start, kind)
        if key in self.seen_ev_keys or len(bucket) >= limit:
            return
        self.seen_ev_keys.add(key)
        bucket.append(item)

    def add_active(self, item: EvidenceItem, kind: str) -> None:
        self._add(self.active_evidence, item, _MAX_SOURCE_EVIDENCE, kind)

    def add_import(self, item: EvidenceItem) -> None:
        self._add(self.import_evidence, item, _MAX_IMPORT_EVIDENCE, "import")

    def add_inferred(self, item: EvidenceItem, kind: str) -> None:
        self._add(self.inferred_evidence, item, _MAX_SOURCE_EVIDENCE, kind)

    def add_config(self, item: EvidenceItem, kind: str) -> None:
        self._add(self.config_evidence, item, _MAX_CONFIG_EVIDENCE, kind)


def _dotted_name(node: ast.expr) -> str | None:
    """Return dotted identifier string for ``Name``/``Attribute`` chains."""
    parts: list[str] = []
    cur: ast.expr = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def _match_module_spec(module_name: str, symbol_name: str | None) -> _LLMProviderSpec | None:
    """Match an imported module (and optional symbol) to an LLM provider spec."""
    for spec in _PROVIDER_SPECS:
        for prefix, allowed in spec.module_symbols.items():
            if module_name == prefix or module_name.startswith(f"{prefix}."):
                if symbol_name is None or allowed is None or symbol_name in allowed:
                    return spec
    return None


def _sanitize_model_literal(raw: str) -> str | None:
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > 120:
        return None
    if _SECRET_LIKE_MODEL_RE.search(cleaned):
        return None
    sanitized = sanitize_snippet(cleaned, max_length=120)
    if not sanitized or "REDACTED" in sanitized:
        return None
    return sanitized


def _extract_model_arg(
    call: ast.Call,
    *,
    allow_positional: bool,
    acc: _ProviderAccumulator,
) -> str | None:
    """Extract an explicit string-literal model name without guessing dynamic values."""
    for kw in call.keywords:
        if kw.arg in _MODEL_KWARGS:
            if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                model = _sanitize_model_literal(kw.value.value)
                if model:
                    acc.explicit_models.add(model)
                    return model
            else:
                acc.dynamic_model_refs += 1
            return None

    if allow_positional and call.args:
        first = call.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            model = _sanitize_model_literal(first.value)
            if model:
                acc.explicit_models.add(model)
                return model
        else:
            acc.dynamic_model_refs += 1
    return None


def _resolve_call_target(
    callee: str,
    module_aliases: dict[str, tuple[str, str]],
    symbol_aliases: dict[str, tuple[str, str, str]],
    client_vars: dict[str, tuple[str, bool]],
) -> tuple[str, str, str, bool] | None:
    """Classify an ``ast.Call`` target.

    Returns ``(provider_id, evidence_kind, callee_symbol, is_pipeline_factory)``
    or ``None`` when the call is unrelated to any tracked LLM SDK binding.
    """
    # 1. Direct imported symbol call (e.g., OpenAI(), pipeline(), chat()).
    if callee in symbol_aliases:
        pid, sym, _mod = symbol_aliases[callee]
        spec = _SPEC_BY_ID[pid]
        if sym in spec.client_classes:
            return pid, "client_init", sym, sym in spec.pipeline_factories
        if sym in spec.direct_calls:
            return pid, "inference_call", sym, False
        if sym in spec.config_calls:
            return pid, "config_call", sym, False

    # 2. Classmethod on directly imported model/tokenizer class (e.g., AutoModelForCausalLM.from_pretrained()).
    if "." in callee:
        head, tail = callee.split(".", 1)
        if head in symbol_aliases:
            pid, sym, _mod = symbol_aliases[head]
            spec = _SPEC_BY_ID[pid]
            if sym in spec.pretrained_classes and tail == "from_pretrained":
                return pid, "client_init", "from_pretrained", False

    # 3. Module-qualified call (longest matching alias prefix, supports "import google.genai").
    for alias in sorted(module_aliases, key=len, reverse=True):
        if callee.startswith(f"{alias}."):
            pid, _mod = module_aliases[alias]
            spec = _SPEC_BY_ID[pid]
            rest = callee[len(alias) + 1 :]
            if rest in spec.client_classes:
                return pid, "client_init", rest, rest in spec.pipeline_factories
            if rest in spec.direct_calls:
                return pid, "inference_call", rest, False
            if rest in spec.config_calls:
                return pid, "config_call", rest, False
            if "." in rest:
                cls_name, method_name = rest.split(".", 1)
                if cls_name in spec.pretrained_classes and method_name == "from_pretrained":
                    return pid, "client_init", "from_pretrained", False

    # 4. Direct call on a tracked Hugging Face pipeline object (e.g., pipe("hello")).
    if callee in client_vars:
        pid, is_pipe = client_vars[callee]
        if is_pipe:
            return pid, "inference_call", callee, False

    # 5. Method invocation on a tracked client variable (including self.client).
    for var_name in sorted(client_vars, key=len, reverse=True):
        if callee.startswith(f"{var_name}."):
            pid, _is_pipe = client_vars[var_name]
            spec = _SPEC_BY_ID[pid]
            method_path = callee[len(var_name) + 1 :]
            if method_path in spec.client_methods:
                return pid, "inference_call", method_path, False

    return None


@dataclass
class _LexicalScope:
    """Bindings visible within one Python lexical scope (module, class, or function)."""

    module_aliases: dict[str, tuple[str, str] | None] = field(default_factory=dict)
    symbol_aliases: dict[str, tuple[str, str, str] | None] = field(default_factory=dict)
    client_vars: dict[str, tuple[str, bool] | None] = field(default_factory=dict)
    ollama_host_vars: set[str] = field(default_factory=set)
    # Class-level self.<attr> bindings populated inside __init__ vs per-method overrides.
    self_attrs: dict[str, tuple[str, bool] | None] = field(default_factory=dict)
    is_class: bool = False
    is_init_method: bool = False

    def copy(self) -> _LexicalScope:
        return _LexicalScope(
            module_aliases=dict(self.module_aliases),
            symbol_aliases=dict(self.symbol_aliases),
            client_vars=dict(self.client_vars),
            ollama_host_vars=set(self.ollama_host_vars),
            self_attrs=dict(self.self_attrs),
            is_class=self.is_class,
            is_init_method=self.is_init_method,
        )


def _lookup_module_aliases(
    scopes: list[_LexicalScope],
) -> dict[str, tuple[str, str]]:
    merged: dict[str, tuple[str, str] | None] = {}
    for scope in scopes:
        merged.update(scope.module_aliases)
    return {k: v for k, v in merged.items() if v is not None}


def _lookup_symbol_aliases(
    scopes: list[_LexicalScope],
) -> dict[str, tuple[str, str, str]]:
    merged: dict[str, tuple[str, str, str] | None] = {}
    for scope in scopes:
        merged.update(scope.symbol_aliases)
    return {k: v for k, v in merged.items() if v is not None}


def _lookup_client_vars(
    scopes: list[_LexicalScope],
) -> dict[str, tuple[str, bool]]:
    merged: dict[str, tuple[str, bool] | None] = {}
    for scope in scopes:
        if scope.is_class:
            for attr, val in scope.self_attrs.items():
                merged[f"self.{attr}"] = val
            continue
        merged.update(scope.client_vars)
        for attr, val in scope.self_attrs.items():
            merged[f"self.{attr}"] = val
    return {k: v for k, v in merged.items() if v is not None}


def _has_ollama_host_var(scopes: list[_LexicalScope], node: ast.AST) -> bool:
    known: set[str] = set()
    for scope in scopes:
        known.update(scope.ollama_host_vars)
    if not known:
        return False
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in known:
            return True
    return False


def _expr_has_ollama_context(node: ast.AST, scopes: list[_LexicalScope]) -> bool:
    """Return True if an expression references OLLAMA_HOST/BASE_URL/URL or a tracked host var."""
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            if _OLLAMA_CONFIG_CTX_RE.search(child.value):
                return True
        elif isinstance(child, ast.Name) and _OLLAMA_CONFIG_CTX_RE.search(child.id):
            return True
    return _has_ollama_host_var(scopes, node)


def _merge_branch_scopes(
    base: _LexicalScope,
    branches: list[_LexicalScope],
    *,
    exhaustive: bool,
) -> None:
    """Conservatively merge bindings modified inside control-flow branches.

    Conflicting or partially assigned bindings become ``None`` (ambiguous) so
    no provider is guessed after diverging branches.
    """
    all_branches = branches if exhaustive else [*branches, base]

    def _merge_dict(attr: str) -> None:
        base_map: dict[str, object] = getattr(base, attr)
        keys: set[str] = set()
        for br in branches:
            br_map: dict[str, object] = getattr(br, attr)
            for k, v in br_map.items():
                if k not in base_map or base_map[k] != v:
                    keys.add(k)
        for k in keys:
            sentinel = object()
            vals = [getattr(br, attr).get(k, sentinel) for br in all_branches]
            first = vals[0]
            if first is not sentinel and all(v == first for v in vals[1:]):
                base_map[k] = first
            else:
                base_map[k] = None

    _merge_dict("module_aliases")
    _merge_dict("symbol_aliases")
    _merge_dict("client_vars")
    _merge_dict("self_attrs")
    for br in branches:
        base.ollama_host_vars.update(br.ollama_host_vars)


class _PythonLLMAnalyzer:
    """Lexically scoped, statement-ordered Python AST analyzer for LLM usage."""

    def __init__(
        self,
        file: ScannedFile,
        raw_lines: list[str],
        accumulators: dict[str, _ProviderAccumulator],
        docstring_node_ids: set[int],
    ) -> None:
        self.file = file
        self.raw_lines = raw_lines
        self.accumulators = accumulators
        self.docstring_node_ids = docstring_node_ids
        self.scopes: list[_LexicalScope] = [_LexicalScope()]

    def _line_text(self, line_no: int | None) -> str | None:
        if line_no and line_no <= len(self.raw_lines):
            return self.raw_lines[line_no - 1]
        return None

    def _record_ollama_http(self, node: ast.AST) -> None:
        line_no = normalize_line_number(getattr(node, "lineno", None))
        self.accumulators["ollama"].add_inferred(
            make_line_evidence(
                self.file,
                line_number=line_no,
                snippet=self._line_text(line_no),
                collector="llm_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.7,
                details={
                    "provider": "ollama",
                    "detection_method": "http_endpoint_pattern",
                    "evidence_kind": "http_endpoint",
                },
            ),
            "http_endpoint",
        )

    def _check_ollama_expr(self, node: ast.AST) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in self.docstring_node_ids:
                return
            if _OLLAMA_EXPLICIT_URL_RE.search(node.value) or (
                _OLLAMA_API_PATH_RE.search(node.value)
                and _OLLAMA_CONFIG_CTX_RE.search(node.value)
            ):
                self._record_ollama_http(node)
        elif isinstance(node, ast.JoinedStr):
            has_api_path = any(
                isinstance(part, ast.Constant)
                and isinstance(part.value, str)
                and _OLLAMA_API_PATH_RE.search(part.value)
                for part in node.values
            )
            if has_api_path and _expr_has_ollama_context(node, self.scopes):
                self._record_ollama_http(node)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            has_api_path = any(
                isinstance(child, ast.Constant)
                and isinstance(child.value, str)
                and _OLLAMA_API_PATH_RE.search(child.value)
                for child in ast.walk(node)
            )
            if has_api_path and _expr_has_ollama_context(node, self.scopes):
                self._record_ollama_http(node)

    def _bind_target(self, target_name: str, value: tuple[str, bool] | None) -> None:
        current = self.scopes[-1]
        if target_name.startswith("self."):
            attr = target_name[5:]
            if "." not in attr:
                current.self_attrs[attr] = value
            return

        current.client_vars[target_name] = value
        # Rebinding a plain name to a non-import expression shadows any imported alias.
        if target_name in _lookup_symbol_aliases(self.scopes):
            current.symbol_aliases[target_name] = None
        if target_name in _lookup_module_aliases(self.scopes):
            current.module_aliases[target_name] = None

    def _invalidate_target(self, target: ast.expr) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._invalidate_target(elt)
            return
        name = _dotted_name(target)
        if not name:
            return
        current = self.scopes[-1]
        current.ollama_host_vars.discard(name)
        if name.startswith("self."):
            attr = name[5:]
            if "." not in attr:
                current.self_attrs[attr] = None
            return
        current.client_vars[name] = None
        if name in _lookup_symbol_aliases(self.scopes):
            current.symbol_aliases[name] = None
        if name in _lookup_module_aliases(self.scopes):
            current.module_aliases[name] = None

    def _handle_import(self, node: ast.Import) -> None:
        current = self.scopes[-1]
        for alias_node in node.names:
            mod_name = alias_node.name
            bound = alias_node.asname if alias_node.asname else mod_name
            spec = _match_module_spec(mod_name, None)
            if spec is None:
                # Re-importing an unrelated module under the same name invalidates prior aliases.
                if bound in _lookup_module_aliases(self.scopes):
                    current.module_aliases[bound] = None
                if bound in _lookup_symbol_aliases(self.scopes):
                    current.symbol_aliases[bound] = None
                continue
            current.module_aliases[bound] = (spec.provider_id, mod_name)
            line_no = normalize_line_number(node.lineno)
            self.accumulators[spec.provider_id].add_import(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="llm_detector",
                    status=EvidenceStatus.INFERRED,
                    confidence=0.8,
                    details={
                        "provider": spec.provider_id,
                        "detection_method": "python_ast_import",
                        "evidence_kind": "import",
                        "imported_module": mod_name,
                    },
                )
            )

    def _handle_import_from(self, node: ast.ImportFrom) -> None:
        if (node.level or 0) > 0 or not node.module:
            return
        current = self.scopes[-1]
        mod_name = node.module
        line_no = normalize_line_number(node.lineno)
        line_text = self._line_text(line_no)
        for alias_node in node.names:
            sym = alias_node.name
            if sym == "*":
                spec = _match_module_spec(mod_name, None)
                if spec is None:
                    continue
                self.accumulators[spec.provider_id].add_import(
                    make_line_evidence(
                        self.file,
                        line_number=line_no,
                        snippet=line_text,
                        collector="llm_detector",
                        status=EvidenceStatus.INFERRED,
                        confidence=0.75,
                        details={
                            "provider": spec.provider_id,
                            "detection_method": "python_ast_import",
                            "evidence_kind": "import",
                            "imported_module": mod_name,
                            "imported_symbol": sym,
                        },
                    )
                )
                continue

            bound = alias_node.asname if alias_node.asname else sym
            full_target = f"{mod_name}.{sym}"
            submod_spec = _match_module_spec(full_target, None)
            if submod_spec is not None and full_target in submod_spec.module_symbols:
                current.module_aliases[bound] = (submod_spec.provider_id, full_target)
                self.accumulators[submod_spec.provider_id].add_import(
                    make_line_evidence(
                        self.file,
                        line_number=line_no,
                        snippet=line_text,
                        collector="llm_detector",
                        status=EvidenceStatus.INFERRED,
                        confidence=0.8,
                        details={
                            "provider": submod_spec.provider_id,
                            "detection_method": "python_ast_import",
                            "evidence_kind": "import",
                            "imported_module": full_target,
                        },
                    )
                )
                continue

            sym_spec = _match_module_spec(mod_name, sym)
            if sym_spec is None:
                if bound in _lookup_symbol_aliases(self.scopes):
                    current.symbol_aliases[bound] = None
                if bound in _lookup_module_aliases(self.scopes):
                    current.module_aliases[bound] = None
                continue
            current.symbol_aliases[bound] = (sym_spec.provider_id, sym, mod_name)
            self.accumulators[sym_spec.provider_id].add_import(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=line_text,
                    collector="llm_detector",
                    status=EvidenceStatus.INFERRED,
                    confidence=0.8,
                    details={
                        "provider": sym_spec.provider_id,
                        "detection_method": "python_ast_import",
                        "evidence_kind": "import",
                        "imported_module": mod_name,
                        "imported_symbol": sym,
                    },
                )
            )

    def _visit_call(self, call: ast.Call) -> tuple[str, bool] | None:
        """Analyze call arguments and the call itself; return client binding if initializer."""
        for arg in call.args:
            self._visit_expr(arg)
        for kw in call.keywords:
            self._visit_expr(kw.value)
        self._visit_expr(call.func)

        callee = _dotted_name(call.func)
        if not callee:
            return None
        resolved = _resolve_call_target(
            callee,
            _lookup_module_aliases(self.scopes),
            _lookup_symbol_aliases(self.scopes),
            _lookup_client_vars(self.scopes),
        )
        if resolved is None:
            return None
        pid, kind, callee_sym, is_pipe = resolved
        spec = _SPEC_BY_ID[pid]
        acc = self.accumulators[pid]
        allow_pos = callee_sym in spec.positional_model_callees
        model_name = _extract_model_arg(call, allow_positional=allow_pos, acc=acc)
        line_no = normalize_line_number(call.lineno)
        method_label = (
            "python_ast_call"
            if kind == "inference_call"
            else ("python_ast_config" if kind == "config_call" else "python_ast_init")
        )
        details: dict[str, object] = {
            "provider": pid,
            "detection_method": method_label,
            "evidence_kind": kind,
            "callee": callee,
        }
        if model_name is not None:
            details["model_name"] = model_name
        acc.add_active(
            make_line_evidence(
                self.file,
                line_number=line_no,
                snippet=self._line_text(line_no),
                collector="llm_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.98 if kind == "inference_call" else 0.95,
                details=details,
            ),
            kind,
        )
        if kind == "client_init":
            return (pid, is_pipe)
        return None

    def _visit_expr(self, node: ast.AST) -> None:
        if isinstance(node, ast.Call):
            self._visit_call(node)
            return
        if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
            self._check_ollama_expr(node)
        for child in ast.iter_child_nodes(node):
            self._visit_expr(child)

    def _rhs_client_binding(self, value: ast.expr) -> tuple[str, bool] | None:
        if isinstance(value, ast.Call):
            return self._visit_call(value)
        self._visit_expr(value)
        # Support simple variable aliasing: alias_client = client.
        rhs_name = _dotted_name(value)
        if rhs_name:
            return _lookup_client_vars(self.scopes).get(rhs_name)
        return None

    def _rhs_is_ollama_host(self, value: ast.expr) -> bool:
        for child in ast.walk(value):
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                if _OLLAMA_CONFIG_CTX_RE.search(child.value) or _OLLAMA_EXPLICIT_URL_RE.search(
                    child.value
                ):
                    return True
            elif isinstance(child, ast.Name) and (
                _OLLAMA_CONFIG_CTX_RE.search(child.id)
                or child.id in {v for s in self.scopes for v in s.ollama_host_vars}
            ):
                return True
        return False

    def _visit_body(self, stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            self._visit_stmt(stmt)

    def _visit_stmt(self, stmt: ast.stmt) -> None:
        current = self.scopes[-1]
        if isinstance(stmt, ast.Import):
            self._handle_import(stmt)
        elif isinstance(stmt, ast.ImportFrom):
            self._handle_import_from(stmt)
        elif isinstance(stmt, ast.Assign):
            binding = self._rhs_client_binding(stmt.value)
            is_host = self._rhs_is_ollama_host(stmt.value)
            for target in stmt.targets:
                t_name = _dotted_name(target)
                if t_name:
                    if binding is not None:
                        self._bind_target(t_name, binding)
                    else:
                        self._invalidate_target(target)
                    if is_host:
                        current.ollama_host_vars.add(t_name)
                else:
                    self._invalidate_target(target)
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                binding = self._rhs_client_binding(stmt.value)
                is_host = self._rhs_is_ollama_host(stmt.value)
                t_name = _dotted_name(stmt.target)
                if t_name:
                    if binding is not None:
                        self._bind_target(t_name, binding)
                    else:
                        self._invalidate_target(stmt.target)
                    if is_host:
                        current.ollama_host_vars.add(t_name)
                else:
                    self._invalidate_target(stmt.target)
        elif isinstance(stmt, ast.AugAssign):
            self._visit_expr(stmt.value)
            self._invalidate_target(stmt.target)
        elif isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                self._invalidate_target(target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                binding = self._rhs_client_binding(item.context_expr)
                if item.optional_vars is not None:
                    t_name = _dotted_name(item.optional_vars)
                    if t_name and binding is not None:
                        self._bind_target(t_name, binding)
                    else:
                        self._invalidate_target(item.optional_vars)
            self._visit_body(stmt.body)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                self._visit_expr(dec)
            for default in stmt.args.defaults:
                self._visit_expr(default)
            for kw_default in stmt.args.kw_defaults:
                if kw_default is not None:
                    self._visit_expr(kw_default)
            fn_scope = _LexicalScope(
                is_init_method=(
                    stmt.name == "__init__"
                    and len(self.scopes) >= 1
                    and self.scopes[-1].is_class
                )
            )
            # Function parameters shadow outer client/alias names conservatively.
            all_args = [
                *stmt.args.posonlyargs,
                *stmt.args.args,
                *stmt.args.kwonlyargs,
            ]
            if stmt.args.vararg is not None:
                all_args.append(stmt.args.vararg)
            if stmt.args.kwarg is not None:
                all_args.append(stmt.args.kwarg)
            for arg in all_args:
                fn_scope.client_vars[arg.arg] = None
                fn_scope.symbol_aliases[arg.arg] = None
                fn_scope.module_aliases[arg.arg] = None
            # Function name itself binds in enclosing scope, invalidating any same-name alias.
            if stmt.name in _lookup_symbol_aliases(self.scopes):
                current.symbol_aliases[stmt.name] = None
            if stmt.name in _lookup_module_aliases(self.scopes):
                current.module_aliases[stmt.name] = None
            if stmt.name in _lookup_client_vars(self.scopes):
                current.client_vars[stmt.name] = None
            self.scopes.append(fn_scope)
            try:
                self._visit_body(stmt.body)
                if fn_scope.is_init_method and len(self.scopes) >= 2 and self.scopes[-2].is_class:
                    # Propagate final merged __init__ self.<attr> bindings (including None)
                    # once all branches in __init__ have been conservatively resolved.
                    final_init_scope = self.scopes[-1]
                    for attr, val in final_init_scope.self_attrs.items():
                        self.scopes[-2].self_attrs[attr] = val
            finally:
                self.scopes.pop()
        elif isinstance(stmt, ast.ClassDef):
            for dec in stmt.decorator_list:
                self._visit_expr(dec)
            for base in stmt.bases:
                self._visit_expr(base)
            for kw in stmt.keywords:
                self._visit_expr(kw.value)
            # Class name shadows any same-name imported SDK symbol (e.g., class OpenAI: pass).
            if stmt.name in _lookup_symbol_aliases(self.scopes):
                current.symbol_aliases[stmt.name] = None
            if stmt.name in _lookup_module_aliases(self.scopes):
                current.module_aliases[stmt.name] = None
            if stmt.name in _lookup_client_vars(self.scopes):
                current.client_vars[stmt.name] = None
            self.scopes.append(_LexicalScope(is_class=True))
            try:
                self._visit_body(stmt.body)
            finally:
                self.scopes.pop()
        elif isinstance(stmt, ast.If):
            self._visit_expr(stmt.test)
            saved = current.copy()
            self.scopes[-1] = saved.copy()
            self._visit_body(stmt.body)
            branches = [self.scopes[-1]]
            if stmt.orelse:
                self.scopes[-1] = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scopes[-1])
            self.scopes[-1] = saved
            _merge_branch_scopes(saved, branches, exhaustive=bool(stmt.orelse))
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._visit_expr(stmt.iter)
            saved = current.copy()
            self.scopes[-1] = saved.copy()
            self._invalidate_target(stmt.target)
            self._visit_body(stmt.body)
            branches = [self.scopes[-1]]
            if stmt.orelse:
                self.scopes[-1] = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scopes[-1])
            self.scopes[-1] = saved
            _merge_branch_scopes(saved, branches, exhaustive=False)
        elif isinstance(stmt, ast.While):
            self._visit_expr(stmt.test)
            saved = current.copy()
            self.scopes[-1] = saved.copy()
            self._visit_body(stmt.body)
            branches = [self.scopes[-1]]
            if stmt.orelse:
                self.scopes[-1] = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scopes[-1])
            self.scopes[-1] = saved
            _merge_branch_scopes(saved, branches, exhaustive=False)
        elif isinstance(stmt, ast.Try):
            saved = current.copy()
            self.scopes[-1] = saved.copy()
            self._visit_body(stmt.body)
            try_scope = self.scopes[-1]
            branches = [try_scope]
            for handler in stmt.handlers:
                h_scope = saved.copy()
                self.scopes[-1] = h_scope
                if handler.name:
                    h_scope.client_vars[handler.name] = None
                    h_scope.ollama_host_vars.discard(handler.name)
                self._visit_body(handler.body)
                branches.append(self.scopes[-1])
            if stmt.orelse:
                # Python executes `else` only when the `try` body finished without raising.
                self.scopes[-1] = try_scope
                self._visit_body(stmt.orelse)
                branches[0] = self.scopes[-1]
            self.scopes[-1] = saved
            _merge_branch_scopes(saved, branches, exhaustive=bool(stmt.handlers))
            if stmt.finalbody:
                self._visit_body(stmt.finalbody)
        elif isinstance(stmt, ast.Global):
            # Full global flow analysis is deferred; conservatively invalidate bindings.
            global_scope = self.scopes[0]
            for name in stmt.names:
                current.client_vars[name] = None
                global_scope.client_vars[name] = None
                current.ollama_host_vars.discard(name)
                global_scope.ollama_host_vars.discard(name)
        elif isinstance(stmt, ast.Nonlocal):
            # Full nonlocal flow analysis is deferred; conservatively invalidate bindings.
            for name in stmt.names:
                current.client_vars[name] = None
                current.ollama_host_vars.discard(name)
                for outer in reversed(self.scopes[:-1]):
                    if outer.is_class:
                        continue
                    if name in outer.client_vars or name in outer.ollama_host_vars:
                        outer.client_vars[name] = None
                        outer.ollama_host_vars.discard(name)
                        break
        elif isinstance(stmt, ast.Expr):
            self._visit_expr(stmt.value)
        elif isinstance(stmt, ast.Return) and stmt.value is not None:
            self._visit_expr(stmt.value)
        elif isinstance(stmt, ast.Raise):
            if stmt.exc is not None:
                self._visit_expr(stmt.exc)
            if stmt.cause is not None:
                self._visit_expr(stmt.cause)
        elif isinstance(stmt, ast.Assert):
            self._visit_expr(stmt.test)
            if stmt.msg is not None:
                self._visit_expr(stmt.msg)
        else:
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.stmt):
                    self._visit_stmt(child)
                elif isinstance(child, ast.expr):
                    self._visit_expr(child)


def _analyze_python_file(
    file: ScannedFile,
    raw_lines: list[str],
    accumulators: dict[str, _ProviderAccumulator],
) -> bool:
    """Analyze a single Python file via lexically scoped stdlib AST traversal."""
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return False

    docstring_node_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                docstring_node_ids.add(id(first.value))

    analyzer = _PythonLLMAnalyzer(file, raw_lines, accumulators, docstring_node_ids)
    analyzer._visit_body(tree.body)
    return True


# Lightweight JS/TS import and binding patterns (full JS/TS AST remains deferred).
_JS_ESM_DEFAULT_AND_NAMED_RE = re.compile(
    r"""^\s*import\s+([A-Za-z_$][\w$]*)\s*(?:,\s*\{([^}]*)\})?\s*from\s+['"]([^'"]+)['"]"""
)
_JS_ESM_NAMED_RE = re.compile(
    r"""^\s*import\s+(type\s+)?\{([^}]*)\}\s*from\s+['"]([^'"]+)['"]"""
)
_JS_ESM_NS_RE = re.compile(
    r"""^\s*import\s+\*\s+as\s+([A-Za-z_$][\w$]*)\s+from\s+['"]([^'"]+)['"]"""
)
_JS_CJS_DEFAULT_RE = re.compile(
    r"""^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*require\s*\(\s*['"]([^'"]+)['"]\s*\)"""
)
_JS_CJS_DESTRUCT_RE = re.compile(
    r"""^\s*(?:const|let|var)\s+\{([^}]*)\}\s*=\s*require\s*\(\s*['"]([^'"]+)['"]\s*\)"""
)
_JS_ASSIGN_NEW_RE = re.compile(
    r"""^\s*(?:(?:export\s+)?(?:const|let|var)\s+)?([A-Za-z_$][\w$]*)\s*=\s*new\s+([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?)\s*\("""
)
_JS_BARE_NEW_RE = re.compile(
    r"""\bnew\s+([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?)\s*\("""
)
_JS_ASSIGN_GENERIC_RE = re.compile(
    r"""^\s*(?:(?:export\s+)?(?:const|let|var)\s+)?([A-Za-z_$][\w$]*)\s*=(?!=)"""
)
_JS_CALL_RE = re.compile(
    r"""\b([A-Za-z_$][\w$]*)\.([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\("""
)
_JS_CLASS_DECL_RE = re.compile(r"""^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)""")
_JS_MODEL_PROP_RE = re.compile(
    r"""\b(?:model|modelName|modelId)\s*:\s*(?:(['"`])([^'"`]+)\1|([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*))"""
)
_JS_SPEC_BY_PKG: dict[str, _LLMProviderSpec] = {
    pkg: spec for spec in _PROVIDER_SPECS for pkg in spec.js_packages
}


def _parse_js_named_specifiers(spec_text: str) -> list[tuple[str, str]]:
    """Parse ``Foo, Bar as B`` or CJS ``Foo, Bar: B`` into ``(imported, local)`` pairs."""
    pairs: list[tuple[str, str]] = []
    for raw in spec_text.split(","):
        token = raw.strip()
        if not token or token.startswith("type "):
            continue
        if " as " in token:
            orig, local = token.split(" as ", 1)
            pairs.append((orig.strip(), local.strip()))
        elif ":" in token:
            orig, local = token.split(":", 1)
            pairs.append((orig.strip(), local.strip()))
        else:
            pairs.append((token, token))
    return pairs


def _analyze_js_ts_file(
    file: ScannedFile,
    raw_lines: list[str],
    accumulators: dict[str, _ProviderAccumulator],
) -> None:
    """Detect JS/TS LLM SDK usage tied to actual imported bindings (comment-safe)."""
    code_lines = _filter_non_python_lines(file.extension.lower(), raw_lines)
    # local_name -> (provider_id, imported_symbol) where "default" / "*" denote default/ns.
    symbol_bindings: dict[str, tuple[str, str] | None] = {}
    namespace_bindings: dict[str, str | None] = {}
    client_vars: dict[str, str | None] = {}

    def _record_js_import(spec: _LLMProviderSpec, pkg: str, line_no: int, raw_line: str) -> None:
        accumulators[spec.provider_id].add_import(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=raw_line,
                collector="llm_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details={
                    "provider": spec.provider_id,
                    "detection_method": "js_ts_import",
                    "evidence_kind": "import",
                    "imported_module": pkg,
                },
            )
        )

    def _resolve_js_constructor(ctor: str) -> str | None:
        if "." in ctor:
            ns_name, cls_name = ctor.split(".", 1)
            pid = namespace_bindings.get(ns_name)
            if pid and cls_name in _SPEC_BY_ID[pid].js_named_constructors:
                return pid
            return None
        bound = symbol_bindings.get(ctor)
        if bound is None:
            return None
        pid, imported_sym = bound
        spec = _SPEC_BY_ID[pid]
        if imported_sym == "default" and spec.js_default_is_constructor:
            return pid
        if imported_sym == "*" and spec.js_default_is_constructor:
            return pid
        if imported_sym in spec.js_named_constructors:
            return pid
        return None

    def _extract_js_model_prop(pid: str, text_window: str) -> str | None:
        acc = accumulators[pid]
        for mm in _JS_MODEL_PROP_RE.finditer(text_window):
            literal, dyn_expr = mm.group(2), mm.group(3)
            if literal is not None:
                if "${" in literal:
                    acc.dynamic_model_refs += 1
                    return None
                clean = _sanitize_model_literal(literal)
                if clean:
                    acc.explicit_models.add(clean)
                    return clean
                return None
            if dyn_expr:
                acc.dynamic_model_refs += 1
                return None
        return None

    def _window_from_line(start_idx: int) -> str:
        # Capture short multi-line JS/TS call option objects without crossing statements.
        first = code_lines[start_idx]
        if ")" in first or ";" in first:
            return first
        parts = [first]
        for offset in range(1, 5):
            idx = start_idx + offset
            if idx >= len(code_lines):
                break
            nxt = code_lines[idx]
            parts.append(nxt)
            if ")" in nxt or ";" in nxt:
                break
        return " ".join(parts)

    for line_no, (raw_line, code_line) in enumerate(
        zip(raw_lines, code_lines, strict=False), start=1
    ):
        if not code_line.strip():
            continue

        # 1. Explicit Ollama HTTP endpoint check (strict host:11434 or OLLAMA_* context).
        if _OLLAMA_EXPLICIT_URL_RE.search(code_line) or (
            _OLLAMA_API_PATH_RE.search(code_line) and _OLLAMA_CONFIG_CTX_RE.search(code_line)
        ):
            accumulators["ollama"].add_inferred(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=raw_line,
                    collector="llm_detector",
                    status=EvidenceStatus.INFERRED,
                    confidence=0.7,
                    details={
                        "provider": "ollama",
                        "detection_method": "http_endpoint_pattern",
                        "evidence_kind": "http_endpoint",
                    },
                ),
                "http_endpoint",
            )

        # 2. Import declarations (ESM + CommonJS).
        if m := _JS_ESM_NS_RE.match(code_line):
            local, pkg = m.group(1), m.group(2)
            spec = _JS_SPEC_BY_PKG.get(pkg)
            if spec:
                namespace_bindings[local] = spec.provider_id
                _record_js_import(spec, pkg, line_no, raw_line)
            continue
        if m := _JS_ESM_NAMED_RE.match(code_line):
            is_type_only, named_text, pkg = m.group(1), m.group(2), m.group(3)
            if is_type_only:
                continue
            spec = _JS_SPEC_BY_PKG.get(pkg)
            if spec:
                _record_js_import(spec, pkg, line_no, raw_line)
                for orig, local in _parse_js_named_specifiers(named_text):
                    symbol_bindings[local] = (spec.provider_id, orig)
            continue
        if m := _JS_ESM_DEFAULT_AND_NAMED_RE.match(code_line):
            default_local, named_text, pkg = m.group(1), m.group(2), m.group(3)
            spec = _JS_SPEC_BY_PKG.get(pkg)
            if spec:
                _record_js_import(spec, pkg, line_no, raw_line)
                symbol_bindings[default_local] = (spec.provider_id, "default")
                if spec.js_namespace_calls:
                    namespace_bindings[default_local] = spec.provider_id
                if named_text:
                    for orig, local in _parse_js_named_specifiers(named_text):
                        symbol_bindings[local] = (spec.provider_id, orig)
            continue
        if m := _JS_CJS_DEFAULT_RE.match(code_line):
            local, pkg = m.group(1), m.group(2)
            spec = _JS_SPEC_BY_PKG.get(pkg)
            if spec:
                _record_js_import(spec, pkg, line_no, raw_line)
                symbol_bindings[local] = (spec.provider_id, "*")
                namespace_bindings[local] = spec.provider_id
            continue
        if m := _JS_CJS_DESTRUCT_RE.match(code_line):
            named_text, pkg = m.group(1), m.group(2)
            spec = _JS_SPEC_BY_PKG.get(pkg)
            if spec:
                _record_js_import(spec, pkg, line_no, raw_line)
                for orig, local in _parse_js_named_specifiers(named_text):
                    symbol_bindings[local] = (spec.provider_id, orig)
            continue

        # 3. Local class declarations invalidate same-name imported constructors.
        if m := _JS_CLASS_DECL_RE.match(code_line):
            cls_name = m.group(1)
            if cls_name in symbol_bindings:
                symbol_bindings[cls_name] = None
            if cls_name in namespace_bindings:
                namespace_bindings[cls_name] = None
            if cls_name in client_vars:
                client_vars[cls_name] = None
            continue

        # 4. Constructor assignment (e.g., const client = new OpenAI(...)).
        if m := _JS_ASSIGN_NEW_RE.match(code_line):
            var_name, ctor = m.group(1), m.group(2)
            pid = _resolve_js_constructor(ctor)
            if pid:
                client_vars[var_name] = pid
                model_name = _extract_js_model_prop(pid, _window_from_line(line_no - 1))
                details: dict[str, object] = {
                    "provider": pid,
                    "detection_method": "js_ts_init",
                    "evidence_kind": "client_init",
                    "callee": f"new {ctor}",
                }
                if model_name is not None:
                    details["model_name"] = model_name
                accumulators[pid].add_active(
                    make_line_evidence(
                        file,
                        line_number=line_no,
                        snippet=raw_line,
                        collector="llm_detector",
                        status=EvidenceStatus.SOURCE_CONFIRMED,
                        confidence=0.92,
                        details=details,
                    ),
                    "client_init",
                )
            else:
                client_vars[var_name] = None
            continue

        # 5. Bare constructor call without assignment.
        for new_m in _JS_BARE_NEW_RE.finditer(code_line):
            pid = _resolve_js_constructor(new_m.group(1))
            if pid:
                model_name = _extract_js_model_prop(pid, _window_from_line(line_no - 1))
                details = {
                    "provider": pid,
                    "detection_method": "js_ts_init",
                    "evidence_kind": "client_init",
                    "callee": f"new {new_m.group(1)}",
                }
                if model_name is not None:
                    details["model_name"] = model_name
                accumulators[pid].add_active(
                    make_line_evidence(
                        file,
                        line_number=line_no,
                        snippet=raw_line,
                        collector="llm_detector",
                        status=EvidenceStatus.SOURCE_CONFIRMED,
                        confidence=0.92,
                        details=details,
                    ),
                    "client_init",
                )

        # 6. Calls on verified namespace bindings or tracked client variables.
        for call_m in _JS_CALL_RE.finditer(code_line):
            receiver, method_path = call_m.group(1), call_m.group(2)
            ns_pid = namespace_bindings.get(receiver)
            if ns_pid and method_path in _SPEC_BY_ID[ns_pid].js_namespace_calls:
                model_name = _extract_js_model_prop(ns_pid, _window_from_line(line_no - 1))
                details = {
                    "provider": ns_pid,
                    "detection_method": "js_ts_call",
                    "evidence_kind": "inference_call",
                    "callee": f"{receiver}.{method_path}",
                }
                if model_name is not None:
                    details["model_name"] = model_name
                accumulators[ns_pid].add_active(
                    make_line_evidence(
                        file,
                        line_number=line_no,
                        snippet=raw_line,
                        collector="llm_detector",
                        status=EvidenceStatus.SOURCE_CONFIRMED,
                        confidence=0.94,
                        details=details,
                    ),
                    "inference_call",
                )
                continue
            var_pid = client_vars.get(receiver)
            if var_pid and method_path in _SPEC_BY_ID[var_pid].js_client_methods:
                model_name = _extract_js_model_prop(var_pid, _window_from_line(line_no - 1))
                details = {
                    "provider": var_pid,
                    "detection_method": "js_ts_call",
                    "evidence_kind": "inference_call",
                    "callee": f"{receiver}.{method_path}",
                }
                if model_name is not None:
                    details["model_name"] = model_name
                accumulators[var_pid].add_active(
                    make_line_evidence(
                        file,
                        line_number=line_no,
                        snippet=raw_line,
                        collector="llm_detector",
                        status=EvidenceStatus.SOURCE_CONFIRMED,
                        confidence=0.94,
                        details=details,
                    ),
                    "inference_call",
                )

        # 7. Generic reassignment invalidates stale client binding.
        if m := _JS_ASSIGN_GENERIC_RE.match(code_line):
            var_name = m.group(1)
            if var_name in client_vars:
                client_vars[var_name] = None


def _analyze_env_template_file(
    file: ScannedFile,
    raw_lines: list[str],
    accumulators: dict[str, _ProviderAccumulator],
) -> None:
    """Inspect KEY names only from safe env-template files (never values or real .env)."""
    for line_no, line in enumerate(raw_lines, start=1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_KEY_RE.match(line)
        if not match:
            continue
        key_name = match.group(1)
        for spec in _PROVIDER_SPECS:
            if key_name in spec.env_template_keys:
                accumulators[spec.provider_id].add_config(
                    make_line_evidence(
                        file,
                        line_number=line_no,
                        snippet=key_name,
                        collector="llm_detector",
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.85,
                        details={
                            "provider": spec.provider_id,
                            "detection_method": "env_template_key",
                            "evidence_kind": "env_template_key",
                            "key_name": key_name,
                        },
                    ),
                    f"env:{key_name}",
                )


def _index_manifest_dependencies(
    deps: list[DeclaredDependency],
    accumulators: dict[str, _ProviderAccumulator],
) -> None:
    dep_index: dict[str, list[DeclaredDependency]] = {}
    for dep in deps:
        base_norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        keys = {base_norm, normalize_package_name(dep.name, "python"), dep.name.strip().lower()}
        for key in keys:
            if key:
                dep_index.setdefault(key, []).append(dep)

    for spec in _PROVIDER_SPECS:
        acc = accumulators[spec.provider_id]
        for dep_name in (*spec.dependency_names, *spec.js_packages):
            lookup_keys = (
                normalize_package_name(dep_name, "python"),
                dep_name.strip().lower(),
            )
            for key in lookup_keys:
                for dep in dep_index.get(key, []):
                    dep_norm = dep.normalized_name or normalize_package_name(
                        dep.name, dep.ecosystem
                    )
                    dedup_key = (
                        dep.ecosystem,
                        dep_norm,
                        dep.manifest_file,
                        normalize_line_number(dep.line_number),
                        dep.group,
                    )
                    if dedup_key in acc.seen_dep_keys:
                        continue
                    acc.seen_dep_keys.add(dedup_key)
                    dep_line_no = normalize_line_number(dep.line_number)
                    clean_version = sanitize_version(dep.version)
                    acc.manifest_versions.append(clean_version)
                    manifest_details: dict[str, object] = {
                        "provider": spec.provider_id,
                        "detection_method": "manifest_dependency",
                        "evidence_kind": "manifest",
                        "ecosystem": dep.ecosystem,
                        "normalized_name": dep_norm,
                        "group": dep.group,
                    }
                    if clean_version is not None:
                        manifest_details["version"] = clean_version
                    acc.add_config(
                        EvidenceItem(
                            source=format_evidence_source(dep.manifest_file, dep_line_no),
                            file_path=dep.manifest_file,
                            line_start=dep_line_no,
                            line_end=dep_line_no,
                            snippet=sanitize_snippet(f"{dep.name} {dep.version or ''}".strip()),
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.9,
                            collector="llm_detector",
                            details=manifest_details,
                        ),
                        f"manifest:{dep_norm}:{dep.group}",
                    )


def detect_llms(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Discover LLM providers using AST-first source analysis and safe config inspection."""
    accumulators: dict[str, _ProviderAccumulator] = {
        spec.provider_id: _ProviderAccumulator() for spec in _PROVIDER_SPECS
    }
    py_parse_failures = 0

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        if not isinstance(f.content, str):
            if f.extension.lower() == ".py":
                py_parse_failures += 1
            continue
        filename_lower = (f.filename or f.relative_path.rsplit("/", 1)[-1]).lower()
        ext = f.extension.lower()
        raw_lines = f.content.splitlines()

        if filename_lower in _ENV_TEMPLATE_FILENAMES:
            _analyze_env_template_file(f, raw_lines, accumulators)
        elif ext == ".py":
            if not _analyze_python_file(f, raw_lines, accumulators):
                py_parse_failures += 1
        elif ext in _JS_TS_EXTS:
            _analyze_js_ts_file(f, raw_lines, accumulators)

    _index_manifest_dependencies(deps, accumulators)

    matches: list[TechnologyMatch] = []
    for spec in _PROVIDER_SPECS:
        acc = accumulators[spec.provider_id]
        if not (
            acc.active_evidence
            or acc.import_evidence
            or acc.inferred_evidence
            or acc.config_evidence
        ):
            continue

        explicit_models = sorted(acc.explicit_models)[:_MAX_EXPLICIT_MODELS]
        extra_notes: list[str] = []
        if explicit_models:
            extra_notes.append(f"Explicit model(s): {', '.join(explicit_models)}.")
        if acc.dynamic_model_refs > 0:
            extra_notes.append(
                f"Observed {acc.dynamic_model_refs} dynamic model expression(s) (not inferred)."
            )

        if acc.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            evidence = acc.active_evidence + acc.import_evidence[:2] + acc.config_evidence[:2]
            note = spec.active_note
        elif acc.import_evidence or acc.inferred_evidence:
            status = EvidenceStatus.INFERRED
            evidence = (
                acc.import_evidence[:3] + acc.inferred_evidence[:3] + acc.config_evidence[:2]
            )
            if acc.import_evidence:
                note = (
                    "SDK import observed in source without confirmed client initialization "
                    "or inference call."
                )
            else:
                note = (
                    "Partial provider endpoint signal observed in source without confirmed "
                    "SDK client integration."
                )
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            evidence = acc.config_evidence[:_MAX_CONFIG_EVIDENCE]
            note = (
                "Declared in dependency manifest or environment template; "
                "no active source usage confirmed."
            )

        if py_parse_failures > 0 and status != EvidenceStatus.SOURCE_CONFIRMED:
            extra_notes.append(
                f"{py_parse_failures} Python file(s) failed AST parsing; "
                "source integration status may be incomplete."
            )

        # Attach match-level model/parse metadata on the primary evidence item cleanly.
        if evidence:
            enriched_details = dict(evidence[0].details)
            if explicit_models:
                enriched_details["explicit_models"] = explicit_models
            if acc.dynamic_model_refs > 0:
                enriched_details["dynamic_model_refs"] = acc.dynamic_model_refs
            if py_parse_failures > 0:
                enriched_details["source_parse_errors"] = py_parse_failures
                if status != EvidenceStatus.SOURCE_CONFIRMED:
                    enriched_details["source_verification"] = "unknown"
            evidence[0] = evidence[0].model_copy(update={"details": enriched_details})

        if extra_notes:
            note = f"{note} {' '.join(extra_notes)}"

        matches.append(
            TechnologyMatch(
                name=spec.display_name,
                category="llm_provider",
                version=pick_manifest_version(acc.manifest_versions),
                status=status,
                evidence=evidence,
                notes=note,
            )
        )
    return matches
