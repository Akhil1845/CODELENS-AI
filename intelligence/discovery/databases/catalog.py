"""Database engine, ORM/ODM, and migration-tool catalog with usage-stage separation.

Distinguishes:
    - ``manifest_declaration`` (``CONFIGURATION_CONFIRMED``)
    - ``configuration_only`` (``CONFIGURATION_CONFIRMED``)
    - ``verified_import`` (``INFERRED``)
    - ``client_or_connection_init`` (``SOURCE_CONFIRMED``)
    - ``query_or_operation_usage`` (``SOURCE_CONFIRMED``)

Never executes code, connects to databases, or exposes connection URLs/credentials.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from intelligence.detectors.pattern_matcher import (
    JS_TS_EXTENSIONS,
    _filter_non_python_lines,
    _matchable_lines,
    filter_env_template_lines,
)
from intelligence.discovery.agents.scope import dotted_name
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
    pick_manifest_version,
    sanitize_version,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_JS_TS_EXTS: frozenset[str] = JS_TS_EXTENSIONS
_URL_CLUE_EXTS: frozenset[str] = (
    frozenset({".py", ".sql", ".ini", ".yaml", ".yml", ".toml", ".prisma", ".cfg", ".conf", ".properties"})
    | JS_TS_EXTENSIONS
)
_PRISMA_DATASOURCE_RE = re.compile(
    r"""\bdatasource\s+[A-Za-z_][A-Za-z0-9_]*\s*\{([^}]*)\}""",
    re.DOTALL,
)
_PRISMA_PROVIDER_RE = re.compile(r"""\bprovider\s*=\s*(['"])([A-Za-z0-9_-]+)\1""")
_PRISMA_PROVIDER_TO_TECH_ID: dict[str, str] = {
    "postgresql": "postgresql",
    "postgres": "postgresql",
    "mysql": "mysql",
    "sqlite": "sqlite",
    "sqlserver": "mssql",
    "mongodb": "mongodb",
    "cockroachdb": "cockroachdb",
}


@dataclass(frozen=True)
class _DbSpec:
    tech_id: str
    name: str
    category: str  # database | vector_database | graph_database | search_database | analytics_database | orm | odm | database_migration
    py_deps: tuple[str, ...] = ()
    npm_deps: tuple[str, ...] = ()
    py_modules: tuple[str, ...] = ()
    npm_packages: tuple[str, ...] = ()
    url_patterns: tuple[re.Pattern[str], ...] = ()
    init_symbols: frozenset[str] = frozenset()
    query_methods: frozenset[str] = frozenset()
    config_filenames: tuple[str, ...] = ()


_DB_SPECS: tuple[_DbSpec, ...] = (
    # --- Relational Databases ---
    _DbSpec(
        tech_id="postgresql",
        name="PostgreSQL",
        category="database",
        py_deps=("psycopg", "psycopg2", "psycopg2-binary", "asyncpg"),
        npm_deps=("pg", "pg-pool", "postgres"),
        py_modules=("psycopg", "psycopg2", "asyncpg"),
        npm_packages=("pg", "pg-pool", "postgres"),
        url_patterns=(re.compile(r"\bpostgres(?:ql)?(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
        init_symbols=frozenset(
            {
                "connect",
                "create_pool",
                "Pool",
                "Client",
                "Connection",
                "AsyncConnection",
                "ConnectionPool",
                "AsyncConnectionPool",
            }
        ),
        query_methods=frozenset({"execute", "executemany", "fetch", "fetchrow", "fetchval", "query"}),
    ),
    _DbSpec(
        tech_id="mysql",
        name="MySQL / MariaDB",
        category="database",
        py_deps=("pymysql", "aiomysql", "mysqlclient", "mysql-connector-python", "mariadb"),
        npm_deps=("mysql", "mysql2", "mariadb"),
        py_modules=("pymysql", "aiomysql", "MySQLdb", "mysql.connector", "mariadb"),
        npm_packages=("mysql", "mysql2", "mariadb"),
        url_patterns=(re.compile(r"\b(?:mysql|mariadb)(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
        init_symbols=frozenset({"connect", "create_pool", "createPool", "createConnection", "Connection"}),
        query_methods=frozenset({"execute", "query", "executemany"}),
    ),
    _DbSpec(
        tech_id="sqlite",
        name="SQLite",
        category="database",
        py_deps=("aiosqlite",),
        npm_deps=("sqlite3", "better-sqlite3"),
        py_modules=("sqlite3", "aiosqlite"),
        npm_packages=("sqlite3", "better-sqlite3"),
        url_patterns=(re.compile(r"\bsqlite(?:\+[a-z0-9_]+)?:///", re.IGNORECASE),),
        init_symbols=frozenset({"connect", "Database"}),
        query_methods=frozenset({"execute", "executescript", "prepare", "all", "get", "run"}),
    ),
    _DbSpec(
        tech_id="mssql",
        name="Microsoft SQL Server",
        category="database",
        py_deps=("pymssql", "pyodbc"),
        npm_deps=("mssql", "tedious"),
        py_modules=("pymssql", "pyodbc"),
        npm_packages=("mssql", "tedious"),
        url_patterns=(re.compile(r"\bmssql(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
        init_symbols=frozenset({"connect", "ConnectionPool"}),
        query_methods=frozenset({"execute", "query"}),
    ),
    _DbSpec(
        tech_id="oracle",
        name="Oracle Database",
        category="database",
        py_deps=("oracledb", "cx-oracle"),
        npm_deps=("oracledb",),
        py_modules=("oracledb", "cx_Oracle"),
        npm_packages=("oracledb",),
        url_patterns=(re.compile(r"\boracle(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
        init_symbols=frozenset({"connect", "create_pool", "getConnection"}),
        query_methods=frozenset({"execute", "executemany"}),
    ),
    _DbSpec(
        tech_id="cockroachdb",
        name="CockroachDB",
        category="database",
        py_deps=("sqlalchemy-cockroachdb",),
        py_modules=("cockroachdb",),
        url_patterns=(re.compile(r"\bcockroachdb(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
    ),
    # --- NoSQL & Key-Value ---
    _DbSpec(
        tech_id="mongodb",
        name="MongoDB",
        category="database",
        py_deps=("pymongo", "motor"),
        npm_deps=("mongodb",),
        py_modules=("pymongo", "motor"),
        npm_packages=("mongodb",),
        url_patterns=(re.compile(r"\bmongodb(?:\+srv)?://", re.IGNORECASE),),
        init_symbols=frozenset({"MongoClient", "AsyncIOMotorClient"}),
        query_methods=frozenset({"find", "find_one", "insert_one", "update_one", "delete_one", "aggregate", "collection"}),
    ),
    _DbSpec(
        tech_id="redis",
        name="Redis",
        category="database",
        py_deps=("redis", "aioredis"),
        npm_deps=("redis", "ioredis"),
        py_modules=("redis", "aioredis"),
        npm_packages=("redis", "ioredis"),
        url_patterns=(re.compile(r"\brediss?://", re.IGNORECASE),),
        init_symbols=frozenset({"Redis", "StrictRedis", "from_url", "createClient", "Cluster"}),
        query_methods=frozenset({"get", "set", "hget", "hset", "delete", "publish", "subscribe", "lpush", "rpop"}),
    ),
    _DbSpec(
        tech_id="dynamodb",
        name="Amazon DynamoDB",
        category="database",
        npm_deps=("@aws-sdk/client-dynamodb", "@aws-sdk/lib-dynamodb"),
        npm_packages=("@aws-sdk/client-dynamodb", "@aws-sdk/lib-dynamodb"),
        init_symbols=frozenset({"DynamoDBClient", "DynamoDBDocumentClient"}),
        query_methods=frozenset({"send", "get_item", "put_item", "query", "scan"}),
    ),
    _DbSpec(
        tech_id="cassandra",
        name="Apache Cassandra",
        category="database",
        py_deps=("cassandra-driver",),
        npm_deps=("cassandra-driver",),
        py_modules=("cassandra",),
        npm_packages=("cassandra-driver",),
        init_symbols=frozenset({"Cluster", "Client"}),
        query_methods=frozenset({"execute", "connect"}),
    ),
    # --- Graph Databases ---
    _DbSpec(
        tech_id="neo4j",
        name="Neo4j",
        category="graph_database",
        py_deps=("neo4j",),
        npm_deps=("neo4j-driver",),
        py_modules=("neo4j",),
        npm_packages=("neo4j-driver",),
        url_patterns=(re.compile(r"\b(?:neo4j|bolt)(?:\+s|\+ssc)?://", re.IGNORECASE),),
        init_symbols=frozenset({"GraphDatabase", "AsyncGraphDatabase", "driver"}),
        query_methods=frozenset({"session", "run", "execute_query"}),
    ),
    # --- Vector Databases ---
    _DbSpec(
        tech_id="chromadb",
        name="ChromaDB",
        category="vector_database",
        py_deps=("chromadb",),
        npm_deps=("chromadb",),
        py_modules=("chromadb",),
        npm_packages=("chromadb",),
        init_symbols=frozenset({"PersistentClient", "HttpClient", "EphemeralClient", "Client", "ChromaClient"}),
        query_methods=frozenset({"get_or_create_collection", "query", "add", "upsert"}),
    ),
    _DbSpec(
        tech_id="pgvector",
        name="pgvector",
        category="vector_database",
        py_deps=("pgvector",),
        py_modules=("pgvector",),
        url_patterns=(re.compile(r"CREATE\s+EXTENSION\s+(?:IF\s+NOT\s+EXISTS\s+)?vector\b", re.IGNORECASE),),
    ),
    _DbSpec(
        tech_id="qdrant",
        name="Qdrant",
        category="vector_database",
        py_deps=("qdrant-client",),
        npm_deps=("@qdrant/js-client-rest",),
        py_modules=("qdrant_client",),
        npm_packages=("@qdrant/js-client-rest",),
        init_symbols=frozenset({"QdrantClient", "AsyncQdrantClient"}),
        query_methods=frozenset({"search", "upsert", "create_collection", "query_points"}),
    ),
    _DbSpec(
        tech_id="pinecone",
        name="Pinecone",
        category="vector_database",
        py_deps=("pinecone", "pinecone-client"),
        npm_deps=("@pinecone-database/pinecone",),
        py_modules=("pinecone",),
        npm_packages=("@pinecone-database/pinecone",),
        init_symbols=frozenset({"Pinecone", "Index"}),
        query_methods=frozenset({"query", "upsert", "create_index"}),
    ),
    _DbSpec(
        tech_id="weaviate",
        name="Weaviate",
        category="vector_database",
        py_deps=("weaviate-client",),
        npm_deps=("weaviate-client", "weaviate-ts-client"),
        py_modules=("weaviate",),
        npm_packages=("weaviate-client", "weaviate-ts-client"),
        init_symbols=frozenset({"connect_to_local", "connect_to_weaviate_cloud", "Client", "WeaviateClient"}),
    ),
    _DbSpec(
        tech_id="milvus",
        name="Milvus",
        category="vector_database",
        py_deps=("pymilvus",),
        npm_deps=("@zilliz/milvus2-sdk-node",),
        py_modules=("pymilvus",),
        npm_packages=("@zilliz/milvus2-sdk-node",),
        init_symbols=frozenset({"MilvusClient", "connections"}),
        query_methods=frozenset({"search", "insert", "create_collection"}),
    ),
    _DbSpec(
        tech_id="faiss",
        name="FAISS",
        category="vector_database",
        py_deps=("faiss-cpu", "faiss-gpu"),
        py_modules=("faiss",),
        init_symbols=frozenset({"IndexFlatL2", "IndexFlatIP", "IndexIVFFlat", "IndexHNSWFlat"}),
    ),
    # --- Search & Analytics ---
    _DbSpec(
        tech_id="elasticsearch",
        name="Elasticsearch",
        category="search_database",
        py_deps=("elasticsearch",),
        npm_deps=("@elastic/elasticsearch",),
        py_modules=("elasticsearch",),
        npm_packages=("@elastic/elasticsearch",),
        init_symbols=frozenset({"Elasticsearch", "AsyncElasticsearch", "Client"}),
        query_methods=frozenset({"search", "index", "bulk", "get"}),
    ),
    _DbSpec(
        tech_id="opensearch",
        name="OpenSearch",
        category="search_database",
        py_deps=("opensearch-py",),
        npm_deps=("@opensearch-project/opensearch",),
        py_modules=("opensearchpy",),
        npm_packages=("@opensearch-project/opensearch",),
        init_symbols=frozenset({"OpenSearch", "AsyncOpenSearch", "Client"}),
        query_methods=frozenset({"search", "index", "bulk"}),
    ),
    _DbSpec(
        tech_id="clickhouse",
        name="ClickHouse",
        category="analytics_database",
        py_deps=("clickhouse-connect", "clickhouse-driver"),
        npm_deps=("@clickhouse/client",),
        py_modules=("clickhouse_connect", "clickhouse_driver"),
        npm_packages=("@clickhouse/client",),
        init_symbols=frozenset({"get_client", "Client", "createClient"}),
        query_methods=frozenset({"query", "insert", "command", "execute"}),
    ),
    _DbSpec(
        tech_id="duckdb",
        name="DuckDB",
        category="analytics_database",
        py_deps=("duckdb",),
        npm_deps=("duckdb",),
        py_modules=("duckdb",),
        npm_packages=("duckdb",),
        init_symbols=frozenset({"connect", "Database"}),
        query_methods=frozenset({"execute", "sql", "all"}),
    ),
    # --- Python ORMs & ODMs ---
    _DbSpec(
        tech_id="sqlalchemy",
        name="SQLAlchemy",
        category="orm",
        py_deps=("sqlalchemy",),
        py_modules=("sqlalchemy",),
        init_symbols=frozenset(
            {
                "create_engine",
                "create_async_engine",
                "sessionmaker",
                "async_sessionmaker",
                "DeclarativeBase",
                "declarative_base",
                "Session",
                "AsyncSession",
            }
        ),
        query_methods=frozenset({"execute", "scalars", "query", "commit", "add", "flush"}),
    ),
    _DbSpec(
        tech_id="sqlmodel",
        name="SQLModel",
        category="orm",
        py_deps=("sqlmodel",),
        py_modules=("sqlmodel",),
        init_symbols=frozenset({"SQLModel", "create_engine", "Session", "select"}),
        query_methods=frozenset({"exec", "add", "commit"}),
    ),
    _DbSpec(
        tech_id="django_orm",
        name="Django ORM",
        category="orm",
        py_deps=("django",),
        py_modules=("django.db",),
        init_symbols=frozenset({"Model", "connection"}),
        query_methods=frozenset({"filter", "get", "all", "create", "select_related", "prefetch_related"}),
    ),
    _DbSpec(
        tech_id="peewee",
        name="Peewee",
        category="orm",
        py_deps=("peewee",),
        py_modules=("peewee",),
        init_symbols=frozenset({"Model", "SqliteDatabase", "PostgresqlDatabase", "MySQLDatabase"}),
        query_methods=frozenset({"select", "create", "get"}),
    ),
    _DbSpec(
        tech_id="tortoise_orm",
        name="Tortoise ORM",
        category="orm",
        py_deps=("tortoise-orm",),
        py_modules=("tortoise",),
        init_symbols=frozenset({"Model", "Tortoise", "init"}),
        query_methods=frozenset({"filter", "all", "create", "get"}),
    ),
    _DbSpec(
        tech_id="pony_orm",
        name="Pony ORM",
        category="orm",
        py_deps=("pony",),
        py_modules=("pony.orm", "pony"),
        init_symbols=frozenset({"Database", "Entity", "db_session"}),
    ),
    _DbSpec(
        tech_id="prisma_py",
        name="Prisma (Python)",
        category="orm",
        py_deps=("prisma",),
        py_modules=("prisma",),
        init_symbols=frozenset({"Prisma"}),
        query_methods=frozenset({"connect", "disconnect"}),
    ),
    _DbSpec(
        tech_id="mongoengine",
        name="MongoEngine",
        category="odm",
        py_deps=("mongoengine",),
        py_modules=("mongoengine",),
        init_symbols=frozenset({"Document", "connect"}),
    ),
    _DbSpec(
        tech_id="beanie",
        name="Beanie ODM",
        category="odm",
        py_deps=("beanie",),
        py_modules=("beanie",),
        init_symbols=frozenset({"Document", "init_beanie"}),
    ),
    # --- JS/TS ORMs & Query Builders ---
    _DbSpec(
        tech_id="prisma_js",
        name="Prisma ORM",
        category="orm",
        npm_deps=("prisma", "@prisma/client"),
        npm_packages=("@prisma/client", "prisma"),
        init_symbols=frozenset({"PrismaClient"}),
        config_filenames=("schema.prisma",),
    ),
    _DbSpec(
        tech_id="typeorm",
        name="TypeORM",
        category="orm",
        npm_deps=("typeorm",),
        npm_packages=("typeorm",),
        init_symbols=frozenset({"DataSource", "Entity", "getRepository"}),
        query_methods=frozenset({"getRepository", "find", "save", "createQueryBuilder"}),
    ),
    _DbSpec(
        tech_id="sequelize",
        name="Sequelize",
        category="orm",
        npm_deps=("sequelize",),
        npm_packages=("sequelize",),
        init_symbols=frozenset({"Sequelize", "Model"}),
        query_methods=frozenset({"define", "findAll", "findOne", "sync"}),
    ),
    _DbSpec(
        tech_id="drizzle",
        name="Drizzle ORM",
        category="orm",
        npm_deps=("drizzle-orm",),
        npm_packages=("drizzle-orm",),
        init_symbols=frozenset({"drizzle", "pgTable", "mysqlTable", "sqliteTable"}),
        query_methods=frozenset({"select", "insert", "update", "delete"}),
    ),
    _DbSpec(
        tech_id="mikroorm",
        name="MikroORM",
        category="orm",
        npm_deps=("@mikro-orm/core",),
        npm_packages=("@mikro-orm/core",),
        init_symbols=frozenset({"MikroORM", "Entity"}),
    ),
    _DbSpec(
        tech_id="mongoose",
        name="Mongoose ODM",
        category="odm",
        npm_deps=("mongoose",),
        npm_packages=("mongoose",),
        init_symbols=frozenset({"Schema", "model", "connect"}),
        query_methods=frozenset({"find", "findOne", "create", "save"}),
    ),
    _DbSpec(
        tech_id="knex",
        name="Knex.js",
        category="orm",
        npm_deps=("knex",),
        npm_packages=("knex",),
        init_symbols=frozenset({"knex"}),
        query_methods=frozenset({"select", "insert", "where", "raw"}),
    ),
    # --- Migration tools ---
    _DbSpec(
        tech_id="alembic",
        name="Alembic",
        category="database_migration",
        py_deps=("alembic",),
        py_modules=("alembic",),
        config_filenames=("alembic.ini",),
    ),
)


@dataclass
class _DbObs:
    spec: _DbSpec
    stages: set[str] = field(default_factory=set)
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    init_count: int = 0
    query_count: int = 0
    manifest_versions: list[str | None] = field(default_factory=list)
    source_files: set[str] = field(default_factory=set)
    seen_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)

    def add(self, bucket: list[EvidenceItem], ev: EvidenceItem, limit: int, kind: str) -> bool:
        key = (ev.file_path, ev.line_start, kind)
        if key in self.seen_keys or len(bucket) >= limit:
            return False
        self.seen_keys.add(key)
        bucket.append(ev)
        return True


def _mod_matches(mod: str, candidate: str) -> bool:
    return mod == candidate or mod.startswith(f"{candidate}.")


def _analyze_python_db_file(file: ScannedFile, obs_map: dict[str, _DbObs]) -> bool:
    if not isinstance(file.content, str):
        return False
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return False

    mod_aliases: dict[str, list[str]] = {}
    sym_aliases: dict[str, list[tuple[str, str]]] = {}

    for node in ast.walk(tree):
        ln = normalize_line_number(getattr(node, "lineno", None))
        if isinstance(node, ast.Import):
            for al in node.names:
                matched_ids = [
                    spec.tech_id
                    for spec in _DB_SPECS
                    if any(_mod_matches(al.name, pm) for pm in spec.py_modules)
                ]
                if matched_ids:
                    bound = al.asname or al.name
                    mod_aliases.setdefault(bound, []).extend(matched_ids)
                    for tid in matched_ids:
                        obs = obs_map[tid]
                        obs.stages.add("verified_import")
                        obs.source_files.add(file.relative_path)
                        obs.add(
                            obs.import_evidence,
                            make_line_evidence(
                                file,
                                line_number=ln,
                                snippet=None,
                                collector="database_detector",
                                status=EvidenceStatus.INFERRED,
                                confidence=0.8,
                                details={"technology": tid, "detection_method": "python_ast_import", "module": al.name},
                            ),
                            3,
                            f"imp:{al.name}",
                        )
        elif isinstance(node, ast.ImportFrom) and (node.level or 0) == 0 and node.module:
            mod = node.module
            for al in node.names:
                matched_ids = [
                    spec.tech_id
                    for spec in _DB_SPECS
                    if any(_mod_matches(mod, pm) for pm in spec.py_modules)
                ]
                if matched_ids:
                    bound = al.asname or al.name
                    if al.name != "*":
                        for tid in matched_ids:
                            sym_aliases.setdefault(bound, []).append((tid, al.name))
                    for tid in matched_ids:
                        obs = obs_map[tid]
                        obs.stages.add("verified_import")
                        obs.source_files.add(file.relative_path)
                        obs.add(
                            obs.import_evidence,
                            make_line_evidence(
                                file,
                                line_number=ln,
                                snippet=None,
                                collector="database_detector",
                                status=EvidenceStatus.INFERRED,
                                confidence=0.8,
                                details={"technology": tid, "detection_method": "python_ast_import", "module": mod, "symbol": al.name},
                            ),
                            3,
                            f"imp:{mod}:{al.name}",
                        )

    if not mod_aliases and not sym_aliases:
        return True

    db_vars: dict[str, str] = {}

    def _record_active(tid: str, ln: int | None, stage: str, symbol: str) -> None:
        obs = obs_map[tid]
        obs.stages.add(stage)
        obs.source_files.add(file.relative_path)
        added = obs.add(
            obs.active_evidence,
            make_line_evidence(
                file,
                line_number=ln,
                snippet=None,
                collector="database_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={"technology": tid, "stage": stage, "detection_method": "python_ast_call", "symbol": symbol},
            ),
            8,
            f"{stage}:{symbol}",
        )
        if added:
            if stage == "client_or_connection_init":
                obs.init_count += 1
            elif stage == "query_or_operation_usage":
                obs.query_count += 1

    def _check_boto_dynamodb(call: ast.Call) -> bool:
        callee = dotted_name(call.func)
        if not callee:
            return False
        head = callee.split(".", 1)[0]
        tail = callee.rsplit(".", 1)[-1]
        if (head == "boto3" or "boto" in head.lower()) and tail in {"client", "resource"}:
            if call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value == "dynamodb":
                _record_active("dynamodb", normalize_line_number(call.lineno), "client_or_connection_init", "dynamodb")
                return True
        return False

    def _resolve_init_call(call: ast.Call) -> str | None:
        callee = dotted_name(call.func)
        if not callee:
            return None
        ln = normalize_line_number(call.lineno)
        if callee in sym_aliases:
            for tid, sym in sym_aliases[callee]:
                if sym in obs_map[tid].spec.init_symbols:
                    _record_active(tid, ln, "client_or_connection_init", sym)
                    return tid
        elif "." in callee:
            head, tail = callee.rsplit(".", 1)
            for tid in mod_aliases.get(head, []):
                if tail in obs_map[tid].spec.init_symbols:
                    _record_active(tid, ln, "client_or_connection_init", tail)
                    return tid
            if "." in head:
                mod_alias, cls_name = head.split(".", 1)
                for tid in mod_aliases.get(mod_alias, []):
                    if cls_name in obs_map[tid].spec.init_symbols and tail in {"from_url", "connect"}:
                        _record_active(tid, ln, "client_or_connection_init", f"{cls_name}.{tail}")
                        return tid
            elif head in sym_aliases:
                for tid, sym in sym_aliases[head]:
                    if sym in obs_map[tid].spec.init_symbols and tail in {"from_url", "connect"}:
                        _record_active(tid, ln, "client_or_connection_init", f"{sym}.{tail}")
                        return tid
        return None

    def _visit_expr(node: ast.AST, local_vars: dict[str, str]) -> None:
        if isinstance(node, ast.Call):
            _check_boto_dynamodb(node)
            callee = dotted_name(node.func)
            ln = normalize_line_number(node.lineno)
            if callee:
                if callee in sym_aliases:
                    for tid, sym in sym_aliases[callee]:
                        if sym in obs_map[tid].spec.init_symbols:
                            _record_active(tid, ln, "client_or_connection_init", sym)
                elif "." in callee:
                    head, tail = callee.rsplit(".", 1)
                    if head in mod_aliases:
                        for tid in mod_aliases[head]:
                            if tail in obs_map[tid].spec.init_symbols:
                                _record_active(tid, ln, "client_or_connection_init", tail)
                    elif head in sym_aliases:
                        for tid, sym in sym_aliases[head]:
                            if sym in obs_map[tid].spec.init_symbols and tail in {"from_url", "connect"}:
                                _record_active(tid, ln, "client_or_connection_init", f"{sym}.{tail}")
                    elif "." in head:
                        mod_alias, cls_name = head.split(".", 1)
                        for tid in mod_aliases.get(mod_alias, []):
                            if cls_name in obs_map[tid].spec.init_symbols and tail in {"from_url", "connect"}:
                                _record_active(tid, ln, "client_or_connection_init", f"{cls_name}.{tail}")
                    elif head in local_vars:
                        tid = local_vars[head]
                        if tail in obs_map[tid].spec.query_methods:
                            _record_active(tid, ln, "query_or_operation_usage", tail)
            for arg in node.args:
                _visit_expr(arg, local_vars)
            for kw in node.keywords:
                _visit_expr(kw.value, local_vars)
            _visit_expr(node.func, local_vars)
            return
        for child in ast.iter_child_nodes(node):
            _visit_expr(child, local_vars)

    def _visit_stmt(stmt: ast.stmt, local_vars: dict[str, str]) -> None:
        if isinstance(stmt, ast.ClassDef):
            for base in stmt.bases:
                bname = dotted_name(base)
                if not bname:
                    continue
                if bname in sym_aliases:
                    for tid, sym in sym_aliases[bname]:
                        if sym in obs_map[tid].spec.init_symbols:
                            _record_active(tid, normalize_line_number(stmt.lineno), "client_or_connection_init", sym)
                elif "." in bname:
                    head, tail = bname.rsplit(".", 1)
                    for tid in mod_aliases.get(head, []):
                        if tail in obs_map[tid].spec.init_symbols:
                            _record_active(tid, normalize_line_number(stmt.lineno), "client_or_connection_init", tail)
            cls_vars = dict(local_vars)
            for child in stmt.body:
                _visit_stmt(child, cls_vars)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_vars = dict(local_vars)
            for child in stmt.body:
                _visit_stmt(child, fn_vars)
        elif isinstance(stmt, ast.Assign):
            hit_tid: str | None = None
            if isinstance(stmt.value, ast.Call):
                hit_tid = _resolve_init_call(stmt.value)
            _visit_expr(stmt.value, local_vars)
            for t in stmt.targets:
                tn = dotted_name(t)
                if not tn:
                    continue
                if hit_tid:
                    local_vars[tn] = hit_tid
                else:
                    local_vars.pop(tn, None)
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            hit_tid = None
            if isinstance(stmt.value, ast.Call):
                hit_tid = _resolve_init_call(stmt.value)
            _visit_expr(stmt.value, local_vars)
            tn = dotted_name(stmt.target)
            if tn:
                if hit_tid:
                    local_vars[tn] = hit_tid
                else:
                    local_vars.pop(tn, None)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                hit_tid = None
                if isinstance(item.context_expr, ast.Call):
                    hit_tid = _resolve_init_call(item.context_expr)
                _visit_expr(item.context_expr, local_vars)
                if item.optional_vars is not None:
                    tn = dotted_name(item.optional_vars)
                    if tn:
                        if hit_tid:
                            local_vars[tn] = hit_tid
                        else:
                            local_vars.pop(tn, None)
            for child in stmt.body:
                _visit_stmt(child, local_vars)
        else:
            for child_node in ast.iter_child_nodes(stmt):
                if isinstance(child_node, ast.stmt):
                    _visit_stmt(child_node, local_vars)
                elif isinstance(child_node, ast.expr):
                    _visit_expr(child_node, local_vars)

    for top_stmt in tree.body:
        _visit_stmt(top_stmt, db_vars)
    return True


_JS_IMP_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQ_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)


_JS_ASSIGN_DB_INIT_RE = re.compile(
    r"""^\s*(?:(?:export\s+)?(?:const|let|var)\s+)?([A-Za-z_$][\w$]*)\s*=\s*(?:await\s+)?(?:new\s+)?([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)?)\s*\("""
)
_JS_DB_QUERY_CALL_RE = re.compile(
    r"""\b([A-Za-z_$][\w$]*)\s*\.\s*([A-Za-z_$][\w$]*)\s*\("""
)


def _analyze_jsts_db_file(file: ScannedFile, obs_map: dict[str, _DbObs]) -> None:
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTS or not isinstance(file.content, str):
        return
    code_lines = _filter_non_python_lines(ext, file.content.splitlines())
    code = "\n".join(code_lines)
    # local_name -> list[(tech_id, imported_symbol)] where "*"/"default" denote module/default import.
    alias_to_targets: dict[str, list[tuple[str, str]]] = {}

    def _register_pkg(pkg: str, ln: int, local_pairs: list[tuple[str, str]]) -> None:
        for spec in _DB_SPECS:
            if any(pkg == p or pkg.startswith(f"{p}/") for p in spec.npm_packages):
                obs = obs_map[spec.tech_id]
                obs.stages.add("verified_import")
                obs.source_files.add(file.relative_path)
                obs.add(
                    obs.import_evidence,
                    make_line_evidence(
                        file,
                        line_number=ln,
                        snippet=None,
                        collector="database_detector",
                        status=EvidenceStatus.INFERRED,
                        confidence=0.8,
                        details={"technology": spec.tech_id, "detection_method": "js_ts_import", "module": pkg},
                    ),
                    3,
                    f"js_imp:{pkg}",
                )
                for imported_sym, local_name in local_pairs:
                    alias_to_targets.setdefault(local_name, []).append((spec.tech_id, imported_sym))

    for m in _JS_IMP_RE.finditer(code):
        if m.group(1):
            continue
        clause, pkg = m.group(2), m.group(4)
        pairs: list[tuple[str, str]] = []
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            for item in named.group(1).split(","):
                item = item.strip()
                if not item or re.match(r"^type\s+", item):
                    continue
                if " as " in item:
                    orig, local = item.split(" as ", 1)
                    pairs.append((orig.strip(), local.strip()))
                else:
                    pairs.append((item, item))
        else:
            d = clause.strip()
            if d.startswith("*"):
                ns_m = re.match(r"^\*\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)$", d)
                if ns_m:
                    pairs.append(("*", ns_m.group(1)))
            else:
                first = d.split(",", 1)[0].strip()
                if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", first):
                    pairs.append(("default", first))
        _register_pkg(pkg, code.count("\n", 0, m.start()) + 1, pairs)

    for m in _JS_REQ_RE.finditer(code):
        lhs, pkg = m.group(1).strip(), m.group(3)
        pairs = []
        if lhs.startswith("{") and lhs.endswith("}"):
            for raw in lhs[1:-1].split(","):
                tok = raw.strip()
                if not tok:
                    continue
                if ":" in tok:
                    orig, local = tok.split(":", 1)
                    pairs.append((orig.strip(), local.strip()))
                else:
                    pairs.append((tok, tok))
        else:
            pairs.append(("*", lhs))
        _register_pkg(pkg, code.count("\n", 0, m.start()) + 1, pairs)

    if not alias_to_targets:
        return

    def _record_js_active(tid: str, ln: int, stage: str, symbol: str) -> None:
        obs = obs_map[tid]
        obs.stages.add(stage)
        obs.source_files.add(file.relative_path)
        added = obs.add(
            obs.active_evidence,
            make_line_evidence(
                file,
                line_number=ln,
                snippet=None,
                collector="database_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.92 if stage == "client_or_connection_init" else 0.94,
                details={"technology": tid, "stage": stage, "detection_method": "js_ts_call", "symbol": symbol},
            ),
            6,
            f"js_{stage}:{symbol}",
        )
        if added:
            if stage == "client_or_connection_init":
                obs.init_count += 1
            elif stage == "query_or_operation_usage":
                obs.query_count += 1

    def _resolve_js_init(callee: str) -> tuple[str, str] | None:
        if "." in callee:
            head, tail = callee.split(".", 1)
            for tid, imported_sym in alias_to_targets.get(head, []):
                if imported_sym in {"*", "default"} and tail in obs_map[tid].spec.init_symbols:
                    return tid, tail
            return None
        for tid, imported_sym in alias_to_targets.get(callee, []):
            spec = obs_map[tid].spec
            if imported_sym in spec.init_symbols:
                return tid, imported_sym
            if imported_sym in {"*", "default"} and (
                callee in spec.init_symbols or spec.tech_id in {"knex", "drizzle", "sequelize"}
            ):
                return tid, callee
        return None

    client_vars: dict[str, str] = {}
    for line_no, code_line in enumerate(code_lines, start=1):
        if not code_line.strip():
            continue
        if assign_m := _JS_ASSIGN_DB_INIT_RE.match(code_line):
            var_name, callee = assign_m.group(1), assign_m.group(2)
            resolved = _resolve_js_init(callee)
            if resolved is not None:
                tid, sym = resolved
                client_vars[var_name] = tid
                _record_js_active(tid, line_no, "client_or_connection_init", sym)
                continue
        for call_m in _JS_DB_QUERY_CALL_RE.finditer(code_line):
            recv, method = call_m.group(1), call_m.group(2)
            if recv in client_vars:
                tid = client_vars[recv]
                if method in obs_map[tid].spec.query_methods:
                    _record_js_active(tid, line_no, "query_or_operation_usage", method)
                    continue
            init_hit = _resolve_js_init(f"{recv}.{method}")
            if init_hit is not None:
                _record_js_active(init_hit[0], line_no, "client_or_connection_init", init_hit[1])
        # Also catch bare/decorator init calls such as @Entity(), new PrismaClient(), connect().
        for alias, targets in alias_to_targets.items():
            for tid, imported_sym in set(targets):
                spec = obs_map[tid].spec
                if imported_sym in spec.init_symbols:
                    if re.search(rf"\b(?:new\s+)?{re.escape(alias)}\s*\(", code_line):
                        _record_js_active(tid, line_no, "client_or_connection_init", imported_sym)


def discover_databases_and_orms(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
) -> tuple[list[TechnologyMatch], int, list[str]]:
    """Return ``(matches, py_parse_errors, err_files)`` for DBs, ORMs, ODMs, and migrations."""
    obs_map: dict[str, _DbObs] = {spec.tech_id: _DbObs(spec=spec) for spec in _DB_SPECS}
    py_parse_errors = 0
    err_files: list[str] = []

    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        ext = f.extension.lower()
        name = f.filename.lower() or f.relative_path.lower().rsplit("/", 1)[-1]

        for spec in _DB_SPECS:
            if name in spec.config_filenames:
                obs = obs_map[spec.tech_id]
                obs.stages.add("configuration_only")
                obs.add(
                    obs.config_evidence,
                    EvidenceItem(
                        source=f.relative_path,
                        file_path=f.relative_path,
                        line_start=1,
                        line_end=min(f.line_count, 10) if f.line_count else None,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.95,
                        collector="database_detector",
                        details={"technology": spec.tech_id, "stage": "configuration_only", "detection_method": "config_file"},
                    ),
                    3,
                    f"cfg:{f.relative_path}",
                )

        if ext == ".prisma":
            cleaned_prisma = "\n".join(
                _filter_non_python_lines(".prisma", f.content.splitlines())
            )
            for ds_m in _PRISMA_DATASOURCE_RE.finditer(cleaned_prisma):
                prov_m = _PRISMA_PROVIDER_RE.search(ds_m.group(1))
                if not prov_m:
                    continue
                provider_raw = prov_m.group(2).lower()
                tid = _PRISMA_PROVIDER_TO_TECH_ID.get(provider_raw)
                if not tid:
                    continue
                abs_pos = ds_m.start(1) + prov_m.start()
                ln = cleaned_prisma.count("\n", 0, abs_pos) + 1
                obs = obs_map[tid]
                obs.stages.add("configuration_only")
                obs.add(
                    obs.config_evidence,
                    EvidenceItem(
                        source=format_evidence_source(f.relative_path, ln),
                        file_path=f.relative_path,
                        line_start=ln,
                        line_end=ln,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.92,
                        collector="database_detector",
                        details={
                            "technology": tid,
                            "stage": "configuration_only",
                            "detection_method": "prisma_datasource",
                            "provider": provider_raw,
                        },
                    ),
                    2,
                    f"prisma_ds:{f.relative_path}:{ln}",
                )

        if ext == ".py":
            if not _analyze_python_db_file(f, obs_map):
                py_parse_errors += 1
                if len(err_files) < 20:
                    err_files.append(f.relative_path)
        elif ext in _JS_TS_EXTS:
            _analyze_jsts_db_file(f, obs_map)

        # Safe URL-scheme clues on comment-filtered code (never store raw URL or credentials!).
        is_env_template = name.endswith((".example", ".sample", ".template"))
        if ext in _URL_CLUE_EXTS or is_env_template:
            if is_env_template:
                matchable = filter_env_template_lines(f.content.splitlines())
            else:
                _raw_lines, matchable = _matchable_lines(f)
            filtered_text = "\n".join(matchable)
            for spec in _DB_SPECS:
                if not spec.url_patterns:
                    continue
                for pat in spec.url_patterns:
                    m = pat.search(filtered_text)
                    if m:
                        ln = filtered_text.count("\n", 0, m.start()) + 1
                        obs = obs_map[spec.tech_id]
                        obs.stages.add("configuration_only")
                        obs.add(
                            obs.config_evidence,
                            EvidenceItem(
                                source=format_evidence_source(f.relative_path, ln),
                                file_path=f.relative_path,
                                line_start=ln,
                                line_end=ln,
                                snippet=None,
                                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                                confidence=0.85,
                                collector="database_detector",
                                details={"technology": spec.tech_id, "stage": "configuration_only", "detection_method": "url_scheme_pattern"},
                            ),
                            2,
                            f"url:{f.relative_path}:{ln}",
                        )
                        break

    for dep in deps:
        norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        raw_l = dep.name.strip().lower()
        for spec in _DB_SPECS:
            matched = (
                (dep.ecosystem in {"python", "unknown"} and (norm in spec.py_deps or raw_l in spec.py_deps))
                or (dep.ecosystem in {"npm", "unknown"} and (norm in spec.npm_deps or raw_l in spec.npm_deps))
            )
            if not matched:
                continue
            obs = obs_map[spec.tech_id]
            obs.stages.add("manifest_declaration")
            dep_ln: int | None = normalize_line_number(dep.line_number)
            clean_version = sanitize_version(dep.version)
            obs.manifest_versions.append(clean_version)
            dep_details: dict[str, object] = {
                "technology": spec.tech_id,
                "stage": "manifest_declaration",
                "detection_method": "manifest_dependency",
                "ecosystem": dep.ecosystem,
                "normalized_name": norm,
            }
            if clean_version is not None:
                dep_details["version"] = clean_version
            obs.add(
                obs.config_evidence,
                EvidenceItem(
                    source=format_evidence_source(dep.manifest_file, dep_ln),
                    file_path=dep.manifest_file,
                    line_start=dep_ln,
                    line_end=dep_ln,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.9,
                    collector="database_detector",
                    details=dep_details,
                ),
                3,
                f"manifest:{dep.manifest_file}:{norm}:{dep_ln}",
            )

    matches: list[TechnologyMatch] = []
    for obs in obs_map.values():
        if not (obs.active_evidence or obs.import_evidence or obs.config_evidence):
            continue
        if obs.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = obs.active_evidence[:6] + obs.import_evidence[:2] + obs.config_evidence[:2]
            note = f"Confirmed {obs.spec.name} usage in source; connectivity is not runtime verified."
        elif obs.import_evidence:
            status = EvidenceStatus.INFERRED
            ev = obs.import_evidence[:3] + obs.config_evidence[:2]
            note = f"{obs.spec.name} imported in source without confirmed client/connection construction."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = obs.config_evidence[:3]
            note = f"{obs.spec.name} present in manifest or configuration only; no active source usage confirmed."

        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    "technology": obs.spec.tech_id,
                    "stages": sorted(obs.stages),
                    "init_count": obs.init_count,
                    "query_count": obs.query_count,
                    "source_files": sorted(obs.source_files)[:30],
                    "runtime_verified": False,
                }
            }
        )
        matches.append(
            TechnologyMatch(
                name=obs.spec.name,
                category=obs.spec.category,
                version=pick_manifest_version(obs.manifest_versions),
                status=status,
                evidence=ev,
                notes=note,
            )
        )
    return matches, py_parse_errors, err_files
