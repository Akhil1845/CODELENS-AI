"""Safe static database schema, entity, relationship, and migration extraction.

Supports:
    - SQL DDL (``CREATE TABLE``, ``ALTER TABLE``, ``CREATE INDEX``, ``CREATE TYPE ... AS ENUM``)
    - Python SQLAlchemy declarative & SQLModel models
    - Python Django ORM models
    - Prisma schemas (``.prisma``)
    - TypeORM entities (``@Entity``)
    - Drizzle ORM tables (``pgTable``, ``mysqlTable``, ``sqliteTable``)
    - Mongoose schemas (``new Schema(...)`` with ``ref:``)
    - Migration file discovery (Alembic, Django, Prisma, SQL)

Never fabricates relationships from naming similarity and never reads rows,
sample data, or credentials. Applies explicit bounds and truncation flags.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import dotted_name, safe_static_string
from intelligence.evidence.collector import normalize_line_number
from intelligence.repository.scanner import ScannedFile

MAX_ENTITIES = 60
MAX_FIELDS_PER_ENTITY = 40
MAX_RELATIONSHIPS = 80
MAX_INDEXES = 40
MAX_ENUMS = 30
MAX_MIGRATIONS = 40


@dataclass
class SchemaExtractionResult:
    """Bounded static schema & relationship summary."""

    entities: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    indexes: list[dict[str, Any]] = field(default_factory=list)
    enums: list[dict[str, Any]] = field(default_factory=list)
    migrations: list[str] = field(default_factory=list)
    schema_parse_errors: int = 0
    schema_error_files: list[str] = field(default_factory=list)
    entities_truncated: bool = False
    relationships_truncated: bool = False
    indexes_truncated: bool = False
    enums_truncated: bool = False
    migrations_truncated: bool = False
    dynamic_declarations: int = 0


def _add_bounded(bucket: list[Any], item: Any, limit: int) -> bool:
    if len(bucket) >= limit:
        return True
    bucket.append(item)
    return False


# --- SQL DDL ---
_SQL_CREATE_TABLE_RE = re.compile(
    r"""CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s*\(([\s\S]*?)\)\s*;""",
    re.IGNORECASE,
)
_SQL_ALTER_FK_RE = re.compile(
    r"""ALTER\s+TABLE\s+(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s+ADD\s+(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\s*\(\s*[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s*\)\s*REFERENCES\s+(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?""",
    re.IGNORECASE,
)
_SQL_CREATE_INDEX_RE = re.compile(
    r"""CREATE\s+(UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s+ON\s+[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s*\(([^)]+)\)""",
    re.IGNORECASE,
)
_SQL_ENUM_RE = re.compile(
    r"""CREATE\s+TYPE\s+(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s+AS\s+ENUM\s*\(([^)]+)\)""",
    re.IGNORECASE,
)
_SQL_FK_INLINE_RE = re.compile(
    r"""REFERENCES\s+(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?(?:\s*\(\s*[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s*\))?""",
    re.IGNORECASE,
)
_SQL_FK_CLAUSE_RE = re.compile(
    r"""FOREIGN\s+KEY\s*\(\s*[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?\s*\)\s*REFERENCES\s+(?:[`"']?[A-Za-z_][A-Za-z0-9_]*[`"']?\.)?[`"']?([A-Za-z_][A-Za-z0-9_]*)[`"']?""",
    re.IGNORECASE,
)


def _split_top_level_commas(body: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            seg = "".join(cur).strip()
            if seg:
                parts.append(seg)
            cur = []
            continue
        cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _extract_sql(file: ScannedFile, res: SchemaExtractionResult) -> None:
    cleaned = "\n".join(_filter_non_python_lines(".sql", file.content.splitlines()))
    for m in _SQL_CREATE_TABLE_RE.finditer(cleaned):
        table_name = m.group(1)
        body = m.group(2)
        ln = cleaned.count("\n", 0, m.start()) + 1
        fields: list[dict[str, Any]] = []
        pks: list[str] = []
        uniques: list[str] = []
        fields_truncated = False
        for seg in _split_top_level_commas(body):
            upper = seg.upper()
            fk_clause = _SQL_FK_CLAUSE_RE.search(seg)
            if fk_clause and (upper.startswith("CONSTRAINT") or upper.startswith("FOREIGN")):
                if _add_bounded(
                    res.relationships,
                    {
                        "source": table_name,
                        "source_field": fk_clause.group(1),
                        "target": fk_clause.group(2),
                        "kind": "foreign_key",
                        "origin": "sql_ddl",
                        "file_path": file.relative_path,
                    },
                    MAX_RELATIONSHIPS,
                ):
                    res.relationships_truncated = True
                continue
            if upper.startswith(("PRIMARY KEY", "UNIQUE", "CONSTRAINT", "CHECK")):
                if "PRIMARY KEY" in upper:
                    pk_m = re.search(r"PRIMARY\s+KEY\s*\(([^)]+)\)", seg, re.IGNORECASE)
                    if pk_m:
                        pks.extend(c.strip(" `\"'") for c in pk_m.group(1).split(","))
                if "UNIQUE" in upper:
                    uq_m = re.search(r"UNIQUE\s*\(([^)]+)\)", seg, re.IGNORECASE)
                    if uq_m:
                        uniques.extend(c.strip(" `\"'") for c in uq_m.group(1).split(","))
                continue
            tokens = seg.split()
            if len(tokens) >= 2:
                col_name = tokens[0].strip("`\"'")
                col_type = tokens[1].rstrip(",")
                is_pk = "PRIMARY KEY" in upper
                is_uq = "UNIQUE" in upper
                if is_pk:
                    pks.append(col_name)
                if is_uq:
                    uniques.append(col_name)
                if _add_bounded(
                    fields,
                    {"name": col_name, "type": col_type, "primary_key": is_pk, "unique": is_uq},
                    MAX_FIELDS_PER_ENTITY,
                ):
                    fields_truncated = True
                fk_in = _SQL_FK_INLINE_RE.search(seg)
                if fk_in:
                    if _add_bounded(
                        res.relationships,
                        {
                            "source": table_name,
                            "source_field": col_name,
                            "target": fk_in.group(1),
                            "target_field": fk_in.group(2),
                            "kind": "foreign_key",
                            "origin": "sql_ddl",
                            "file_path": file.relative_path,
                        },
                        MAX_RELATIONSHIPS,
                    ):
                        res.relationships_truncated = True
        if _add_bounded(
            res.entities,
            {
                "name": table_name,
                "kind": "sql_table",
                "file_path": file.relative_path,
                "line_start": ln,
                "fields": fields,
                "fields_truncated": fields_truncated,
                "primary_keys": sorted(set(pks)),
                "unique_constraints": sorted(set(uniques)),
            },
            MAX_ENTITIES,
        ):
            res.entities_truncated = True

    for m in _SQL_ALTER_FK_RE.finditer(cleaned):
        if _add_bounded(
            res.relationships,
            {
                "source": m.group(1),
                "source_field": m.group(2),
                "target": m.group(3),
                "kind": "foreign_key",
                "origin": "sql_alter_table",
                "file_path": file.relative_path,
            },
            MAX_RELATIONSHIPS,
        ):
            res.relationships_truncated = True

    for m in _SQL_CREATE_INDEX_RE.finditer(cleaned):
        if _add_bounded(
            res.indexes,
            {
                "name": m.group(2),
                "table": m.group(3),
                "unique": bool(m.group(1)),
                "columns": [c.strip(" `\"'") for c in m.group(4).split(",")][:10],
                "file_path": file.relative_path,
            },
            MAX_INDEXES,
        ):
            res.indexes_truncated = True

    for m in _SQL_ENUM_RE.finditer(cleaned):
        vals = re.findall(r"'([^']+)'", m.group(2))[:20]
        if _add_bounded(
            res.enums,
            {"name": m.group(1), "values": vals, "origin": "sql_ddl", "file_path": file.relative_path},
            MAX_ENUMS,
        ):
            res.enums_truncated = True


# --- Python SQLAlchemy / SQLModel / Django ---
def _extract_python_models(file: ScannedFile, res: SchemaExtractionResult) -> None:
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return

    orm_bases: set[str] = set()
    decl_base_aliases: set[str] = {"DeclarativeBase"}
    has_sa = False
    has_sqlmodel = False
    has_django = False

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.startswith("sqlalchemy"):
                has_sa = True
                for al in node.names:
                    if al.name == "DeclarativeBase":
                        bound_db = al.asname or al.name
                        orm_bases.add(bound_db)
                        decl_base_aliases.add(bound_db)
                    elif al.name == "Base":
                        orm_bases.add(al.asname or al.name)
            elif node.module.startswith("sqlmodel"):
                has_sqlmodel = True
                for al in node.names:
                    if al.name == "SQLModel":
                        orm_bases.add(al.asname or al.name)
            elif node.module.startswith("django.db"):
                has_django = True
        elif isinstance(node, ast.Import):
            for al in node.names:
                if al.name.startswith("sqlalchemy"):
                    has_sa = True
                elif al.name == "sqlmodel":
                    has_sqlmodel = True
                elif al.name.startswith("django.db"):
                    has_django = True

    if not (has_sa or has_sqlmodel or has_django):
        return

    # Capture local `Base = declarative_base()` and SQLAlchemy 2.0 `class Base(DeclarativeBase):`.
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            callee = dotted_name(node.value.func)
            if callee and callee.rsplit(".", 1)[-1] == "declarative_base":
                for t in node.targets:
                    tn = dotted_name(t)
                    if tn:
                        orm_bases.add(tn)
        elif isinstance(node, ast.ClassDef):
            if has_sa and any((dotted_name(b) or "").rsplit(".", 1)[-1] in decl_base_aliases for b in node.bases):
                orm_bases.add(node.name)

    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        base_names = [dotted_name(b) or "" for b in node.bases]
        is_sa_model = any(bn in orm_bases for bn in base_names) and (has_sa or has_sqlmodel)
        is_sqlmodel_table = (
            has_sqlmodel
            and any(bn.rsplit(".", 1)[-1] == "SQLModel" for bn in base_names)
            and any(kw.arg == "table" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in node.keywords)
        )
        is_django_model = has_django and any(bn.endswith("models.Model") or bn == "Model" for bn in base_names)
        if not (is_sa_model or is_sqlmodel_table or is_django_model):
            continue

        table_name = node.name.lower()
        kind = "django_model" if is_django_model else ("sqlmodel_table" if is_sqlmodel_table else "sqlalchemy_model")
        fields: list[dict[str, Any]] = []
        pks: list[str] = []
        uniques: list[str] = []
        fields_truncated = False

        for stmt in node.body:
            if isinstance(stmt, ast.Assign) and any(dotted_name(t) == "__tablename__" for t in stmt.targets):
                tn = safe_static_string(stmt.value, max_length=80)
                if tn:
                    table_name = tn
                else:
                    res.dynamic_declarations += 1
            elif isinstance(stmt, ast.ClassDef) and stmt.name == "Meta":
                for m_stmt in stmt.body:
                    if isinstance(m_stmt, ast.Assign) and any(dotted_name(t) == "db_table" for t in m_stmt.targets):
                        dt = safe_static_string(m_stmt.value, max_length=80)
                        if dt:
                            table_name = dt
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                fname = (
                    dotted_name(stmt.target)
                    if isinstance(stmt, ast.AnnAssign)
                    else (dotted_name(stmt.targets[0]) if stmt.targets else None)
                )
                val = stmt.value
                if not fname or fname.startswith("__"):
                    continue
                if val is None or not isinstance(val, ast.Call):
                    if isinstance(stmt, ast.AnnAssign):
                        ann_type = dotted_name(stmt.annotation) if stmt.annotation else None
                        if _add_bounded(fields, {"name": fname, "type": ann_type, "primary_key": False, "unique": False}, MAX_FIELDS_PER_ENTITY):
                            fields_truncated = True
                    continue
                callee = dotted_name(val.func) or ""
                tail = callee.rsplit(".", 1)[-1]
                kw_map = {kw.arg: kw.value for kw in val.keywords if kw.arg}
                pk_node = kw_map.get("primary_key")
                uq_node = kw_map.get("unique")
                idx_node = kw_map.get("index")
                is_pk = isinstance(pk_node, ast.Constant) and pk_node.value is True
                is_uq = isinstance(uq_node, ast.Constant) and uq_node.value is True
                is_idx = isinstance(idx_node, ast.Constant) and idx_node.value is True
                if is_pk:
                    pks.append(fname)
                if is_uq:
                    uniques.append(fname)
                if is_idx:
                    if _add_bounded(res.indexes, {"name": f"idx_{table_name}_{fname}", "table": table_name, "unique": is_uq, "columns": [fname], "file_path": file.relative_path}, MAX_INDEXES):
                        res.indexes_truncated = True

                # ForeignKey / relationship detection
                if tail == "relationship" and val.args:
                    target = safe_static_string(val.args[0], max_length=80)
                    if target:
                        if _add_bounded(res.relationships, {"source": node.name, "source_field": fname, "target": target, "kind": "orm_relationship", "origin": kind, "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                            res.relationships_truncated = True
                    continue
                if tail in {"ForeignKey", "OneToOneField", "ManyToManyField"} and val.args:
                    target = safe_static_string(val.args[0], max_length=80) or dotted_name(val.args[0])
                    if target:
                        rel_kind = "many_to_many" if tail == "ManyToManyField" else ("one_to_one" if tail == "OneToOneField" else "foreign_key")
                        if _add_bounded(res.relationships, {"source": table_name, "source_field": fname, "target": target, "kind": rel_kind, "origin": kind, "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                            res.relationships_truncated = True
                for inner in ast.walk(val):
                    if isinstance(inner, ast.Call):
                        ic = dotted_name(inner.func) or ""
                        if ic.rsplit(".", 1)[-1] == "ForeignKey" and inner.args:
                            fk_t = safe_static_string(inner.args[0], max_length=80)
                            if fk_t:
                                if _add_bounded(res.relationships, {"source": table_name, "source_field": fname, "target": fk_t.split(".", 1)[0], "target_field": fk_t.split(".", 1)[1] if "." in fk_t else None, "kind": "foreign_key", "origin": kind, "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                                    res.relationships_truncated = True
                if "foreign_key" in kw_map:
                    fk_t = safe_static_string(kw_map["foreign_key"], max_length=80)
                    if fk_t:
                        if _add_bounded(res.relationships, {"source": table_name, "source_field": fname, "target": fk_t.split(".", 1)[0], "kind": "foreign_key", "origin": kind, "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                            res.relationships_truncated = True

                field_type: str | None = tail
                if tail in {"Column", "mapped_column"} and val.args:
                    first_t = dotted_name(val.args[0])
                    if first_t:
                        field_type = first_t
                elif tail == "Field" and isinstance(stmt, ast.AnnAssign) and stmt.annotation is not None:
                    field_type = dotted_name(stmt.annotation) or tail
                if _add_bounded(fields, {"name": fname, "type": field_type, "primary_key": is_pk, "unique": is_uq}, MAX_FIELDS_PER_ENTITY):
                    fields_truncated = True

        if _add_bounded(
            res.entities,
            {
                "name": table_name,
                "class_name": node.name,
                "kind": kind,
                "file_path": file.relative_path,
                "line_start": normalize_line_number(node.lineno),
                "fields": fields,
                "fields_truncated": fields_truncated,
                "primary_keys": sorted(set(pks)),
                "unique_constraints": sorted(set(uniques)),
            },
            MAX_ENTITIES,
        ):
            res.entities_truncated = True


# --- Prisma (.prisma) ---
_PRISMA_MODEL_RE = re.compile(r"\bmodel\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{([^}]*)\}", re.DOTALL)
_PRISMA_ENUM_RE = re.compile(r"\benum\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{([^}]*)\}", re.DOTALL)
_PRISMA_REL_RE = re.compile(r"@relation\b")
_PRISMA_MAP_RE = re.compile(r"""@@map\s*\(\s*"([^"]+)"\s*\)""")
_PRISMA_IDX_RE = re.compile(r"""@@(index|unique)\s*\(\s*\[([^\]]+)\]""")


def _extract_prisma(file: ScannedFile, res: SchemaExtractionResult) -> None:
    text = file.content
    if text.count("{") != text.count("}"):
        res.schema_parse_errors += 1
        if len(res.schema_error_files) < 20:
            res.schema_error_files.append(file.relative_path)
        return
    cleaned = "\n".join(line.split("//", 1)[0] for line in text.splitlines())
    for m in _PRISMA_MODEL_RE.finditer(cleaned):
        model_name, body = m.group(1), m.group(2)
        ln = cleaned.count("\n", 0, m.start()) + 1
        map_m = _PRISMA_MAP_RE.search(body)
        table_name = map_m.group(1) if map_m else model_name
        fields: list[dict[str, Any]] = []
        pks: list[str] = []
        uniques: list[str] = []
        fields_truncated = False
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("@@"):
                im = _PRISMA_IDX_RE.search(line)
                if im:
                    cols = [c.strip() for c in im.group(2).split(",")][:10]
                    if im.group(1) == "unique":
                        uniques.extend(cols)
                    if _add_bounded(res.indexes, {"name": f"prisma_{im.group(1)}_{table_name}", "table": table_name, "unique": im.group(1) == "unique", "columns": cols, "file_path": file.relative_path}, MAX_INDEXES):
                        res.indexes_truncated = True
                continue
            toks = line.split()
            if len(toks) < 2:
                continue
            fname, ftype = toks[0], toks[1].rstrip("?[]")
            is_pk = "@id" in line
            is_uq = "@unique" in line
            if is_pk:
                pks.append(fname)
            if is_uq:
                uniques.append(fname)
            if _add_bounded(fields, {"name": fname, "type": ftype, "primary_key": is_pk, "unique": is_uq}, MAX_FIELDS_PER_ENTITY):
                fields_truncated = True
            if _PRISMA_REL_RE.search(line):
                if _add_bounded(res.relationships, {"source": model_name, "source_field": fname, "target": ftype, "kind": "prisma_relation", "origin": "prisma_schema", "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                    res.relationships_truncated = True
        if _add_bounded(
            res.entities,
            {
                "name": table_name,
                "class_name": model_name,
                "kind": "prisma_model",
                "file_path": file.relative_path,
                "line_start": ln,
                "fields": fields,
                "fields_truncated": fields_truncated,
                "primary_keys": sorted(set(pks)),
                "unique_constraints": sorted(set(uniques)),
            },
            MAX_ENTITIES,
        ):
            res.entities_truncated = True

    for m in _PRISMA_ENUM_RE.finditer(cleaned):
        vals = [ln.strip() for ln in m.group(2).splitlines() if ln.strip()][:20]
        if _add_bounded(res.enums, {"name": m.group(1), "values": vals, "origin": "prisma_schema", "file_path": file.relative_path}, MAX_ENUMS):
            res.enums_truncated = True


# --- TypeORM / Drizzle / Mongoose (JS/TS lightweight static) ---
_TYPEORM_ENTITY_RE = re.compile(r"""@Entity\s*\(\s*(?:(['"])([^'"]+)\1)?\s*\)\s*(?:export\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\{([^}]*)\}""", re.DOTALL)
_TYPEORM_COL_RE = re.compile(r"""@(PrimaryGeneratedColumn|PrimaryColumn|Column)\s*\([^)]*\)\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*[!?]?\s*:\s*([A-Za-z0-9_<>|]+)""")
_TYPEORM_REL_RE = re.compile(r"""@(ManyToOne|OneToMany|OneToOne|ManyToMany)\s*\(\s*\(\s*\)\s*=>\s*([A-Za-z_$][A-Za-z0-9_$]*)""")
_DRIZZLE_TABLE_RE = re.compile(r"""\b(?:pgTable|mysqlTable|sqliteTable)\s*\(\s*(['"])([^'"]+)\1\s*,\s*\{([^}]*)\}""", re.DOTALL)
_DRIZZLE_REF_RE = re.compile(r"""\.references\s*\(\s*\(\s*\)\s*=>\s*([A-Za-z_$][A-Za-z0-9_$]*)\.([A-Za-z_$][A-Za-z0-9_$]*)""")
_MONGOOSE_SCHEMA_RE = re.compile(r"""\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*new\s+(?:mongoose\.)?Schema\s*\(\s*\{([\s\S]*?)\}\s*(?:,|\))""")
_MONGOOSE_REF_RE = re.compile(r"""\bref\s*:\s*(['"])([^'"]+)\1""")


def _extract_jsts_schemas(file: ScannedFile, res: SchemaExtractionResult) -> None:
    ext = file.extension.lower()
    if ext not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}:
        return
    norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
    code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))

    if "typeorm" in code or "@Entity" in code:
        for m in _TYPEORM_ENTITY_RE.finditer(code):
            table_name = m.group(2) or m.group(3)
            cls_name = m.group(3)
            body = m.group(4)
            fields: list[dict[str, Any]] = []
            pks: list[str] = []
            for cm in _TYPEORM_COL_RE.finditer(body):
                is_pk = cm.group(1) in {"PrimaryGeneratedColumn", "PrimaryColumn"}
                if is_pk:
                    pks.append(cm.group(2))
                _add_bounded(fields, {"name": cm.group(2), "type": cm.group(3), "primary_key": is_pk, "unique": False}, MAX_FIELDS_PER_ENTITY)
            for rm in _TYPEORM_REL_RE.finditer(body):
                if _add_bounded(res.relationships, {"source": cls_name, "target": rm.group(2), "kind": rm.group(1).lower(), "origin": "typeorm", "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                    res.relationships_truncated = True
            if _add_bounded(res.entities, {"name": table_name, "class_name": cls_name, "kind": "typeorm_entity", "file_path": file.relative_path, "line_start": code.count("\n", 0, m.start()) + 1, "fields": fields, "primary_keys": sorted(set(pks))}, MAX_ENTITIES):
                res.entities_truncated = True

    if "drizzle-orm" in code or "pgTable" in code or "mysqlTable" in code or "sqliteTable" in code:
        for m in _DRIZZLE_TABLE_RE.finditer(code):
            table_name, body = m.group(2), m.group(3)
            fields = []
            pks = []
            for line in body.splitlines():
                fm = re.match(r"\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*:\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", line)
                if fm:
                    is_pk = "primaryKey(" in line
                    is_uq = "unique(" in line
                    if is_pk:
                        pks.append(fm.group(1))
                    _add_bounded(fields, {"name": fm.group(1), "type": fm.group(2), "primary_key": is_pk, "unique": is_uq}, MAX_FIELDS_PER_ENTITY)
                    ref_m = _DRIZZLE_REF_RE.search(line)
                    if ref_m:
                        if _add_bounded(res.relationships, {"source": table_name, "source_field": fm.group(1), "target": ref_m.group(1), "target_field": ref_m.group(2), "kind": "foreign_key", "origin": "drizzle", "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                            res.relationships_truncated = True
            if _add_bounded(res.entities, {"name": table_name, "kind": "drizzle_table", "file_path": file.relative_path, "line_start": code.count("\n", 0, m.start()) + 1, "fields": fields, "primary_keys": sorted(set(pks))}, MAX_ENTITIES):
                res.entities_truncated = True

    if "mongoose" in code:
        for m in _MONGOOSE_SCHEMA_RE.finditer(code):
            schema_var, body = m.group(1), m.group(2)
            for ref_m in _MONGOOSE_REF_RE.finditer(body):
                if _add_bounded(res.relationships, {"source": schema_var, "target": ref_m.group(2), "kind": "mongoose_ref", "origin": "mongoose", "file_path": file.relative_path}, MAX_RELATIONSHIPS):
                    res.relationships_truncated = True
            if _add_bounded(res.entities, {"name": schema_var, "kind": "mongoose_schema", "file_path": file.relative_path, "line_start": code.count("\n", 0, m.start()) + 1, "fields": []}, MAX_ENTITIES):
                res.entities_truncated = True


def extract_database_schemas(files: list[ScannedFile]) -> SchemaExtractionResult:
    """Extract bounded static schema, relationship, index, enum, and migration facts."""
    res = SchemaExtractionResult()
    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        rel_l = f.relative_path.replace("\\", "/").lower()
        ext = f.extension.lower()
        if "/migrations/" in f"/{rel_l}" or "/alembic/versions/" in f"/{rel_l}":
            if _add_bounded(res.migrations, f.relative_path, MAX_MIGRATIONS):
                res.migrations_truncated = True
        if ext == ".sql":
            _extract_sql(f, res)
        elif ext == ".py":
            _extract_python_models(f, res)
        elif ext == ".prisma":
            _extract_prisma(f, res)
        elif ext in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}:
            _extract_jsts_schemas(f, res)
    return res
