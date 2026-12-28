"""Deterministic, runnable multi-file project generator with isolated sandbox verification."""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from code_engine.sandbox.docker_runner import DockerSandboxRunner
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest
from shared.utilities import safe_resolve_path

StackChoice = Literal["auto", "python-fastapi", "node-express"]


@dataclass
class GeneratedFile:
    """Single generated file inside a multi-file project."""

    path: str
    language: str
    content: str


@dataclass
class GeneratedProjectResult:
    """Complete multi-file project generation and sandbox verification result."""

    project_name: str
    slug: str
    stack: str
    include_database: bool
    files: list[GeneratedFile] = field(default_factory=list)
    entry_command: str = ""
    verified: bool = False
    verification_status: str = EvidenceStatus.NOT_DETECTED.value
    verification_exit_code: int | None = None
    verification_stdout: str = ""
    verification_stderr: str = ""
    verification_error: str | None = None


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "codelens-app"


def _infer_stack(description: str, requested: StackChoice) -> str:
    if requested != "auto":
        return requested
    lower = description.lower()
    if any(tok in lower for tok in ("node", "express", "javascript", "typescript", "react")):
        return "node-express"
    return "python-fastapi"


def _infer_database(description: str, override: bool | None) -> bool:
    if override is not None:
        return override
    lower = description.lower()
    return any(
        tok in lower
        for tok in ("database", "postgres", "sqlite", "sql", "crud", "student", "inventory", "records")
    )


def _build_python_files(name: str, slug: str, description: str, include_db: bool) -> list[GeneratedFile]:
    db_req = "sqlalchemy>=2.0.35\n" if include_db else ""
    files = [
        GeneratedFile(
            path="requirements.txt",
            language="text",
            content=f"fastapi>=0.115.0\nuvicorn[standard]>=0.30.0\npydantic>=2.9.0\n{db_req}pytest>=8.3.0\n",
        ),
        GeneratedFile(
            path=".env.example",
            language="dotenv",
            content=(
                f"APP_NAME={name}\n"
                "APP_ENV=development\n"
                + ("DATABASE_URL=sqlite:///./app.db\n" if include_db else "")
            ),
        ),
        GeneratedFile(
            path="app/__init__.py",
            language="python",
            content=f'"""{name} package."""\n',
        ),
        GeneratedFile(
            path="app/store.py",
            language="python",
            content=(
                '"""In-memory / SQLite-ready domain store."""\n\n'
                "from __future__ import annotations\n\n"
                "from dataclasses import dataclass, field\n"
                "from uuid import uuid4\n\n\n"
                "@dataclass\n"
                "class ItemRecord:\n"
                "    id: str\n"
                "    name: str\n"
                "    details: str = ''\n\n\n"
                "class ItemStore:\n"
                "    def __init__(self) -> None:\n"
                "        self._items: dict[str, ItemRecord] = {}\n\n"
                "    def create(self, name: str, details: str = '') -> ItemRecord:\n"
                "        clean = name.strip()\n"
                "        if not clean:\n"
                "            raise ValueError('name must not be empty')\n"
                "        rec = ItemRecord(id=uuid4().hex[:12], name=clean, details=details.strip())\n"
                "        self._items[rec.id] = rec\n"
                "        return rec\n\n"
                "    def list_all(self) -> list[ItemRecord]:\n"
                "        return list(self._items.values())\n\n"
                "    def get(self, item_id: str) -> ItemRecord | None:\n"
                "        return self._items.get(item_id)\n\n"
                "    def delete(self, item_id: str) -> bool:\n"
                "        return self._items.pop(item_id, None) is not None\n"
            ),
        ),
        GeneratedFile(
            path="app/main.py",
            language="python",
            content=(
                f'"""FastAPI application entrypoint for {name}."""\n\n'
                "from __future__ import annotations\n\n"
                "from fastapi import FastAPI, HTTPException\n"
                "from pydantic import BaseModel, Field\n\n"
                "from app.store import ItemStore\n\n"
                f"app = FastAPI(title={name!r}, description={description!r})\n"
                "store = ItemStore()\n\n\n"
                "class CreateItemRequest(BaseModel):\n"
                "    name: str = Field(min_length=1, max_length=120)\n"
                "    details: str = Field(default='', max_length=500)\n\n\n"
                "@app.get('/health')\n"
                "def health() -> dict[str, str]:\n"
                f"    return {{'status': 'ok', 'service': {slug!r}}}\n\n\n"
                "@app.get('/items')\n"
                "def list_items() -> list[dict[str, str]]:\n"
                "    return [{'id': r.id, 'name': r.name, 'details': r.details} for r in store.list_all()]\n\n\n"
                "@app.post('/items', status_code=201)\n"
                "def create_item(payload: CreateItemRequest) -> dict[str, str]:\n"
                "    rec = store.create(payload.name, payload.details)\n"
                "    return {'id': rec.id, 'name': rec.name, 'details': rec.details}\n\n\n"
                "@app.delete('/items/{item_id}')\n"
                "def delete_item(item_id: str) -> dict[str, bool]:\n"
                "    if not store.delete(item_id):\n"
                "        raise HTTPException(status_code=404, detail='Item not found')\n"
                "    return {'deleted': True}\n"
            ),
        ),
        GeneratedFile(
            path="tests/__init__.py",
            language="python",
            content="",
        ),
        GeneratedFile(
            path="tests/test_app.py",
            language="python",
            content=(
                '"""Automated verification suite for generated domain logic and syntax."""\n\n'
                "import ast\n"
                "import unittest\n"
                "from pathlib import Path\n\n"
                "from app.store import ItemStore\n\n\n"
                "class TestGeneratedProject(unittest.TestCase):\n"
                "    def test_crud_store(self) -> None:\n"
                "        store = ItemStore()\n"
                "        created = store.create('Sample Record', 'Verified in sandbox')\n"
                "        self.assertEqual(len(store.list_all()), 1)\n"
                "        self.assertEqual(store.get(created.id).name, 'Sample Record')\n"
                "        self.assertTrue(store.delete(created.id))\n"
                "        self.assertEqual(len(store.list_all()), 0)\n\n"
                "    def test_empty_name_rejected(self) -> None:\n"
                "        store = ItemStore()\n"
                "        with self.assertRaises(ValueError):\n"
                "            store.create('   ')\n\n"
                "    def test_main_compiles(self) -> None:\n"
                "        main_path = Path(__file__).resolve().parent.parent / 'app' / 'main.py'\n"
                "        ast.parse(main_path.read_text(encoding='utf-8'), filename=str(main_path))\n\n\n"
                "if __name__ == '__main__':\n"
                "    unittest.main(verbosity=2)\n"
            ),
        ),
        GeneratedFile(
            path="verify_runner.py",
            language="python",
            content=(
                "import sys\n"
                "import unittest\n\n"
                "suite = unittest.defaultTestLoader.discover('tests', pattern='test_*.py')\n"
                "result = unittest.TextTestRunner(verbosity=2).run(suite)\n"
                "sys.exit(0 if result.wasSuccessful() else 1)\n"
            ),
        ),
        GeneratedFile(
            path="Dockerfile",
            language="dockerfile",
            content=(
                "FROM python:3.12-slim\n"
                "WORKDIR /app\n"
                "COPY requirements.txt .\n"
                "RUN pip install --no-cache-dir -r requirements.txt\n"
                "COPY . .\n"
                "EXPOSE 8000\n"
                'CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]\n'
            ),
        ),
        GeneratedFile(
            path="README.md",
            language="markdown",
            content=(
                f"# {name}\n\n"
                f"{description}\n\n"
                "## Quick Start\n\n"
                "```bash\n"
                "python -m venv .venv\n"
                "pip install -r requirements.txt\n"
                "uvicorn app.main:app --reload\n"
                "```\n\n"
                "## Run Verification Tests\n\n"
                "```bash\n"
                "python verify_runner.py\n"
                "```\n"
            ),
        ),
    ]
    if include_db:
        files.append(
            GeneratedFile(
                path="docker-compose.yml",
                language="yaml",
                content=(
                    "services:\n"
                    "  api:\n"
                    "    build: .\n"
                    "    ports:\n"
                    '      - "8000:8000"\n'
                    "    env_file:\n"
                    "      - .env\n"
                ),
            )
        )
    return files


def _build_node_files(name: str, slug: str, description: str, include_db: bool) -> list[GeneratedFile]:
    return [
        GeneratedFile(
            path="package.json",
            language="json",
            content=(
                "{\n"
                f'  "name": "{slug}",\n'
                '  "version": "0.1.0",\n'
                '  "private": true,\n'
                '  "scripts": {\n'
                '    "start": "node src/index.js",\n'
                '    "test": "node --test tests/app.test.js"\n'
                "  },\n"
                '  "dependencies": {\n'
                '    "express": "^4.21.0"\n'
                "  }\n"
                "}\n"
            ),
        ),
        GeneratedFile(
            path=".env.example",
            language="dotenv",
            content=(
                f"APP_NAME={name}\n"
                "PORT=3000\n"
                + ("DATABASE_URL=postgres://localhost:5432/app\n" if include_db else "")
            ),
        ),
        GeneratedFile(
            path="src/store.js",
            language="javascript",
            content=(
                "class ItemStore {\n"
                "  constructor() {\n"
                "    this.items = new Map();\n"
                "  }\n"
                "  create(name, details = '') {\n"
                "    const clean = String(name || '').trim();\n"
                "    if (!clean) throw new Error('name must not be empty');\n"
                "    const id = Math.random().toString(36).slice(2, 10);\n"
                "    const rec = { id, name: clean, details: String(details || '').trim() };\n"
                "    this.items.set(id, rec);\n"
                "    return rec;\n"
                "  }\n"
                "  listAll() {\n"
                "    return Array.from(this.items.values());\n"
                "  }\n"
                "  remove(id) {\n"
                "    return this.items.delete(id);\n"
                "  }\n"
                "}\n"
                "module.exports = { ItemStore };\n"
            ),
        ),
        GeneratedFile(
            path="src/index.js",
            language="javascript",
            content=(
                "const http = require('node:http');\n"
                "const { ItemStore } = require('./store');\n"
                "const store = new ItemStore();\n"
                "const port = Number(process.env.PORT || 3000);\n"
                "const server = http.createServer((req, res) => {\n"
                "  if (req.url === '/health') {\n"
                "    res.writeHead(200, { 'Content-Type': 'application/json' });\n"
                f"    res.end(JSON.stringify({{ status: 'ok', service: '{slug}' }}));\n"
                "    return;\n"
                "  }\n"
                "  res.writeHead(200, { 'Content-Type': 'application/json' });\n"
                "  res.end(JSON.stringify({ items: store.listAll() }));\n"
                "});\n"
                "if (require.main === module) {\n"
                "  server.listen(port);\n"
                "}\n"
                "module.exports = { server, store };\n"
            ),
        ),
        GeneratedFile(
            path="tests/app.test.js",
            language="javascript",
            content=(
                "const test = require('node:test');\n"
                "const assert = require('node:assert/strict');\n"
                "const { ItemStore } = require('../src/store');\n\n"
                "test('ItemStore CRUD works', () => {\n"
                "  const store = new ItemStore();\n"
                "  const item = store.create('Sample Node Item', 'Verified');\n"
                "  assert.equal(store.listAll().length, 1);\n"
                "  assert.equal(item.name, 'Sample Node Item');\n"
                "  assert.equal(store.remove(item.id), true);\n"
                "  assert.equal(store.listAll().length, 0);\n"
                "});\n"
            ),
        ),
        GeneratedFile(
            path="Dockerfile",
            language="dockerfile",
            content=(
                "FROM node:20-alpine\n"
                "WORKDIR /app\n"
                "COPY package.json .\n"
                "RUN npm install --omit=dev\n"
                "COPY . .\n"
                "EXPOSE 3000\n"
                'CMD ["npm", "start"]\n'
            ),
        ),
        GeneratedFile(
            path="README.md",
            language="markdown",
            content=(
                f"# {name}\n\n"
                f"{description}\n\n"
                "## Run Tests\n\n"
                "```bash\n"
                "node --test tests/app.test.js\n"
                "```\n"
            ),
        ),
    ]


def build_and_verify_project(
    *,
    project_name: str,
    description: str,
    stack: StackChoice = "auto",
    include_database: bool | None = None,
    verify_in_sandbox: bool = True,
    project_id: str = "generator_preview",
) -> GeneratedProjectResult:
    """Generate a multi-file project and optionally verify it in DockerSandboxRunner."""
    resolved_stack = _infer_stack(description, stack)
    resolved_db = _infer_database(description, include_database)
    slug = _slugify(project_name)

    if resolved_stack == "node-express":
        files = _build_node_files(project_name, slug, description, resolved_db)
        verify_entry = "tests/app.test.js"
        verify_lang = "javascript"
        entry_cmd = "node src/index.js"
    else:
        files = _build_python_files(project_name, slug, description, resolved_db)
        verify_entry = "verify_runner.py"
        verify_lang = "python"
        entry_cmd = "uvicorn app.main:app --reload"

    result = GeneratedProjectResult(
        project_name=project_name,
        slug=slug,
        stack=resolved_stack,
        include_database=resolved_db,
        files=files,
        entry_command=entry_cmd,
    )

    with tempfile.TemporaryDirectory(prefix="codelens_gen_") as tmpdir:
        root = Path(tmpdir)
        for item in files:
            target = safe_resolve_path(root, item.path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item.content, encoding="utf-8")

        if not verify_in_sandbox:
            result.verification_status = EvidenceStatus.SOURCE_CONFIRMED.value
            return result

        runner = DockerSandboxRunner()
        exec_res = runner.execute(
            ExecutionRequest(
                project_id=project_id,
                language=verify_lang,
                entrypoint=verify_entry,
                timeout_seconds=15,
                network_disabled=True,
            ),
            project_path=root,
        )
        result.verification_status = exec_res.status.value
        result.verification_exit_code = exec_res.exit_code
        result.verification_stdout = exec_res.stdout
        result.verification_stderr = exec_res.stderr
        result.verification_error = exec_res.error_message
        result.verified = exec_res.executed and exec_res.exit_code == 0
        return result


_EXCLUDED_ARCHIVE_NAMES = {".env", ".DS_Store", "Thumbs.db"}
_EXCLUDED_ARCHIVE_DIRS = {"__pycache__", ".git", ".venv", "node_modules", ".pytest_cache"}


def build_project_zip_bytes(built: GeneratedProjectResult) -> bytes:
    """Package generated project files into a traversal-safe ZIP archive excluding secrets/temps."""
    buf = io.BytesIO()
    slug = _slugify(built.slug)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in built.files:
            posix = PurePosixPath(item.path.replace("\\", "/"))
            if posix.is_absolute() or ".." in posix.parts:
                raise ValueError(f"Unsafe archive path rejected: {item.path}")
            if posix.name in _EXCLUDED_ARCHIVE_NAMES or posix.suffix == ".pyc":
                continue
            if any(part in _EXCLUDED_ARCHIVE_DIRS for part in posix.parts):
                continue
            zf.writestr(f"{slug}/{posix.as_posix()}", item.content)
    return buf.getvalue()
