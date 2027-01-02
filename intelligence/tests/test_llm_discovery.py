"""Focused tests for AST-backed LLM provider discovery (Phase B1)."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.discovery.llms import detect_llms
from intelligence.evidence.collector import sanitize_snippet
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _src_file(
    rel_path: str,
    content: str,
    *,
    ext: str = ".py",
    lang: str = "python",
    category: str = "code",
) -> ScannedFile:
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path("/virtual") / rel_path,
        extension=ext,
        language=lang,
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        category=category,
    )


def _dep(name: str, *, ecosystem: str = "python", line_number: int | None = 1) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=">=1.0.0",
        manifest_file="requirements.txt",
        line_number=line_number,
        ecosystem=ecosystem,
        group="production",
    )


def test_all_six_providers_source_confirmed_with_explicit_models() -> None:
    files = [
        _src_file(
            "openai_client.py",
            "from openai import OpenAI, AsyncOpenAI\n"
            "client = OpenAI()\n"
            "async_client = AsyncOpenAI()\n"
            "resp = client.chat.completions.create(model='gpt-4o', messages=[])\n",
        ),
        _src_file(
            "anthropic_client.py",
            "from anthropic import Anthropic, AsyncAnthropic\n"
            "client = Anthropic()\n"
            "msg = client.messages.create(model='claude-3-5-sonnet', messages=[])\n",
        ),
        _src_file(
            "gemini_client.py",
            "from google import genai\n"
            "import google.generativeai as palm\n"
            "client = genai.Client()\n"
            "out = client.models.generate_content(model='gemini-2.0-flash', contents='hi')\n"
            "gm = palm.GenerativeModel('gemini-1.5-pro')\n",
        ),
        _src_file(
            "ollama_client.py",
            "import ollama\n"
            "from langchain_ollama import ChatOllama\n"
            "ollama.chat(model='llama3.2', messages=[])\n"
            "llm = ChatOllama(model='qwen2.5:7b')\n"
            "llm.invoke('hello')\n",
        ),
        _src_file(
            "hf_client.py",
            "from transformers import pipeline, AutoModelForCausalLM\n"
            "from huggingface_hub import InferenceClient\n"
            "gen = pipeline('text-generation', model='gpt2')\n"
            "gen('hello')\n"
            "model = AutoModelForCausalLM.from_pretrained('meta-llama/Llama-3.2-1B')\n"
            "ic = InferenceClient('mistralai/Mistral-7B-Instruct-v0.2')\n"
            "ic.text_generation('hi')\n",
        ),
        _src_file(
            "groq_client.py",
            "from groq import Groq, AsyncGroq\n"
            "from langchain_groq import ChatGroq\n"
            "client = Groq()\n"
            "client.chat.completions.create(model='llama-3.3-70b-versatile', messages=[])\n"
            "chat = ChatGroq(model='mixtral-8x7b-32768')\n",
        ),
    ]

    matches = {m.name: m for m in detect_llms(files, [])}
    assert set(matches.keys()) == {
        "OpenAI SDK / Compatible API",
        "Anthropic SDK",
        "Google Gemini SDK",
        "Ollama",
        "Hugging Face",
        "Groq",
    }

    for name, match in matches.items():
        assert match.status == EvidenceStatus.SOURCE_CONFIRMED, name
        assert match.evidence[0].collector == "llm_detector"
        assert match.evidence[0].line_start is not None

    assert matches["OpenAI SDK / Compatible API"].evidence[0].details["explicit_models"] == [
        "gpt-4o"
    ]
    assert matches["Anthropic SDK"].evidence[0].details["explicit_models"] == [
        "claude-3-5-sonnet"
    ]
    assert matches["Google Gemini SDK"].evidence[0].details["explicit_models"] == [
        "gemini-1.5-pro",
        "gemini-2.0-flash",
    ]
    assert matches["Ollama"].evidence[0].details["explicit_models"] == [
        "llama3.2",
        "qwen2.5:7b",
    ]
    assert matches["Hugging Face"].evidence[0].details["explicit_models"] == [
        "gpt2",
        "meta-llama/Llama-3.2-1B",
        "mistralai/Mistral-7B-Instruct-v0.2",
    ]
    assert matches["Groq"].evidence[0].details["explicit_models"] == [
        "llama-3.3-70b-versatile",
        "mixtral-8x7b-32768",
    ]


def test_false_positives_blocked_for_comments_docstrings_and_ordinary_names() -> None:
    files = [
        _src_file(
            "comments_and_docs.py",
            '"""Uses OpenAI(), Anthropic(), Groq(), InferenceClient(), and http://localhost:11434/api/generate."""\n'
            "# from openai import OpenAI\n"
            "# client = Groq()\n"
            "# model = genai.Client()\n"
            "def example() -> str:\n"
            '    """pipeline(\'text-generation\') and ollama.chat()"""\n'
            "    return 'ok'\n",
        ),
        _src_file(
            "ordinary_symbols.py",
            "class OpenAI:\n"
            "    pass\n"
            "Groq = 'custom-label'\n"
            "def pipeline(name: str) -> str:\n"
            "    return name\n"
            "x = OpenAI()\n"
            "y = pipeline('data')\n"
            "class LocalClient:\n"
            "    def create(self) -> None:\n"
            "        pass\n",
        ),
        _src_file(
            "relative_fake.py",
            "from .openai import OpenAI\n"
            "client = OpenAI()\n",
        ),
    ]
    assert detect_llms(files, []) == []


def test_distinguishes_manifest_only_import_only_and_dynamic_models() -> None:
    files = [
        _src_file(
            "import_only.py",
            "from anthropic import Anthropic\n",
        ),
        _src_file(
            "dynamic_model.py",
            "import os\n"
            "from openai import OpenAI\n"
            "client = OpenAI()\n"
            "client.chat.completions.create(model=os.getenv('MODEL_NAME'), messages=[])\n",
        ),
        _src_file(
            "ollama_url_only.py",
            "ENDPOINT = 'http://localhost:11434/api/generate'\n",
        ),
    ]
    deps = [_dep("groq"), _dep("transformers")]
    matches = {m.name: m for m in detect_llms(files, deps)}

    # Manifest-only stays CONFIGURATION_CONFIRMED (never SOURCE_CONFIRMED or model inferred).
    assert matches["Groq"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert "explicit_models" not in matches["Groq"].evidence[0].details
    assert matches["Hugging Face"].status == EvidenceStatus.CONFIGURATION_CONFIRMED

    # Import-only (no init/call) is INFERRED.
    assert matches["Anthropic SDK"].status == EvidenceStatus.INFERRED
    assert "without confirmed client initialization" in (matches["Anthropic SDK"].notes or "").lower()

    # Dynamic model expression does not fabricate a model name.
    openai_match = matches["OpenAI SDK / Compatible API"]
    assert openai_match.status == EvidenceStatus.SOURCE_CONFIRMED
    assert "explicit_models" not in openai_match.evidence[0].details
    assert openai_match.evidence[0].details["dynamic_model_refs"] == 1
    assert "dynamic model expression" in (openai_match.notes or "").lower()

    # Bare HTTP endpoint literal without SDK binding is INFERRED.
    assert matches["Ollama"].status == EvidenceStatus.INFERRED


def test_env_template_reads_keys_only_and_real_env_ignored() -> None:
    sentinel_env = "sk-ENV_FILE_MUST_NOT_BE_READ_999"
    sentinel_template = "gsk_TEMPLATE_VAL_MUST_NOT_LEAK_888"

    env_real = _src_file(
        ".env",
        f"OPENAI_API_KEY={sentinel_env}\nGROQ_API_KEY={sentinel_env}\n",
        ext="",
        lang="other",
        category="config",
    )
    env_example = _src_file(
        ".env.example",
        f"# Provider config\n"
        f"GROQ_API_KEY={sentinel_template}\n"
        f"HF_TOKEN={sentinel_template}\n"
        f"GEMINI_API_KEY={sentinel_template}\n",
        ext=".example",
        lang="other",
        category="config",
    )

    matches = {m.name: m for m in detect_llms([env_real, env_example], [])}
    assert set(matches.keys()) == {"Groq", "Hugging Face", "Google Gemini SDK"}
    assert "OpenAI SDK / Compatible API" not in matches

    for match in matches.values():
        assert match.status == EvidenceStatus.CONFIGURATION_CONFIRMED
        serialized = json.dumps(match.model_dump(mode="json"))
        assert sentinel_env not in serialized
        assert sentinel_template not in serialized
        assert match.evidence[0].details["evidence_kind"] == "env_template_key"


def test_syntax_error_preserves_uncertainty_and_redacts_credentials() -> None:
    openai_sentinel = "sk-SYNTAXERRORKEY1234567890ABCDEF"
    gemini_sentinel = "AIzaTESTEXAMPLEKEY1234567890ABCDEF"

    files = [
        _src_file(
            "broken.py",
            f'from openai import OpenAI\nclient = OpenAI(api_key="{openai_sentinel}\n',
        ),
        _src_file(
            "good.py",
            "import google.generativeai as genai\n"
            f'genai.configure(api_key="{gemini_sentinel}")\n'
            "model = genai.GenerativeModel('gemini-2.0-flash')\n",
        ),
    ]
    deps = [_dep("openai")]
    matches = {m.name: m for m in detect_llms(files, deps)}

    # Valid file still detects Gemini with redacted credentials.
    gemini = matches["Google Gemini SDK"]
    assert gemini.status == EvidenceStatus.SOURCE_CONFIRMED
    assert gemini_sentinel not in json.dumps(gemini.model_dump(mode="json"))

    # Broken file must NOT yield SOURCE_CONFIRMED OpenAI; uncertainty is preserved.
    openai_match = matches["OpenAI SDK / Compatible API"]
    assert openai_match.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert openai_match.evidence[0].details["source_parse_errors"] == 1
    assert openai_match.evidence[0].details["source_verification"] == "unknown"
    assert "failed ast parsing" in (openai_match.notes or "").lower()
    assert openai_sentinel not in json.dumps(openai_match.model_dump(mode="json"))


def test_js_ts_detection_and_service_integration(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("groq>=0.11.0\n", encoding="utf-8")
    (tmp_path / "llm.py").write_text(
        "from groq import Groq\n"
        "client = Groq()\n"
        "client.chat.completions.create(model='llama-3.1-8b-instant', messages=[])\n",
        encoding="utf-8",
    )
    (tmp_path / "web.ts").write_text(
        "// import OpenAI from 'openai';\n"
        "import Anthropic from '@anthropic-ai/sdk';\n"
        "const client = new Anthropic();\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_b1_llm", tmp_path)
    llms = {m.name: m for m in report.llms}
    assert set(llms.keys()) == {"Groq", "Anthropic SDK"}
    assert llms["Groq"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert llms["Anthropic SDK"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert any(f.category == "llm" and "Groq" in f.title for f in report.findings)
    assert not any(f.id == "proj_b1_llm:intel:no_llm" for f in report.findings)


def test_python_client_scoping_reassignment_nesting_and_invalidation() -> None:
    files = [
        _src_file(
            "two_funcs.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "\n"
            "def call_openai():\n"
            "    client = OpenAI()\n"
            "    return client.chat.completions.create(model='gpt-4o', messages=[])\n"
            "\n"
            "def call_groq():\n"
            "    client = Groq()\n"
            "    return client.chat.completions.create(model='llama-3.3-70b', messages=[])\n",
        ),
        _src_file(
            "sequential_reassign.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "client = OpenAI()\n"
            "client.chat.completions.create(model='gpt-4.1-mini', messages=[])\n"
            "client = Groq()\n"
            "client.chat.completions.create(model='mixtral-8x7b-32768', messages=[])\n"
            "client = make_unknown_client()\n"
            "client.chat.completions.create(model='unknown-after-invalidation', messages=[])\n",
        ),
        _src_file(
            "nested_and_params.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "def outer():\n"
            "    client = OpenAI()\n"
            "    def inner():\n"
            "        client = Groq()\n"
            "        return client.chat.completions.create(model='llama-3.1-8b-instant', messages=[])\n"
            "    return client.chat.completions.create(model='gpt-4o-mini', messages=[])\n"
            "def param_shadow(client):\n"
            "    return client.chat.completions.create(model='shadowed-param-model', messages=[])\n",
        ),
        _src_file(
            "branch_ambiguous.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "def choose(flag: bool):\n"
            "    client = OpenAI()\n"
            "    if flag:\n"
            "        client = Groq()\n"
            "    return client.chat.completions.create(model='ambiguous-branch-model', messages=[])\n",
        ),
        _src_file(
            "class_self.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "class Service:\n"
            "    def __init__(self):\n"
            "        self.client = OpenAI()\n"
            "    def run_default(self):\n"
            "        return self.client.chat.completions.create(model='gpt-4-turbo', messages=[])\n"
            "    def run_override(self):\n"
            "        self.client = Groq()\n"
            "        return self.client.chat.completions.create(model='gemma2-9b-it', messages=[])\n",
        ),
    ]

    matches = {m.name: m for m in detect_llms(files, [])}
    openai_models = set(matches["OpenAI SDK / Compatible API"].evidence[0].details["explicit_models"])
    groq_models = set(matches["Groq"].evidence[0].details["explicit_models"])

    assert openai_models == {"gpt-4o", "gpt-4.1-mini", "gpt-4o-mini", "gpt-4-turbo"}
    assert groq_models == {
        "llama-3.3-70b",
        "mixtral-8x7b-32768",
        "llama-3.1-8b-instant",
        "gemma2-9b-it",
    }
    # Invalidated, parameter-shadowed, and branch-ambiguous models must NOT be attributed.
    for unattributed in (
        "unknown-after-invalidation",
        "shadowed-param-model",
        "ambiguous-branch-model",
    ):
        assert unattributed not in openai_models
        assert unattributed not in groq_models


def test_ollama_http_detection_rejects_generic_routes_and_accepts_explicit_context() -> None:
    negatives = [
        _src_file(
            "routes.py",
            "@app.post('/api/chat')\n"
            "def chat_endpoint():\n"
            "    return {'ok': True}\n"
            "EMBED_PATH = '/api/embeddings'\n",
        ),
        _src_file(
            "server.js",
            "app.post('/api/generate', (req, res) => res.json({}));\n"
            "fetch('/api/chat', { method: 'POST' });\n",
            ext=".js",
            lang="javascript",
        ),
    ]
    assert detect_llms(negatives, []) == []

    positives = [
        _src_file(
            "gen.py",
            "URL = 'http://localhost:11434/api/generate'\n",
        ),
        _src_file(
            "chat.py",
            "URL = 'http://127.0.0.1:11434/api/chat'\n",
        ),
        _src_file(
            "env_cfg.py",
            "import os\n"
            "ollama_url = os.getenv('OLLAMA_BASE_URL', 'http://my-llm.internal')\n"
            "endpoint = f'{ollama_url}/api/generate'\n",
        ),
    ]
    for sample in positives:
        matches = {m.name: m for m in detect_llms([sample], [])}
        assert "Ollama" in matches, sample.relative_path
        assert matches["Ollama"].status == EvidenceStatus.INFERRED


def test_js_ts_binding_attribution_aliases_commonjs_and_false_positive_guards() -> None:
    # Unrelated new OpenAI() and getGenerativeModel() must stay INFERRED (import only).
    false_pos_files = [
        _src_file(
            "fake_openai.ts",
            'import { types } from "openai";\n'
            "class OpenAI {}\n"
            "const client = new OpenAI();\n",
            ext=".ts",
            lang="typescript",
        ),
        _src_file(
            "fake_gemini.ts",
            'import { GoogleGenerativeAI } from "@google/generative-ai";\n'
            "const other = makeHelper();\n"
            "other.getGenerativeModel({ model: 'gemini-2.0-flash' });\n",
            ext=".ts",
            lang="typescript",
        ),
        _src_file(
            "commented.ts",
            '// import OpenAI from "openai";\n'
            'const label = "new OpenAI()";\n',
            ext=".ts",
            lang="typescript",
        ),
    ]
    fp_matches = {m.name: m for m in detect_llms(false_pos_files, [])}
    assert fp_matches["OpenAI SDK / Compatible API"].status == EvidenceStatus.INFERRED
    assert fp_matches["Google Gemini SDK"].status == EvidenceStatus.INFERRED

    # Valid ESM aliases, namespace import, CommonJS require, and multiple providers.
    real_files = [
        _src_file(
            "multi_esm.ts",
            'import OAI from "openai";\n'
            'import { Groq as GqClient } from "groq-sdk";\n'
            'import * as ol from "ollama";\n'
            "const o = new OAI();\n"
            "o.chat.completions.create({});\n"
            "const g = new GqClient();\n"
            "g.chat.completions.create({});\n"
            "ol.chat({});\n",
            ext=".ts",
            lang="typescript",
        ),
        _src_file(
            "cjs_anth.js",
            'const { Anthropic } = require("@anthropic-ai/sdk");\n'
            "const client = new Anthropic();\n"
            "client.messages.create({});\n",
            ext=".js",
            lang="javascript",
        ),
    ]
    real_matches = {m.name: m for m in detect_llms(real_files, [])}
    for name in ("OpenAI SDK / Compatible API", "Groq", "Ollama", "Anthropic SDK"):
        assert real_matches[name].status == EvidenceStatus.SOURCE_CONFIRMED, name


def test_secret_like_model_literals_are_rejected_from_models_and_evidence() -> None:
    groq_val = "gsk_TESTGROQVAL1234567890ABCDEF"
    openai_val = "sk-TESTOPENAIVAL1234567890ABCD"
    openai_proj_val = "sk-proj-TESTPROJ_1234-567890ABCDEF"
    openai_svc_val = "sk-svcacct-TESTSVC_1234-567890ABCDEF"
    anth_val = "sk-ant-TESTANTHVAL1234567890ABCD"
    google_val = "AIzaTESTGOOGLEVAL1234567890ABCD"
    gh_val = "ghp_TESTGHVAL1234567890ABCDEF"
    aws_val = "AKIA1234567890ABCDEF"
    url_val = "https://user:pass99@internal.example.com/model"
    assign_val = "password=supersecretval99"

    sentinels = (
        groq_val,
        openai_val,
        openai_proj_val,
        openai_svc_val,
        anth_val,
        google_val,
        gh_val,
        aws_val,
        url_val,
        assign_val,
    )
    lines = ["from groq import Groq", "client = Groq()"]
    for val in sentinels:
        lines.append(f"client.chat.completions.create(model='{val}', messages=[])")
    # Confirm ordinary hyphenated names containing "sk-" as a substring are not rejected.
    lines.append("client.chat.completions.create(model='task-classification-v2', messages=[])")

    src = _src_file("bad_models.py", "\n".join(lines) + "\n")
    matches = {m.name: m for m in detect_llms([src], [])}
    groq = matches["Groq"]
    assert groq.status == EvidenceStatus.SOURCE_CONFIRMED
    assert groq.evidence[0].details["explicit_models"] == ["task-classification-v2"]
    serialized = json.dumps(groq.model_dump(mode="json"))
    for val in (
        groq_val,
        openai_val,
        openai_proj_val,
        openai_svc_val,
        anth_val,
        google_val,
        gh_val,
        aws_val,
        "pass99",
        "supersecretval99",
    ):
        assert val not in serialized

    # Verify redaction occurs before truncation past the 220-character boundary.
    padded_proj = f"{'x' * 212} api_key='{openai_proj_val}'"
    padded_svc = f"{'y' * 212} api_key='{openai_svc_val}'"
    sanitized_proj = sanitize_snippet(padded_proj)
    sanitized_svc = sanitize_snippet(padded_svc)
    assert sanitized_proj is not None and "sk-proj-" not in sanitized_proj
    assert sanitized_svc is not None and "sk-svcacct-" not in sanitized_svc


def test_anthropic_bedrock_vertex_async_and_aliases() -> None:
    src = _src_file(
        "anth_variants.py",
        "from anthropic import Anthropic as AnthClient, AsyncAnthropic, AnthropicBedrock, AnthropicVertex\n"
        "c1 = AnthClient()\n"
        "c1.messages.create(model='claude-3-5-sonnet', messages=[])\n"
        "c2 = AsyncAnthropic()\n"
        "c2.messages.create(model='claude-3-haiku', messages=[])\n"
        "c3 = AnthropicBedrock()\n"
        "c3.messages.create(model='anthropic.claude-3-5-sonnet-v2:0', messages=[])\n"
        "c4 = AnthropicVertex()\n"
        "c4.messages.create(model='claude-3-5-sonnet@20240620', messages=[])\n",
    )
    matches = {m.name: m for m in detect_llms([src], [])}
    assert set(matches.keys()) == {"Anthropic SDK"}
    anth = matches["Anthropic SDK"]
    assert anth.status == EvidenceStatus.SOURCE_CONFIRMED
    assert anth.evidence[0].details["explicit_models"] == [
        "anthropic.claude-3-5-sonnet-v2:0",
        "claude-3-5-sonnet",
        "claude-3-5-sonnet@20240620",
        "claude-3-haiku",
    ]


def test_try_except_else_finally_scope_restoration_and_branch_merging() -> None:
    files = [
        _src_file(
            "try_else_primary.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "try:\n"
            "    client = OpenAI()\n"
            "except ValueError:\n"
            "    client = Groq()\n"
            "else:\n"
            "    client.chat.completions.create(model='gpt-4o', messages=[])\n"
            "client.chat.completions.create(model='after-try-except-ambiguous', messages=[])\n",
        ),
        _src_file(
            "try_without_except.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "client = OpenAI()\n"
            "try:\n"
            "    client = Groq()\n"
            "    client.chat.completions.create(model='llama-in-try-only', messages=[])\n"
            "finally:\n"
            "    client.chat.completions.create(model='in-finally-no-except-ambiguous', messages=[])\n"
            "client.chat.completions.create(model='after-try-finally-ambiguous', messages=[])\n",
        ),
        _src_file(
            "try_multi_except_else_finally.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "from anthropic import Anthropic\n"
            "try:\n"
            "    client = OpenAI()\n"
            "    client.chat.completions.create(model='gpt-try-branch', messages=[])\n"
            "except ValueError:\n"
            "    client = Groq()\n"
            "    client.chat.completions.create(model='llama-except-one', messages=[])\n"
            "except RuntimeError:\n"
            "    client = Anthropic()\n"
            "    client.messages.create(model='claude-except-two', messages=[])\n"
            "else:\n"
            "    client.chat.completions.create(model='gpt-else-branch', messages=[])\n"
            "finally:\n"
            "    client.chat.completions.create(model='multi-finally-ambiguous', messages=[])\n",
        ),
        _src_file(
            "try_nested_if_before_else.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "def run(flag: bool):\n"
            "    try:\n"
            "        client = OpenAI()\n"
            "        if flag:\n"
            "            client = Groq()\n"
            "    except ValueError:\n"
            "        client = Groq()\n"
            "    else:\n"
            "        client.chat.completions.create(model='nested-if-try-else-ambiguous', messages=[])\n",
        ),
    ]

    matches = {m.name: m for m in detect_llms(files, [])}
    openai_models = set(matches["OpenAI SDK / Compatible API"].evidence[0].details["explicit_models"])
    groq_models = set(matches["Groq"].evidence[0].details["explicit_models"])
    anth_models = set(matches["Anthropic SDK"].evidence[0].details["explicit_models"])

    # Successful try/else paths attribute to their exact branch provider.
    assert openai_models == {"gpt-4o", "gpt-try-branch", "gpt-else-branch"}
    assert groq_models == {"llama-in-try-only", "llama-except-one"}
    assert anth_models == {"claude-except-two"}

    # Merged/ambiguous paths after diverging try/except/if branches must not guess.
    for unattributed in (
        "after-try-except-ambiguous",
        "in-finally-no-except-ambiguous",
        "after-try-finally-ambiguous",
        "multi-finally-ambiguous",
        "nested-if-try-else-ambiguous",
    ):
        assert unattributed not in openai_models
        assert unattributed not in groq_models
        assert unattributed not in anth_models


def test_init_self_client_propagation_and_class_isolation() -> None:
    files = [
        # A. Conditional override after initial assignment -> ambiguous in generate().
        _src_file(
            "init_conditional_override.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "class AIService:\n"
            "    def __init__(self, flag: bool):\n"
            "        self.client = OpenAI()\n"
            "        if flag:\n"
            "            self.client = Groq()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='cond-override-ambiguous', messages=[])\n",
        ),
        # B. Both branches assign different providers -> ambiguous in generate().
        _src_file(
            "init_both_branches.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "class AIService:\n"
            "    def __init__(self, flag: bool):\n"
            "        if flag:\n"
            "            self.client = OpenAI()\n"
            "        else:\n"
            "            self.client = Groq()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='both-branches-ambiguous', messages=[])\n",
        ),
        # B2. Single conditional branch with no prior assignment -> ambiguous in generate().
        _src_file(
            "init_single_branch.py",
            "from openai import OpenAI\n"
            "class AIService:\n"
            "    def __init__(self, flag: bool):\n"
            "        if flag:\n"
            "            self.client = OpenAI()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='single-branch-ambiguous', messages=[])\n",
        ),
        # C. Unconditional invalidation -> must NOT inherit stale OpenAI binding.
        _src_file(
            "init_invalidated.py",
            "from openai import OpenAI\n"
            "class AIService:\n"
            "    def __init__(self):\n"
            "        self.client = OpenAI()\n"
            "        self.client = make_unknown_client()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='invalidated-init-model', messages=[])\n",
        ),
        # D. Unconditional valid assignment + nested conditional in another class stays isolated.
        _src_file(
            "init_valid_and_two_classes.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "class OpenAIService:\n"
            "    def __init__(self):\n"
            "        self.client = OpenAI()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='gpt-4o-class-a', messages=[])\n"
            "class GroqService:\n"
            "    def __init__(self):\n"
            "        self.client = Groq()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='llama-class-b', messages=[])\n",
        ),
        # E. Nested if inside __init__ merges properly before class propagation.
        _src_file(
            "init_nested_if.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "class NestedService:\n"
            "    def __init__(self, a: bool, b: bool):\n"
            "        self.client = OpenAI()\n"
            "        if a:\n"
            "            if b:\n"
            "                self.client = Groq()\n"
            "    def generate(self):\n"
            "        self.client.chat.completions.create(model='nested-init-ambiguous', messages=[])\n",
        ),
    ]

    matches = {m.name: m for m in detect_llms(files, [])}
    openai_models = set(matches["OpenAI SDK / Compatible API"].evidence[0].details["explicit_models"])
    groq_models = set(matches["Groq"].evidence[0].details["explicit_models"])

    assert openai_models == {"gpt-4o-class-a"}
    assert groq_models == {"llama-class-b"}

    for unattributed in (
        "cond-override-ambiguous",
        "both-branches-ambiguous",
        "single-branch-ambiguous",
        "invalidated-init-model",
        "nested-init-ambiguous",
    ):
        assert unattributed not in openai_models
        assert unattributed not in groq_models


def test_global_and_nonlocal_conservatively_invalidate_outer_bindings() -> None:
    files = [
        _src_file(
            "global_mod.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "client = OpenAI()\n"
            "def swap():\n"
            "    global client\n"
            "    client = Groq()\n"
            "def use_after_swap():\n"
            "    client.chat.completions.create(model='after-global-ambiguous', messages=[])\n",
        ),
        _src_file(
            "nonlocal_mod.py",
            "from openai import OpenAI\n"
            "from groq import Groq\n"
            "def outer():\n"
            "    client = OpenAI()\n"
            "    def inner():\n"
            "        nonlocal client\n"
            "        client = Groq()\n"
            "    inner()\n"
            "    client.chat.completions.create(model='after-nonlocal-ambiguous', messages=[])\n",
        ),
    ]

    matches = {m.name: m for m in detect_llms(files, [])}
    openai_details = matches["OpenAI SDK / Compatible API"].evidence[0].details
    groq_details = matches["Groq"].evidence[0].details
    assert "explicit_models" not in openai_details
    assert "explicit_models" not in groq_details
