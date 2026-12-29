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

from intelligence.detectors.pattern_matcher import _filter_non_python_lines, _matchable_lines
from intelligence.discovery.agents.scope import dotted_name
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_JS_TS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})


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
        npm_deps=("pg", "postgres"),
        py_modules=("psycopg", "psycopg2", "asyncpg"),
        npm_packages=("pg", "postgres"),
        url_patterns=(re.compile(r"\bpostgres(?:ql)?(?:\+[a-z0-9_]+)?://", re.IGNORECASE),),
        init_symbols=frozenset({"connect", "create_pool", "Pool", "Client", "ConnectionPool", "AsyncConnectionPool"}),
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
        init_symbols=frozenset({"create_engine", "create_async_engine", "sessionmaker", "async_sessionmaker", "DeclarativeBase", "declarative_base", "Session"}),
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
    source_files: set[str] = field(default_factory=set)
    seen_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)

    def add(self, bucket: list[EvidenceItem], ev: EvidenceItem, limit: int, kind: str) -> None:
        key = (ev.file_path, ev.line_start, kind)
        if key in self.seen_keys or len(bucket) >= limit:
            return
        self.seen_keys.add(key)
        bucket.append(ev)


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
        if stage == "client_or_connection_init":
            obs.init_count += 1
        elif stage == "query_or_operation_usage":
            obs.query_count += 1
        obs.source_files.add(file.relative_path)
        obs.add(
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

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                bname = dotted_name(base)
                if not bname:
                    continue
                if bname in sym_aliases:
                    for tid, sym in sym_aliases[bname]:
                        if sym in obs_map[tid].spec.init_symbols:
                            _record_active(tid, normalize_line_number(node.lineno), "client_or_connection_init", sym)
                elif "." in bname:
                    head, tail = bname.rsplit(".", 1)
                    for tid in mod_aliases.get(head, []):
                        if tail in obs_map[tid].spec.init_symbols:
                            _record_active(tid, normalize_line_number(node.lineno), "client_or_connection_init", tail)
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            callee = dotted_name(node.value.func)
            if callee:
                hit_tid: str | None = None
                if callee in sym_aliases:
                    for tid, sym in sym_aliases[callee]:
                        if sym in obs_map[tid].spec.init_symbols:
                            hit_tid = tid
                            _record_active(tid, normalize_line_number(node.lineno), "client_or_connection_init", sym)
                elif "." in callee:
                    head, tail = callee.rsplit(".", 1)
                    for tid in mod_aliases.get(head, []):
                        if tail in obs_map[tid].spec.init_symbols:
                            hit_tid = tid
                            _record_active(tid, normalize_line_number(node.lineno), "client_or_connection_init", tail)
                    if hit_tid is None and "." in head:
                        mod_alias, cls_name = head.split(".", 1)
                        for tid in mod_aliases.get(mod_alias, []):
                            if cls_name in obs_map[tid].spec.init_symbols and tail in {"from_url", "connect"}:
                                hit_tid = tid
                                _record_active(tid, normalize_line_number(node.lineno), "client_or_connection_init", f"{cls_name}.{tail}")
                if hit_tid:
                    for t in node.targets:
                        tn = dotted_name(t)
                        if tn:
                            db_vars[tn] = hit_tid
        elif isinstance(node, ast.Call):
            _check_boto_dynamodb(node)
            callee = dotted_name(node.func)
            if not callee:
                continue
            ln = normalize_line_number(node.lineno)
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
                elif head in db_vars:
                    tid = db_vars[head]
                    if tail in obs_map[tid].spec.query_methods:
                        _record_active(tid, ln, "query_or_operation_usage", tail)
    return True


_JS_IMP_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQ_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)


def _analyze_jsts_db_file(file: ScannedFile, obs_map: dict[str, _DbObs]) -> None:
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTS or not isinstance(file.content, str):
        return
    norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
    code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))
    alias_to_tids: dict[str, list[str]] = {}

    def _register_pkg(pkg: str, ln: int, local_names: list[str]) -> None:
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
                for ln_name in local_names:
                    alias_to_tids.setdefault(ln_name, []).append(spec.tech_id)

    for m in _JS_IMP_RE.finditer(code):
        if m.group(1):
            continue
        clause, pkg = m.group(2), m.group(4)
        locals_found: list[str] = []
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            for item in named.group(1).split(","):
                item = item.strip()
                if not item or re.match(r"^type\s+", item):
                    continue
                locals_found.append(re.split(r"\s+as\s+", item, maxsplit=1)[-1].strip())
        else:
            d = re.sub(r"^\*\s+as\s+", "", clause).strip().split(",")[0].strip()
            if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", d):
                locals_found.append(d)
        _register_pkg(pkg, code.count("\n", 0, m.start()) + 1, locals_found)

    for m in _JS_REQ_RE.finditer(code):
        lhs, pkg = m.group(1).strip(), m.group(3)
        locals_found = []
        if lhs.startswith("{") and lhs.endswith("}"):
            for raw in lhs[1:-1].split(","):
                locals_found.append(raw.split(":", 1)[-1].strip())
        else:
            locals_found.append(lhs)
        _register_pkg(pkg, code.count("\n", 0, m.start()) + 1, locals_found)

    if not alias_to_tids:
        return

    for alias, tids in alias_to_tids.items():
        for tid in set(tids):
            spec = obs_map[tid].spec
            # Check constructor / init call on verified alias or alias.<init_symbol>
            for sym in spec.init_symbols:
                pat = (
                    re.compile(rf"\b(?:new\s+)?{re.escape(alias)}\s*\(")
                    if alias == sym
                    else re.compile(rf"\b(?:new\s+)?{re.escape(alias)}\s*\.\s*{re.escape(sym)}\s*\(")
                )
                hit = pat.search(code)
                if hit:
                    obs = obs_map[tid]
                    obs.stages.add("client_or_connection_init")
                    obs.init_count += 1
                    obs.source_files.add(file.relative_path)
                    obs.add(
                        obs.active_evidence,
                        make_line_evidence(
                            file,
                            line_number=code.count("\n", 0, hit.start()) + 1,
                            snippet=None,
                            collector="database_detector",
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=0.92,
                            details={"technology": tid, "stage": "client_or_connection_init", "detection_method": "js_ts_call", "symbol": sym},
                        ),
                        6,
                        f"js_init:{sym}",
                    )
                    break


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

        if ext == ".py":
            if not _analyze_python_db_file(f, obs_map):
                py_parse_errors += 1
                if len(err_files) < 20:
                    err_files.append(f.relative_path)
        elif ext in _JS_TS_EXTS:
            _analyze_jsts_db_file(f, obs_map)

        # Safe URL-scheme clues on comment-filtered code (never store raw URL or credentials!).
        if ext in {".py", ".js", ".ts", ".mjs", ".cjs", ".sql", ".ini", ".yaml", ".yml", ".toml"} or name.endswith((".example", ".sample", ".template")):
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
                    details={"technology": spec.tech_id, "stage": "manifest_declaration", "detection_method": "manifest_dependency", "ecosystem": dep.ecosystem, "normalized_name": norm},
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
                status=status,
                evidence=ev,
                notes=note,
            )
        )
    return matches, py_parse_errors, err_files
