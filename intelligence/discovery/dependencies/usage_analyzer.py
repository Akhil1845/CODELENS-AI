"""Static dependency usage analyzer comparing declared dependencies to source imports.

Currently ships a Python stdlib AST analyzer (``PythonImportAnalyzer``) behind
the ``LanguageImportAnalyzer`` protocol so future analyzers (e.g., JavaScript
and TypeScript) can plug into ``analyze_dependency_usage`` without rewriting the
aggregation layer.

Accuracy and security guarantees:
    - Never executes uploaded repository code or installs packages.
    - Never inspects CodeLens AI's own installed virtual environment.
    - Never claims runtime execution or declares unimported packages "unused".
    - Never copies raw source lines or exception text into warnings or evidence.
"""

from __future__ import annotations

import ast
import dataclasses
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name

# Standard-library module names for Python runtime classification (no venv inspection).
_STDLIB_MODULES: frozenset[str] = frozenset(getattr(sys, "stdlib_module_names", ())) | frozenset(
    {"__future__"}
)

# Maintainable distribution (PEP 503 normalized) -> importable Python module path(s).
# Immutable MappingProxyType prevents accidental process-wide mutation.
KNOWN_PACKAGE_TO_MODULES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        # Common mismatched package/import names
        "pillow": ("PIL",),
        "pyyaml": ("yaml",),
        "beautifulsoup4": ("bs4",),
        "scikit-learn": ("sklearn",),
        "opencv-python": ("cv2",),
        "opencv-python-headless": ("cv2",),
        "opencv-contrib-python": ("cv2",),
        "python-dateutil": ("dateutil",),
        "python-dotenv": ("dotenv",),
        "pydantic-settings": ("pydantic_settings",),
        "python-multipart": ("multipart", "python_multipart"),
        "python-jose": ("jose",),
        "python-docx": ("docx",),
        "python-pptx": ("pptx",),
        "pyjwt": ("jwt",),
        "pyopenssl": ("OpenSSL",),
        "pycryptodome": ("Crypto",),
        "pycryptodomex": ("Cryptodome",),
        "pymupdf": ("fitz", "pymupdf"),
        "gitpython": ("git",),
        "attrs": ("attr", "attrs"),
        "psycopg": ("psycopg",),
        "psycopg2": ("psycopg2",),
        "psycopg2-binary": ("psycopg2",),
        "pymongo": ("pymongo", "bson", "gridfs"),
        "pymysql": ("pymysql",),
        "aiomysql": ("aiomysql",),
        "mysqlclient": ("MySQLdb",),
        "mysql-connector-python": ("mysql.connector",),
        "mariadb": ("mariadb",),
        "cx-oracle": ("cx_Oracle",),
        "oracledb": ("oracledb",),
        "pymssql": ("pymssql",),
        "pyodbc": ("pyodbc",),
        "cassandra-driver": ("cassandra",),
        "qdrant-client": ("qdrant_client",),
        "pinecone-client": ("pinecone",),
        "weaviate-client": ("weaviate",),
        "opensearch-py": ("opensearchpy",),
        "tortoise-orm": ("tortoise",),
        "djangorestframework": ("rest_framework",),
        "flask-login": ("flask_login",),
        "flask-jwt-extended": ("flask_jwt_extended",),
        "python-keycloak": ("keycloak",),
        "graphql-core": ("graphql",),
        "msgpack-python": ("msgpack",),
        "typing-extensions": ("typing_extensions",),
        "sentence-transformers": ("sentence_transformers",),
        "faiss-cpu": ("faiss",),
        "faiss-gpu": ("faiss",),
        "pytest-asyncio": ("pytest_asyncio",),
        "pytest-cov": ("pytest_cov",),
        "django-cors-headers": ("corsheaders",),
        "flask-cors": ("flask_cors",),
        "flask-wtf": ("flask_wtf",),
        "flask-limiter": ("flask_limiter",),
        "django-ratelimit": ("django_ratelimit",),
        "argon2-cffi": ("argon2",),
        "protobuf": ("google.protobuf",),
        "grpcio": ("grpc",),
        "google-genai": ("google.genai",),
        "google-generativeai": ("google.generativeai",),
        "langchain-core": ("langchain_core",),
        "langchain-openai": ("langchain_openai",),
        "langchain-anthropic": ("langchain_anthropic",),
        "langchain-ollama": ("langchain_ollama",),
        "langchain-google-genai": ("langchain_google_genai",),
        "crewai-tools": ("crewai_tools",),
        "pyautogen": ("autogen",),
        "autogen-agentchat": ("autogen_agentchat",),
        "autogen-core": ("autogen_core",),
        "autogen-ext": ("autogen_ext",),
        "charset-normalizer": ("charset_normalizer",),
        "sentry-sdk": ("sentry_sdk",),
        "prometheus-client": ("prometheus_client",),
        "curl-cffi": ("curl_cffi",),
        "pypdf2": ("PyPDF2",),
        # Common canonical 1:1 Python packages
        "aiohttp": ("aiohttp",),
        "aioredis": ("aioredis",),
        "alembic": ("alembic",),
        "anthropic": ("anthropic",),
        "apscheduler": ("apscheduler",),
        "asyncpg": ("asyncpg",),
        "authlib": ("authlib",),
        "bandit": ("bandit",),
        "beanie": ("beanie",),
        "bcrypt": ("bcrypt",),
        "boto3": ("boto3",),
        "botocore": ("botocore",),
        "celery": ("celery",),
        "certifi": ("certifi",),
        "chromadb": ("chromadb",),
        "click": ("click",),
        "clickhouse-connect": ("clickhouse_connect",),
        "colorama": ("colorama",),
        "coverage": ("coverage",),
        "crewai": ("crewai",),
        "cryptography": ("cryptography",),
        "django": ("django",),
        "dramatiq": ("dramatiq",),
        "duckdb": ("duckdb",),
        "elasticsearch": ("elasticsearch",),
        "falcon": ("falcon",),
        "fastapi": ("fastapi",),
        "fastmcp": ("fastmcp",),
        "flask": ("flask",),
        "gql": ("gql",),
        "httpx": ("httpx",),
        "hypothesis": ("hypothesis",),
        "idna": ("idna",),
        "jinja2": ("jinja2",),
        "langchain": ("langchain",),
        "langgraph": ("langgraph",),
        "litestar": ("litestar",),
        "loguru": ("loguru",),
        "lxml": ("lxml",),
        "markupsafe": ("markupsafe",),
        "marshmallow": ("marshmallow",),
        "matplotlib": ("matplotlib",),
        "mcp": ("mcp",),
        "mongoengine": ("mongoengine",),
        "motor": ("motor",),
        "mypy": ("mypy",),
        "neo4j": ("neo4j",),
        "networkx": ("networkx",),
        "nose2": ("nose2",),
        "numpy": ("numpy",),
        "openai": ("openai",),
        "openpyxl": ("openpyxl",),
        "orjson": ("orjson",),
        "packaging": ("packaging",),
        "pandas": ("pandas",),
        "passlib": ("passlib",),
        "pdfplumber": ("pdfplumber",),
        "peewee": ("peewee",),
        "pgvector": ("pgvector",),
        "pinecone": ("pinecone",),
        "playwright": ("playwright",),
        "plotly": ("plotly",),
        "polars": ("polars",),
        "pony": ("pony",),
        "prisma": ("prisma",),
        "pydantic": ("pydantic",),
        "pygments": ("pygments",),
        "pymilvus": ("pymilvus",),
        "pypdf": ("pypdf",),
        "pytest": ("pytest",),
        "pytz": ("pytz",),
        "redis": ("redis",),
        "requests": ("requests",),
        "rich": ("rich",),
        "ruff": ("ruff",),
        "sanic": ("sanic",),
        "scipy": ("scipy",),
        "selenium": ("selenium",),
        "setuptools": ("setuptools",),
        "six": ("six",),
        "slowapi": ("slowapi",),
        "sqlalchemy": ("sqlalchemy",),
        "sqlmodel": ("sqlmodel",),
        "starlette": ("starlette",),
        "structlog": ("structlog",),
        "tensorflow": ("tensorflow",),
        "toml": ("toml",),
        "tomli": ("tomli",),
        "torch": ("torch",),
        "tqdm": ("tqdm",),
        "typer": ("typer",),
        "ujson": ("ujson",),
        "urllib3": ("urllib3",),
        "uvicorn": ("uvicorn",),
        "wheel": ("wheel",),
    }
)

# Verified npm MCP package -> import specifier prefix mapping.
# Note: default analyze_dependency_usage() analyzes Python AST only, so npm
# dependencies continue to report DECLARED until a full npm LanguageImportAnalyzer
# is enabled.
KNOWN_NPM_MCP_MODULES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "@modelcontextprotocol/sdk": ("@modelcontextprotocol/sdk",),
        "@modelcontextprotocol/server": ("@modelcontextprotocol/server",),
        "@modelcontextprotocol/client": ("@modelcontextprotocol/client",),
    }
)

# Verified npm Phase C API, database, ORM, client, and auth package mappings.
# Retained read-only while default analyze_dependency_usage() remains Python AST only.
KNOWN_NPM_PHASE_C_MODULES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "express": ("express",),
        "@nestjs/core": ("@nestjs/core",),
        "@nestjs/common": ("@nestjs/common",),
        "fastify": ("fastify",),
        "koa": ("koa",),
        "@koa/router": ("@koa/router",),
        "hono": ("hono",),
        "next": ("next",),
        "nuxt": ("nuxt",),
        "axios": ("axios",),
        "ky": ("ky",),
        "graphql-request": ("graphql-request",),
        "@apollo/client": ("@apollo/client",),
        "@grpc/grpc-js": ("@grpc/grpc-js",),
        "pg": ("pg",),
        "mysql2": ("mysql2",),
        "ioredis": ("ioredis",),
        "mongodb": ("mongodb",),
        "prisma": ("@prisma/client",),
        "@prisma/client": ("@prisma/client",),
        "typeorm": ("typeorm",),
        "sequelize": ("sequelize",),
        "drizzle-orm": ("drizzle-orm",),
        "@mikro-orm/core": ("@mikro-orm/core",),
        "mongoose": ("mongoose",),
        "knex": ("knex",),
        "jsonwebtoken": ("jsonwebtoken",),
        "jose": ("jose",),
        "passport": ("passport",),
        "express-session": ("express-session",),
        "cookie-parser": ("cookie-parser",),
        "@nestjs/passport": ("@nestjs/passport",),
        "@nestjs/jwt": ("@nestjs/jwt",),
    }
)

# Verified npm Phase D testing & security-posture mappings (read-only while
# default analyze_dependency_usage() remains Python AST only).
KNOWN_NPM_PHASE_D_MODULES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "jest": ("jest",),
        "vitest": ("vitest",),
        "mocha": ("mocha",),
        "jasmine": ("jasmine",),
        "@playwright/test": ("@playwright/test",),
        "cypress": ("cypress",),
        "@testing-library/react": ("@testing-library/react",),
        "cors": ("cors",),
        "csurf": ("csurf",),
        "csrf-csrf": ("csrf-csrf",),
        "express-rate-limit": ("express-rate-limit",),
        "@nestjs/throttler": ("@nestjs/throttler",),
        "bcrypt": ("bcrypt",),
        "bcryptjs": ("bcryptjs",),
        "argon2": ("argon2",),
    }
)

# Umbrella/namespace package distributions whose import ownership cannot be
# resolved unambiguously from the distribution name alone.
AMBIGUOUS_NAMESPACE_PACKAGES: frozenset[str] = frozenset(
    {
        "azure",
        "backports",
        "google",
        "jaraco",
        "opentelemetry",
        "ruamel",
        "sphinxcontrib",
        "zope",
    }
)


class UsageStatus(StrEnum):
    """Static declaration, import, and reference classification for a dependency."""

    DECLARED = "declared"
    IMPORTED = "imported"
    REFERENCED = "referenced"
    IMPORTED_NOT_REFERENCED = "imported_not_referenced"
    NOT_OBSERVED = "not_observed"
    UNKNOWN = "unknown"


class ImportOrigin(StrEnum):
    """Origin classification for a parsed source import."""

    RELATIVE = "relative"
    STDLIB = "stdlib"
    INTERNAL = "internal"
    THIRD_PARTY = "third_party"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SourceImport:
    """Single import binding observed statically inside a source file.

    Never stores raw source line text or credential values.
    """

    file_path: str
    line_number: int
    statement_type: str  # "import" | "from_import" | "relative_import"
    imported_module: str
    top_level_module: str
    imported_symbol: str | None
    bound_name: str | None
    alias: str | None
    reference_count: int | None
    origin: ImportOrigin
    level: int = 0
    detection_method: str = "python_ast_import"
    confidence: float = 1.0


@dataclass(frozen=True)
class UsageAnalysisWarning:
    """Safe, non-fatal warning generated during static dependency usage analysis."""

    file_path: str
    line_number: int | None
    code: str
    message: str


@dataclass(frozen=True)
class DependencyUsageRecord:
    """Usage-analysis result linking one declared dependency to source imports."""

    package_name: str
    normalized_name: str
    ecosystem: str
    group: str
    manifest_file: str
    manifest_line: int | None
    version: str | None
    candidate_modules: tuple[str, ...]
    status: UsageStatus
    matched_imports: list[SourceImport] = field(default_factory=list)
    total_references: int | None = None
    importing_files: list[str] = field(default_factory=list)
    detection_method: str = "python_ast_usage"
    confidence: float = 1.0
    is_ambiguous: bool = False
    notes: str = ""


@dataclass(frozen=True)
class DependencyUsageReport:
    """Aggregate report produced by ``analyze_dependency_usage``."""

    dependencies: list[DependencyUsageRecord] = field(default_factory=list)
    observed_imports: list[SourceImport] = field(default_factory=list)
    undeclared_third_party_imports: list[SourceImport] = field(default_factory=list)
    warnings: list[UsageAnalysisWarning] = field(default_factory=list)
    files_analyzed: int = 0
    files_failed: int = 0
    internal_modules: list[str] = field(default_factory=list)
    summary_counts: dict[str, int] = field(default_factory=dict)


class LanguageImportAnalyzer(Protocol):
    """Extensible protocol implemented by per-language import/reference analyzers."""

    ecosystem: str
    detection_method: str

    def supports_file(self, scanned_file: ScannedFile) -> bool:
        """Return True if this analyzer handles ``scanned_file``."""
        ...

    def discover_internal_roots(
        self, scanned_files: list[ScannedFile]
    ) -> frozenset[str]:
        """Identify project-internal module/package roots for this ecosystem."""
        ...

    def analyze_file(
        self,
        scanned_file: ScannedFile,
        internal_roots: frozenset[str],
    ) -> tuple[list[SourceImport], list[UsageAnalysisWarning], bool]:
        """Parse imports and references for one file.

        Returns ``(imports, warnings, parsed_ok)``.
        """
        ...

    def resolve_candidate_modules(
        self,
        normalized_name: str,
        *,
        package_module_map: Mapping[str, tuple[str, ...]] | None = None,
    ) -> tuple[tuple[str, ...], str, bool]:
        """Resolve declared package name to candidate import module identifier(s).

        Returns ``(candidate_modules, resolution_kind, is_ambiguous)``.
        """
        ...

    def import_matches_module(
        self, imp: SourceImport, candidate_module: str
    ) -> bool:
        """Return True when ``imp`` refers to ``candidate_module``."""
        ...


def _discover_python_internal_roots(scanned_files: list[ScannedFile]) -> frozenset[str]:
    """Identify project-internal top-level Python module/package names from scanned paths."""
    roots: set[str] = set()
    for f in scanned_files:
        if f.extension != ".py" and f.language != "python":
            continue
        rel = f.relative_path.replace("\\", "/").lstrip("/")
        if not rel:
            continue
        parts = rel.split("/")
        if len(parts) == 1:
            stem = parts[0][:-3] if parts[0].endswith(".py") else parts[0]
            if stem and not stem.startswith("__"):
                roots.add(stem)
            continue

        top = parts[0]
        if top and not top.startswith("__"):
            roots.add(top)
        # Support common src/<package>/... layout.
        if top == "src" and len(parts) >= 2:
            nested = parts[1]
            if len(parts) == 2 and nested.endswith(".py"):
                stem = nested[:-3]
                if stem and not stem.startswith("__"):
                    roots.add(stem)
            elif nested and not nested.startswith("__"):
                roots.add(nested)
    return frozenset(roots)


def _classify_python_origin(
    *,
    level: int,
    top_level_module: str,
    internal_roots: frozenset[str],
) -> ImportOrigin:
    if level > 0:
        return ImportOrigin.RELATIVE
    if not top_level_module:
        return ImportOrigin.UNKNOWN
    if top_level_module in _STDLIB_MODULES:
        return ImportOrigin.STDLIB
    if top_level_module in internal_roots:
        return ImportOrigin.INTERNAL
    return ImportOrigin.THIRD_PARTY


def _extract_dotted_attr_chain(node: ast.Attribute) -> str | None:
    """Return dotted name for ``Name.attr.attr`` chains or ``None`` if rooted elsewhere."""
    parts: list[str] = [node.attr]
    cur: ast.expr = node.value
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def _collect_python_references(
    tree: ast.AST,
) -> tuple[Counter[str], Counter[str], Counter[str], Counter[str], set[str]]:
    """Collect loaded identifiers, attribute-parent loads, dotted chains, and ``__all__``.

    ``attr_parent_loads`` counts every ``ast.Attribute`` whose base is a loaded
    ``ast.Name`` regardless of whether the attribute itself is loaded, stored,
    or deleted, preventing ``pkg.a = 1`` or ``del pkg.a`` from masquerading as a
    bare standalone load of ``pkg``. ``non_load_dotted_refs`` tracks ``Store``
    and ``Del`` dotted attribute targets so plain root imports do not treat
    attribute assignments/deletions to dotted siblings as read references.
    """
    name_loads: Counter[str] = Counter()
    attr_parent_loads: Counter[str] = Counter()
    dotted_refs: Counter[str] = Counter()
    non_load_dotted_refs: Counter[str] = Counter()
    all_exports: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name_loads[node.id] += 1
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and isinstance(node.value.ctx, ast.Load):
                attr_parent_loads[node.value.id] += 1
            chain = _extract_dotted_attr_chain(node)
            if chain:
                if isinstance(node.ctx, ast.Load):
                    dotted_refs[chain] += 1
                else:
                    non_load_dotted_refs[chain] += 1
        elif isinstance(node, ast.Assign):
            targets_all = any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
            )
            if targets_all and isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                for elem in node.value.elts:
                    if isinstance(elem, ast.Constant) and isinstance(elem.value, str):
                        all_exports.add(elem.value)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__all__"
            and isinstance(node.value, (ast.List, ast.Tuple, ast.Set))
        ):
            for elem in node.value.elts:
                if isinstance(elem, ast.Constant) and isinstance(elem.value, str):
                    all_exports.add(elem.value)

    return name_loads, attr_parent_loads, dotted_refs, non_load_dotted_refs, all_exports


def _collect_import_shapes(
    tree: ast.AST,
) -> tuple[set[str], dict[str, set[str]]]:
    """Collect plain root imports and unaliased dotted imports grouped by root name."""
    plain_roots: set[str] = set()
    dotted_by_root: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias_node in node.names:
                if alias_node.asname is not None:
                    continue
                if "." in alias_node.name:
                    root = alias_node.name.split(".", 1)[0]
                    dotted_by_root.setdefault(root, set()).add(alias_node.name)
                else:
                    plain_roots.add(alias_node.name)
    return plain_roots, dotted_by_root


def _maximal_dotted_prefixes(modules: set[str]) -> list[str]:
    """Return dotted module names not nested under another name in ``modules``."""
    return [
        mod
        for mod in sorted(modules)
        if not any(other != mod and mod.startswith(f"{other}.") for other in modules)
    ]


def _count_binding_references(
    *,
    statement_type: str,
    imported_module: str,
    bound_name: str | None,
    alias: str | None,
    name_loads: Counter[str],
    attr_parent_loads: Counter[str],
    dotted_refs: Counter[str],
    non_load_dotted_refs: Counter[str],
    all_exports: set[str],
    plain_roots: set[str],
    dotted_by_root: dict[str, set[str]],
) -> int | None:
    if bound_name is None:
        return None

    standalone_hits = max(0, name_loads.get(bound_name, 0) - attr_parent_loads.get(bound_name, 0))
    export_hit = 1 if bound_name in all_exports else 0

    # Unaliased dotted import (e.g., "import pkg.a" or "import a.b.c"):
    # - Attribute each dotted read access to the most specific matching imported
    #   prefix by subtracting maximal strictly-more-specific imported children
    #   (and non-load Store/Del hits on those children).
    # - Do not distribute bare root "pkg" loads across sibling imports; if no
    #   exact hit occurred and bare "pkg" was loaded standalone without a plain
    #   "import pkg" owning it, return None (indeterminate IMPORTED).
    if statement_type == "import" and alias is None and "." in imported_module:
        children = {
            other
            for other in dotted_by_root.get(bound_name, ())
            if other.startswith(f"{imported_module}.")
        }
        covered_by_children = sum(
            dotted_refs.get(child, 0) + non_load_dotted_refs.get(child, 0)
            for child in _maximal_dotted_prefixes(children)
        )
        chain_hits = max(0, dotted_refs.get(imported_module, 0) - covered_by_children)
        if chain_hits > 0:
            return chain_hits
        if imported_module in all_exports:
            return 1
        if (standalone_hits > 0 or export_hit > 0) and bound_name not in plain_roots:
            return None
        return 0

    # Plain unaliased root import (e.g., "import pkg") coexisting with unaliased
    # dotted sibling imports (e.g., "import pkg.a"): exclude both read and
    # Store/Del accesses belonging to those dotted siblings so accesses are
    # neither counted twice nor misclassified as root reads.
    if (
        statement_type == "import"
        and alias is None
        and "." not in imported_module
        and bound_name in dotted_by_root
    ):
        covered = sum(
            dotted_refs.get(mod, 0) + non_load_dotted_refs.get(mod, 0)
            for mod in _maximal_dotted_prefixes(dotted_by_root[bound_name])
        )
        return max(0, name_loads.get(bound_name, 0) - covered) + export_hit

    return name_loads.get(bound_name, 0) + export_hit


class PythonImportAnalyzer:
    """AST-based static import and reference analyzer for Python source files."""

    ecosystem = "python"
    detection_method = "python_ast_usage"

    def supports_file(self, scanned_file: ScannedFile) -> bool:
        return scanned_file.extension == ".py" or scanned_file.language == "python"

    def discover_internal_roots(
        self, scanned_files: list[ScannedFile]
    ) -> frozenset[str]:
        return _discover_python_internal_roots(scanned_files)

    def resolve_candidate_modules(
        self,
        normalized_name: str,
        *,
        package_module_map: Mapping[str, tuple[str, ...]] | None = None,
    ) -> tuple[tuple[str, ...], str, bool]:
        overrides = _normalize_override_mapping(package_module_map, self.ecosystem)
        merged = dict(KNOWN_PACKAGE_TO_MODULES)
        merged.update(overrides)
        return _resolve_python_candidate_modules(
            normalized_name,
            merged,
            frozenset(overrides.keys()),
        )

    def import_matches_module(
        self, imp: SourceImport, candidate_module: str
    ) -> bool:
        return _import_matches_module(imp, candidate_module)

    def analyze_file(
        self,
        scanned_file: ScannedFile,
        internal_roots: frozenset[str],
    ) -> tuple[list[SourceImport], list[UsageAnalysisWarning], bool]:
        if not isinstance(scanned_file.content, str):
            return (
                [],
                [
                    UsageAnalysisWarning(
                        file_path=scanned_file.relative_path,
                        line_number=None,
                        code="invalid_source",
                        message="Python file content is missing or non-text.",
                    )
                ],
                False,
            )

        try:
            tree = ast.parse(scanned_file.content, filename=scanned_file.relative_path)
        except SyntaxError as exc:
            # Never embed exc.text or str(exc) because source lines may contain credentials.
            line_no = exc.lineno if isinstance(exc.lineno, int) and exc.lineno >= 1 else None
            return (
                [],
                [
                    UsageAnalysisWarning(
                        file_path=scanned_file.relative_path,
                        line_number=line_no,
                        code="syntax_error",
                        message="Unable to parse Python AST due to syntax error.",
                    )
                ],
                False,
            )
        except (ValueError, TypeError):
            return (
                [],
                [
                    UsageAnalysisWarning(
                        file_path=scanned_file.relative_path,
                        line_number=None,
                        code="invalid_source",
                        message="Unable to parse Python source input.",
                    )
                ],
                False,
            )

        (
            name_loads,
            attr_parent_loads,
            dotted_refs,
            non_load_dotted_refs,
            all_exports,
        ) = _collect_python_references(tree)
        plain_roots, dotted_by_root = _collect_import_shapes(tree)
        imports: list[SourceImport] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias_node in node.names:
                    module_name = alias_node.name
                    top_level = module_name.split(".", 1)[0]
                    alias = alias_node.asname
                    bound_name: str | None = alias if alias else top_level
                    ref_count = _count_binding_references(
                        statement_type="import",
                        imported_module=module_name,
                        bound_name=bound_name,
                        alias=alias,
                        name_loads=name_loads,
                        attr_parent_loads=attr_parent_loads,
                        dotted_refs=dotted_refs,
                        non_load_dotted_refs=non_load_dotted_refs,
                        all_exports=all_exports,
                        plain_roots=plain_roots,
                        dotted_by_root=dotted_by_root,
                    )
                    imports.append(
                        SourceImport(
                            file_path=scanned_file.relative_path,
                            line_number=node.lineno,
                            statement_type="import",
                            imported_module=module_name,
                            top_level_module=top_level,
                            imported_symbol=None,
                            bound_name=bound_name,
                            alias=alias,
                            reference_count=ref_count,
                            origin=_classify_python_origin(
                                level=0,
                                top_level_module=top_level,
                                internal_roots=internal_roots,
                            ),
                            level=0,
                            detection_method="python_ast_import",
                            confidence=1.0,
                        )
                    )
            elif isinstance(node, ast.ImportFrom):
                level = node.level or 0
                raw_module = node.module or ""
                if level > 0:
                    display_module = f"{'.' * level}{raw_module}"
                    top_level = ""
                    stmt_type = "relative_import"
                else:
                    display_module = raw_module
                    top_level = raw_module.split(".", 1)[0] if raw_module else ""
                    stmt_type = "from_import"

                origin = _classify_python_origin(
                    level=level,
                    top_level_module=top_level,
                    internal_roots=internal_roots,
                )
                for alias_node in node.names:
                    symbol = alias_node.name
                    alias = alias_node.asname
                    is_star = symbol == "*"
                    bound_name = None if is_star else (alias if alias else symbol)
                    ref_count = _count_binding_references(
                        statement_type=stmt_type,
                        imported_module=display_module,
                        bound_name=bound_name,
                        alias=alias,
                        name_loads=name_loads,
                        attr_parent_loads=attr_parent_loads,
                        dotted_refs=dotted_refs,
                        non_load_dotted_refs=non_load_dotted_refs,
                        all_exports=all_exports,
                        plain_roots=plain_roots,
                        dotted_by_root=dotted_by_root,
                    )
                    imports.append(
                        SourceImport(
                            file_path=scanned_file.relative_path,
                            line_number=node.lineno,
                            statement_type=stmt_type,
                            imported_module=display_module,
                            top_level_module=top_level,
                            imported_symbol=symbol,
                            bound_name=bound_name,
                            alias=alias,
                            reference_count=ref_count,
                            origin=origin,
                            level=level,
                            detection_method="python_ast_from_import",
                            confidence=0.8 if is_star else 1.0,
                        )
                    )

        imports.sort(
            key=lambda item: (
                item.file_path,
                item.line_number,
                item.imported_module,
                item.imported_symbol or "",
                item.alias or "",
            )
        )
        # Preserve duplicate import-line evidence while attributing each binding's
        # file-wide reference count only once (to its earliest occurrence).
        seen_bindings: set[tuple[str, str, str | None, str | None, str | None]] = set()
        deduped_imports: list[SourceImport] = []
        for imp in imports:
            binding_key = (
                imp.statement_type,
                imp.imported_module,
                imp.imported_symbol,
                imp.bound_name,
                imp.alias,
            )
            if binding_key in seen_bindings and imp.reference_count is not None:
                deduped_imports.append(dataclasses.replace(imp, reference_count=0))
            else:
                seen_bindings.add(binding_key)
                deduped_imports.append(imp)
        return deduped_imports, [], True


def _import_matches_module(imp: SourceImport, candidate_module: str) -> bool:
    """Match a parsed import against a candidate module or dotted namespace path."""
    if imp.origin != ImportOrigin.THIRD_PARTY:
        return False
    if "." not in candidate_module:
        return imp.top_level_module == candidate_module

    if imp.imported_module == candidate_module or imp.imported_module.startswith(
        f"{candidate_module}."
    ):
        return True
    if imp.imported_symbol and imp.imported_symbol != "*":
        combined = (
            f"{imp.imported_module}.{imp.imported_symbol}"
            if imp.imported_module
            else imp.imported_symbol
        )
        if combined == candidate_module or combined.startswith(f"{candidate_module}."):
            return True
    return False


def _resolve_python_candidate_modules(
    normalized_name: str,
    mapping: Mapping[str, tuple[str, ...]],
    explicit_overrides: frozenset[str],
) -> tuple[tuple[str, ...], str, bool]:
    """Resolve Python import modules without guessing from distribution-name transforms.

    Explicit caller-supplied overrides take precedence over the default
    ``AMBIGUOUS_NAMESPACE_PACKAGES`` guard; all non-overridden namespace
    packages remain ambiguous.
    """
    if normalized_name in explicit_overrides and normalized_name in mapping:
        mapped_override = mapping[normalized_name]
        if mapped_override:
            return mapped_override, "caller_mapping", False
        return (), "mapping_unknown", True
    if normalized_name in AMBIGUOUS_NAMESPACE_PACKAGES:
        return (), "mapping_ambiguous", True
    mapped = mapping.get(normalized_name)
    if mapped:
        return mapped, "known_mapping", False
    return (), "mapping_unknown", True


def _normalize_override_mapping(
    extra_mapping: Mapping[str, tuple[str, ...]] | None,
    ecosystem: str,
) -> dict[str, tuple[str, ...]]:
    """Normalize package keys and drop blank/whitespace-only module candidates."""
    cleaned: dict[str, tuple[str, ...]] = {}
    if not extra_mapping:
        return cleaned
    for pkg, modules in extra_mapping.items():
        norm = normalize_package_name(pkg, ecosystem)
        valid_modules = tuple(
            mod.strip() for mod in modules if isinstance(mod, str) and mod.strip()
        )
        cleaned[norm] = valid_modules
    return cleaned


def _merge_mapping(
    extra_mapping: Mapping[str, tuple[str, ...]] | None,
) -> dict[str, tuple[str, ...]]:
    merged = dict(KNOWN_PACKAGE_TO_MODULES)
    merged.update(_normalize_override_mapping(extra_mapping, "python"))
    return merged


def analyze_dependency_usage(
    scanned_files: list[ScannedFile],
    declared_dependencies: list[DeclaredDependency],
    *,
    package_module_map: Mapping[str, tuple[str, ...]] | None = None,
    analyzers: tuple[LanguageImportAnalyzer, ...] | None = None,
) -> DependencyUsageReport:
    """Compare declared dependencies against static source imports and references.

    Reuses ``ScannedFile`` and ``DeclaredDependency`` without re-scanning disk or
    re-parsing manifests. Delegates file matching, internal-root discovery,
    package-to-module resolution, and import matching to each registered
    ``LanguageImportAnalyzer`` per ecosystem so errors in one language never
    contaminate another.

    Note:
        ``package_module_map`` currently applies only to the ``"python"``
        ecosystem analyzer to avoid cross-ecosystem package-name collisions
        (for example, ``redis`` in both Python and npm); it is not passed to
        non-Python analyzers. Blank and whitespace-only module entries inside
        ``package_module_map`` are filtered out, and an override with no valid
        module names remaining is treated as unknown.

    Raises:
        ValueError: If ``analyzers`` contains more than one analyzer registered
            for the same ecosystem.
    """
    active_analyzers: tuple[LanguageImportAnalyzer, ...] = (
        analyzers if analyzers is not None else (PythonImportAnalyzer(),)
    )
    analyzer_by_eco: dict[str, LanguageImportAnalyzer] = {}
    for analyzer in active_analyzers:
        if analyzer.ecosystem in analyzer_by_eco:
            raise ValueError(
                f"Duplicate LanguageImportAnalyzer registered for ecosystem '{analyzer.ecosystem}'."
            )
        analyzer_by_eco[analyzer.ecosystem] = analyzer
    internal_roots_by_eco: dict[str, frozenset[str]] = {
        eco: analyzer.discover_internal_roots(scanned_files)
        for eco, analyzer in analyzer_by_eco.items()
    }

    all_imports: list[SourceImport] = []
    third_party_by_eco: dict[str, list[SourceImport]] = {
        eco: [] for eco in analyzer_by_eco
    }
    matched_third_party_by_eco: dict[str, set[int]] = {
        eco: set() for eco in analyzer_by_eco
    }
    files_analyzed_by_eco: Counter[str] = Counter()
    files_failed_by_eco: Counter[str] = Counter()
    warnings: list[UsageAnalysisWarning] = []

    for scanned_file in scanned_files:
        for analyzer in active_analyzers:
            if not analyzer.supports_file(scanned_file):
                continue
            eco = analyzer.ecosystem
            file_imports, file_warnings, ok = analyzer.analyze_file(
                scanned_file, internal_roots_by_eco[eco]
            )
            all_imports.extend(file_imports)
            warnings.extend(file_warnings)
            third_party_by_eco[eco].extend(
                imp for imp in file_imports if imp.origin == ImportOrigin.THIRD_PARTY
            )
            if ok:
                files_analyzed_by_eco[eco] += 1
            else:
                files_failed_by_eco[eco] += 1

    # Detect when multiple declared packages within the same ecosystem claim the same module.
    module_providers_by_eco: dict[str, dict[str, set[str]]] = {
        eco: {} for eco in analyzer_by_eco
    }
    resolved_candidates: dict[int, tuple[tuple[str, ...], str, bool]] = {}
    for idx, dep in enumerate(declared_dependencies):
        eco = dep.ecosystem
        norm = dep.normalized_name or normalize_package_name(dep.name, eco)
        eco_analyzer = analyzer_by_eco.get(eco)
        if eco_analyzer is None:
            resolved_candidates[idx] = ((), "not_analyzed_ecosystem", False)
            continue
        eco_override = package_module_map if eco == "python" else None
        candidates, kind, is_ambig = eco_analyzer.resolve_candidate_modules(
            norm, package_module_map=eco_override
        )
        resolved_candidates[idx] = (candidates, kind, is_ambig)
        if (
            not dep.is_dynamic
            and dep.group != "unresolved"
            and candidates
            and kind != "not_analyzed_ecosystem"
        ):
            providers = module_providers_by_eco[eco]
            for mod in candidates:
                providers.setdefault(mod, set()).add(norm)

    records: list[DependencyUsageRecord] = []

    for idx, dep in enumerate(declared_dependencies):
        eco = dep.ecosystem
        norm = dep.normalized_name or normalize_package_name(dep.name, eco)
        candidates, kind, is_ambig = resolved_candidates[idx]
        eco_analyzer = analyzer_by_eco.get(eco)

        if eco_analyzer is None or kind == "not_analyzed_ecosystem":
            records.append(
                DependencyUsageRecord(
                    package_name=dep.name,
                    normalized_name=norm,
                    ecosystem=eco,
                    group=dep.group,
                    manifest_file=dep.manifest_file,
                    manifest_line=dep.line_number,
                    version=dep.version,
                    candidate_modules=(),
                    status=UsageStatus.DECLARED,
                    detection_method="not_analyzed_ecosystem",
                    confidence=1.0,
                    is_ambiguous=False,
                    notes=(
                        f"Declared in {dep.manifest_file}; static import analysis "
                        f"is not yet implemented for ecosystem '{eco}'."
                    ),
                )
            )
            continue

        if dep.is_dynamic or dep.group == "unresolved":
            warnings.append(
                UsageAnalysisWarning(
                    file_path=dep.manifest_file,
                    line_number=dep.line_number,
                    code="dynamic_dependency",
                    message=f"Dependency '{dep.name}' is dynamic or unresolved; usage marked unknown.",
                )
            )
            records.append(
                DependencyUsageRecord(
                    package_name=dep.name,
                    normalized_name=norm,
                    ecosystem=eco,
                    group=dep.group,
                    manifest_file=dep.manifest_file,
                    manifest_line=dep.line_number,
                    version=dep.version,
                    candidate_modules=candidates,
                    status=UsageStatus.UNKNOWN,
                    detection_method="dynamic_dependency",
                    confidence=0.0,
                    is_ambiguous=True,
                    notes=(
                        "Dependency declaration is dynamic or unresolved; static import "
                        "ownership cannot be confirmed."
                    ),
                )
            )
            continue

        if kind == "mapping_ambiguous":
            warnings.append(
                UsageAnalysisWarning(
                    file_path=dep.manifest_file,
                    line_number=dep.line_number,
                    code="ambiguous_mapping",
                    message=f"Namespace package '{dep.name}' has ambiguous import mapping.",
                )
            )
            records.append(
                DependencyUsageRecord(
                    package_name=dep.name,
                    normalized_name=norm,
                    ecosystem=eco,
                    group=dep.group,
                    manifest_file=dep.manifest_file,
                    manifest_line=dep.line_number,
                    version=dep.version,
                    candidate_modules=(),
                    status=UsageStatus.UNKNOWN,
                    detection_method="mapping_ambiguous",
                    confidence=0.0,
                    is_ambiguous=True,
                    notes=(
                        "Ambiguous namespace package mapping; static analysis cannot "
                        "attribute imports to this distribution reliably."
                    ),
                )
            )
            continue

        if kind == "mapping_unknown":
            warnings.append(
                UsageAnalysisWarning(
                    file_path=dep.manifest_file,
                    line_number=dep.line_number,
                    code="unmapped_package",
                    message=f"No verified import mapping registered for '{dep.name}'.",
                )
            )
            records.append(
                DependencyUsageRecord(
                    package_name=dep.name,
                    normalized_name=norm,
                    ecosystem=eco,
                    group=dep.group,
                    manifest_file=dep.manifest_file,
                    manifest_line=dep.line_number,
                    version=dep.version,
                    candidate_modules=(),
                    status=UsageStatus.UNKNOWN,
                    detection_method="mapping_unknown",
                    confidence=0.0,
                    is_ambiguous=True,
                    notes=(
                        "No known package-to-module mapping is configured; "
                        "import names are not guessed from package-name transformations."
                    ),
                )
            )
            continue

        if is_ambig and not candidates:
            warnings.append(
                UsageAnalysisWarning(
                    file_path=dep.manifest_file,
                    line_number=dep.line_number,
                    code="ambiguous_mapping",
                    message=f"Dependency '{dep.name}' has ambiguous or unresolved import mapping.",
                )
            )
            records.append(
                DependencyUsageRecord(
                    package_name=dep.name,
                    normalized_name=norm,
                    ecosystem=eco,
                    group=dep.group,
                    manifest_file=dep.manifest_file,
                    manifest_line=dep.line_number,
                    version=dep.version,
                    candidate_modules=(),
                    status=UsageStatus.UNKNOWN,
                    detection_method=kind or eco_analyzer.detection_method,
                    confidence=0.0,
                    is_ambiguous=True,
                    notes=(
                        "Analyzer reported an ambiguous or unresolved mapping with no "
                        "candidate modules; usage cannot be determined reliably."
                    ),
                )
            )
            continue

        eco_third_party = third_party_by_eco[eco]
        eco_matched_ids = matched_third_party_by_eco[eco]
        eco_providers = module_providers_by_eco[eco]
        eco_analyzed = files_analyzed_by_eco[eco]
        eco_failed = files_failed_by_eco[eco]

        matched: list[SourceImport] = []
        matched_shared_mods: set[str] = set()
        for imp_idx, imp in enumerate(eco_third_party):
            hit_mods = [
                mod for mod in candidates if eco_analyzer.import_matches_module(imp, mod)
            ]
            if hit_mods:
                matched.append(imp)
                eco_matched_ids.add(imp_idx)
                for mod in hit_mods:
                    if len(eco_providers.get(mod, ())) > 1:
                        matched_shared_mods.add(mod)

        importing_files = sorted({imp.file_path for imp in matched})
        known_ref_counts = [
            imp.reference_count for imp in matched if imp.reference_count is not None
        ]
        total_refs: int | None = sum(known_ref_counts) if known_ref_counts else None

        if matched and matched_shared_mods:
            status = UsageStatus.UNKNOWN
            is_ambig = True
            detection_method = "mapping_ambiguous"
            confidence = 0.4
            shared_label = ", ".join(sorted(matched_shared_mods))
            notes = (
                f"Import matched module(s) [{shared_label}], but multiple declared packages "
                "provide the same module; ownership is ambiguous."
            )
            warnings.append(
                UsageAnalysisWarning(
                    file_path=dep.manifest_file,
                    line_number=dep.line_number,
                    code="ambiguous_mapping",
                    message=f"Multiple declared packages map to module(s): {shared_label}.",
                )
            )
        elif matched:
            has_referenced = any(
                imp.reference_count is not None and imp.reference_count > 0 for imp in matched
            )
            has_indeterminate = any(imp.reference_count is None for imp in matched)
            if has_referenced:
                status = UsageStatus.REFERENCED
                confidence = 0.95
                notes = (
                    f"Matched {len(matched)} import(s) across {len(importing_files)} file(s) "
                    f"with {total_refs} observed reference(s). Static evidence only; "
                    "runtime execution is not verified."
                )
            elif has_indeterminate:
                status = UsageStatus.IMPORTED
                confidence = 0.8
                notes = (
                    f"Matched {len(matched)} import(s) across {len(importing_files)} file(s); "
                    "reference count is indeterminate (e.g., wildcard or bare root import)."
                )
            else:
                status = UsageStatus.IMPORTED_NOT_REFERENCED
                confidence = 0.9
                notes = (
                    f"Matched {len(matched)} import(s) across {len(importing_files)} file(s), "
                    "but no further reference was observed for the imported binding(s)."
                )
            detection_method = eco_analyzer.detection_method
        elif eco_failed > 0:
            status = UsageStatus.UNKNOWN
            is_ambig = True
            detection_method = eco_analyzer.detection_method
            confidence = 0.0
            notes = (
                f"No matching import observed in parsed {eco} files, but {eco_failed} "
                f"{eco} file(s) failed parsing; usage cannot be determined reliably."
            )
        elif eco_analyzed == 0:
            status = UsageStatus.UNKNOWN
            is_ambig = True
            detection_method = eco_analyzer.detection_method
            confidence = 0.0
            notes = (
                f"No {eco} source files were available for analysis; "
                "import usage cannot be determined."
            )
        else:
            status = UsageStatus.NOT_OBSERVED
            is_ambig = False
            detection_method = eco_analyzer.detection_method
            confidence = 0.7
            notes = (
                f"No matching static import was observed in analyzed {eco} files. "
                "This does not prove the package is unused (it may be loaded dynamically, "
                "via plugins, reflection, entry points, CLI tools, templates, or transitively)."
            )

        records.append(
            DependencyUsageRecord(
                package_name=dep.name,
                normalized_name=norm,
                ecosystem=eco,
                group=dep.group,
                manifest_file=dep.manifest_file,
                manifest_line=dep.line_number,
                version=dep.version,
                candidate_modules=candidates,
                status=status,
                matched_imports=matched,
                total_references=total_refs,
                importing_files=importing_files,
                detection_method=detection_method,
                confidence=confidence,
                is_ambiguous=is_ambig,
                notes=notes,
            )
        )

    undeclared: list[SourceImport] = []
    for eco, eco_third_party in third_party_by_eco.items():
        eco_matched_ids = matched_third_party_by_eco[eco]
        undeclared.extend(
            imp for imp_idx, imp in enumerate(eco_third_party) if imp_idx not in eco_matched_ids
        )

    all_internal_roots: set[str] = set()
    for roots in internal_roots_by_eco.values():
        all_internal_roots.update(roots)

    summary = dict(sorted(Counter(rec.status.value for rec in records).items()))

    return DependencyUsageReport(
        dependencies=records,
        observed_imports=all_imports,
        undeclared_third_party_imports=undeclared,
        warnings=warnings,
        files_analyzed=sum(files_analyzed_by_eco.values()),
        files_failed=sum(files_failed_by_eco.values()),
        internal_modules=sorted(all_internal_roots),
        summary_counts=summary,
    )
