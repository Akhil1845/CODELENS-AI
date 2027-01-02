"""Comprehensive Phase C tests covering APIs, clients, specs, databases, ORMs,
schemas, authentication architecture, application relationships, privacy, and
full IntelligenceService integration.
"""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.architecture.relationships import build_architecture_relationships
from intelligence.discovery.apis import analyze_apis_with_diagnostics
from intelligence.discovery.auth import discover_auth_architecture
from intelligence.discovery.databases import analyze_databases_with_diagnostics
from intelligence.discovery.dependencies.usage_analyzer import (
    KNOWN_NPM_PHASE_C_MODULES,
    KNOWN_PACKAGE_TO_MODULES,
    UsageStatus,
    analyze_dependency_usage,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus
from shared.schemas import IntelligenceReport


def _src(path: str, content: str, *, ext: str | None = None, language: str | None = None) -> ScannedFile:
    suffix = ext if ext is not None else Path(path).suffix.lower()
    lang_map = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".mjs": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".sql": "sql",
        ".json": "json",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".graphql": "graphql",
        ".proto": "protobuf",
        ".prisma": "prisma",
    }
    cat_map = {
        ".json": "config",
        ".yaml": "config",
        ".yml": "config",
        ".graphql": "schema",
        ".proto": "schema",
        ".prisma": "schema",
    }
    return ScannedFile(
        relative_path=path,
        absolute_path=Path(path),
        extension=suffix,
        language=language or lang_map.get(suffix, "unknown"),
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        category=cat_map.get(suffix, "code"),
    )


def _dep(name: str, *, ecosystem: str = "python", manifest: str = "requirements.txt", line: int = 1) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=">=1.0",
        manifest_file=manifest,
        line_number=line,
        ecosystem=ecosystem,
        group="production",
    )


def test_python_api_frameworks_routes_nested_prefixes_and_false_positives() -> None:
    fastapi_src = _src(
        "api_fa.py",
        "from fastapi import FastAPI, APIRouter, Depends\n"
        "from pydantic import BaseModel\n"
        "class ItemIn(BaseModel): pass\n"
        "class ItemOut(BaseModel): pass\n"
        "def verify_jwt(): pass\n"
        "app = FastAPI()\n"
        "router = APIRouter(prefix='/items')\n"
        "app.include_router(router, prefix='/api/v1')\n"
        "@router.post('/create', response_model=ItemOut)\n"
        "async def create_item(payload: ItemIn, user=Depends(verify_jwt)):\n"
        "    return payload\n"
        "dyn_prefix = get_prefix()\n"
        "dyn_router = APIRouter(prefix=dyn_prefix)\n"
        "@dyn_router.get('/list')\n"
        "def list_dyn(): return []\n",
    )
    flask_src = _src(
        "api_fl.py",
        "from flask import Flask, Blueprint\n"
        "app = Flask(__name__)\n"
        "bp = Blueprint('users', __name__, url_prefix='/users')\n"
        "app.register_blueprint(bp, url_prefix='/v2')\n"
        "@bp.route('/profile', methods=['GET', 'POST'])\n"
        "def profile(): return {}\n",
    )
    django_drf_src = _src(
        "urls.py",
        "from django.urls import path\n"
        "from rest_framework.routers import DefaultRouter\n"
        "from rest_framework.decorators import api_view\n"
        "from rest_framework.viewsets import ModelViewSet\n"
        "class OrderViewSet(ModelViewSet): pass\n"
        "dr = DefaultRouter()\n"
        "dr.register('orders', OrderViewSet)\n"
        "@api_view(['GET'])\n"
        "def health(req): return {}\n"
        "urlpatterns = [path('api/v1/ping', health)]\n",
    )
    others_src = _src(
        "others.py",
        "from starlette.applications import Starlette\n"
        "from litestar import Controller, get\n"
        "from sanic import Sanic\n"
        "from aiohttp import web\n"
        "import falcon\n"
        "st = Starlette()\n"
        "class UserCtrl(Controller):\n"
        "    path = '/ctrl'\n"
        "    @get('/hello')\n"
        "    async def hello(self) -> str: return 'hi'\n"
        "sn = Sanic('app')\n"
        "@sn.get('/sn')\n"
        "async def sn_h(req): return None\n"
        "aio_app = web.Application()\n"
        "fa_app = falcon.App()\n"
        "fa_app.add_route('/falcon', object())\n",
    )
    noise_src = _src(
        "noise.py",
        "class CustomCache:\n"
        "    def get(self, path): return path\n"
        "    def post(self, path): return path\n"
        "cache = CustomCache()\n"
        "cache.get('/not-a-route')\n",
    )
    broken_src = _src("broken_api.py", "from fastapi import FastAPI\ndef bad(:\n")

    res = analyze_apis_with_diagnostics([fastapi_src, flask_src, django_drf_src, others_src, noise_src, broken_src], [])
    fw_names = {m.name for m in res.framework_matches}
    assert {
        "FastAPI",
        "Flask",
        "Django",
        "Django REST Framework",
        "Starlette",
        "Litestar",
        "Sanic",
        "aiohttp web",
        "Falcon",
    }.issubset(fw_names)
    assert res.diagnostics.python_parse_errors == 1

    routes_by_path = {(r.framework, r.http_method, r.path_template): r for r in res.routes}
    fa_post = routes_by_path[("fastapi", "POST", "/api/v1/items/create")]
    assert fa_post.api_version == "v1"
    assert "ItemIn" in fa_post.request_schema_refs
    assert "ItemOut" in fa_post.response_schema_refs
    assert "verify_jwt" in fa_post.auth_dependencies
    assert fa_post.is_dynamic is False

    fa_dyn = routes_by_path[("fastapi", "GET", "/list")]
    assert fa_dyn.is_dynamic is True
    assert fa_dyn.prefix_resolved is False

    assert ("flask", "GET", "/v2/users/profile") in routes_by_path
    assert ("flask", "POST", "/v2/users/profile") in routes_by_path
    assert ("django", "ANY", "/api/v1/ping") in routes_by_path
    assert ("drf", "VIEWSET", "orders") in routes_by_path
    assert ("litestar", "GET", "/ctrl/hello") in routes_by_path
    assert ("sanic", "GET", "/sn") in routes_by_path
    assert ("falcon", "ANY", "/falcon") in routes_by_path
    assert not any(r.path_template == "/not-a-route" for r in res.routes)


def test_jsts_api_frameworks_and_routes() -> None:
    express_src = _src(
        "srv.ts",
        "import express, { Router } from 'express';\n"
        "const app = express();\n"
        "const router = Router();\n"
        "app.use('/api/v1', router);\n"
        "router.get('/users', (req, res) => res.json([]));\n",
    )
    nest_src = _src(
        "users.controller.ts",
        "import { Controller, Get, Post } from '@nestjs/common';\n"
        "@Controller('users')\n"
        "export class UsersController {\n"
        "  @Get('profile')\n"
        "  getProfile() {}\n"
        "  @Post()\n"
        "  createUser() {}\n"
        "}\n",
    )
    fastify_src = _src(
        "fast.js",
        "const fastify = require('fastify');\n"
        "const app = fastify();\n"
        "app.get('/ping', async () => ({ ok: true }));\n",
    )
    koa_hono_src = _src(
        "edge.ts",
        "import Router from '@koa/router';\n"
        "import { Hono } from 'hono';\n"
        "const kr = new Router({ prefix: '/koa' });\n"
        "kr.get('/status', (ctx) => {});\n"
        "const h = new Hono();\n"
        "h.post('/edge', (c) => c.text('ok'));\n",
    )
    next_src = _src(
        "app/api/v2/items/route.ts",
        "export async function GET() { return new Response('ok'); }\n",
    )
    nuxt_src = _src(
        "server/api/health.get.ts",
        "export default () => ({ ok: true });\n",
    )

    res = analyze_apis_with_diagnostics([express_src, nest_src, fastify_src, koa_hono_src, next_src, nuxt_src], [])
    fw_names = {m.name for m in res.framework_matches}
    assert {"Express", "NestJS", "Fastify", "Koa", "Hono", "Next.js", "Nuxt"}.issubset(fw_names)
    keys = {(r.framework, r.http_method, r.path_template) for r in res.routes}
    assert ("express", "GET", "/api/v1/users") in keys
    assert ("nestjs", "GET", "/users/profile") in keys
    assert ("nestjs", "POST", "/users") in keys
    assert ("fastify", "GET", "/ping") in keys
    assert ("koa", "GET", "/koa/status") in keys
    assert ("hono", "POST", "/edge") in keys
    assert ("nextjs", "GET", "/api/v2/items") in keys
    assert ("nuxt", "GET", "/api/health") in keys


def test_outbound_api_clients_and_secret_redaction() -> None:
    query_sentinel = "QUERY_TOKEN_SECRET_888"
    url_user = "API_USER_SECRET_777"
    py_cli = _src(
        "clients.py",
        "import requests\n"
        "import httpx\n"
        "import aiohttp\n"
        "import grpc\n"
        "from gql import Client, gql\n"
        "def run(dyn_url):\n"
        f"    requests.get('https://{url_user}:pass@api.github.com/repos?token={query_sentinel}')\n"
        "    requests.post(dyn_url)\n"
        "    with httpx.Client() as c:\n"
        "        c.get('https://service.example.org/v1/data')\n"
        "    aiohttp.ClientSession()\n"
        "    grpc.insecure_channel('grpc.internal:50051')\n"
        "    gql('{ hello }')\n",
    )
    js_cli = _src(
        "cli.ts",
        "import axios from 'axios';\n"
        "import ky from 'ky';\n"
        "import { request } from 'graphql-request';\n"
        "import * as grpc from '@grpc/grpc-js';\n"
        f"fetch('https://cdn.example.net/a?key={query_sentinel}');\n"
        "axios.post('https://payments.example.com/charge');\n"
        "ky.get(dynamicTarget);\n"
        "request('https://gql.example.com/graphql', '{ me }');\n"
        "new grpc.Client();\n",
    )

    res = analyze_apis_with_diagnostics([py_cli, js_cli], [])
    by_name = {m.name: m for m in res.client_matches}
    assert by_name["Requests HTTP Client"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["HTTPX Client"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["aiohttp ClientSession"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["gRPC Client (Python)"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["GraphQL Client (Python)"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Fetch API Client"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Axios HTTP Client"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Ky HTTP Client"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["GraphQL Client (JS/TS)"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["gRPC Client (JS/TS)"].status == EvidenceStatus.SOURCE_CONFIRMED

    req_det = by_name["Requests HTTP Client"].evidence[0].details
    assert req_det["hosts"] == ["api.github.com"]
    assert req_det["dynamic_target_count"] == 1
    assert req_det["static_target_count"] == 1

    serialized = json.dumps([m.model_dump(mode="json") for m in res.client_matches])
    assert query_sentinel not in serialized
    assert url_user not in serialized


def test_api_specifications_and_malformed_diagnostics() -> None:
    oapi_json = _src(
        "openapi.json",
        json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "Orders API", "version": "1.2.0"},
                "servers": [{"url": "https://user:secret@orders.example.com/v1?api_key=XYZ"}],
                "paths": {"/orders": {"get": {}, "post": {}}, "/orders/{id}": {"delete": {}}},
            }
        ),
    )
    swagger_yaml = _src(
        "swagger.yaml",
        "swagger: '2.0'\n"
        "info:\n  title: Legacy API\n  version: '1.0'\n"
        "host: legacy.example.org\n"
        "paths:\n  /ping:\n    get:\n      responses:\n        '200': {}\n",
    )
    gql_sdl = _src(
        "schema.graphql",
        "enum Role { ADMIN USER }\n"
        "type User { id: ID! role: Role! }\n"
        "type Query { user(id: ID!): User users: [User!]! }\n"
        "type Mutation { createUser(name: String!): User }\n",
    )
    proto = _src(
        "service.proto",
        'syntax = "proto3";\npackage acme.v1;\nservice Greeter {\n  rpc SayHello (Req) returns (Res);\n  rpc Bye (Req) returns (Res);\n}\n',
    )
    bad_spec = _src("openapi_broken.yaml", "openapi: [INVALID_RAW_SENTINEL_999")
    bad_gql = _src("broken.graphql", "type Query { user: String")
    bad_proto = _src("broken.proto", "syntax = 'proto3'; service Broken { rpc X(A) returns (B);")

    res = analyze_apis_with_diagnostics([oapi_json, swagger_yaml, gql_sdl, proto, bad_spec, bad_gql, bad_proto], [])
    assert len(res.spec_matches) == 4
    assert res.diagnostics.api_spec_parse_errors == 3

    by_name = {m.name: m for m in res.spec_matches}
    o_det = by_name["OpenAPI 3.1.0 Specification"].evidence[0].details
    assert o_det["path_count"] == 2
    assert o_det["operation_count"] == 3
    assert o_det["server_hosts"] == ["orders.example.com"]
    assert by_name["GraphQL Schema Specification"].evidence[0].details["query_count"] == 2
    assert by_name["Protobuf API Specification"].evidence[0].details["rpc_count"] == 2

    serialized = json.dumps([m.model_dump(mode="json") for m in res.spec_matches])
    assert "INVALID_RAW_SENTINEL_999" not in serialized
    assert "secret@" not in serialized


def test_databases_orms_schemas_relationships_and_migrations() -> None:
    sql_src = _src(
        "db/migrations/001_init.sql",
        "CREATE TYPE user_role AS ENUM ('admin', 'member');\n"
        "CREATE TABLE users (id SERIAL PRIMARY KEY, email VARCHAR(255) UNIQUE);\n"
        "CREATE TABLE orders (id INT PRIMARY KEY, user_id INT REFERENCES users(id));\n"
        "CREATE INDEX idx_orders_user ON orders (user_id);\n",
    )
    sa_src = _src(
        "models.py",
        "import psycopg\n"
        "import redis\n"
        "from sqlalchemy import create_engine, Column, Integer, String, ForeignKey\n"
        "from sqlalchemy.orm import DeclarativeBase, relationship\n"
        "class Base(DeclarativeBase): pass\n"
        "class Customer(Base):\n"
        "    __tablename__ = 'customers'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    email = Column(String, unique=True, index=True)\n"
        "class Invoice(Base):\n"
        "    __tablename__ = 'invoices'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    customer_id = Column(Integer, ForeignKey('customers.id'))\n"
        "    customer = relationship('Customer')\n"
        "engine = create_engine('postgresql+psycopg://u:DB_PASS_SENTINEL@db.local/app')\n"
        "rc = redis.Redis.from_url('redis://:REDIS_PASS_SENTINEL@cache.local:6379/0')\n"
        "rc.get('k')\n",
    )
    prisma_src = _src(
        "prisma/schema.prisma",
        "enum Status { OPEN CLOSED }\n"
        "model Project {\n"
        "  id Int @id\n"
        "  slug String @unique\n"
        "  tasks Task[]\n"
        '  @@map("projects")\n'
        "}\n"
        "model Task {\n"
        "  id Int @id\n"
        "  projectId Int\n"
        "  project Project @relation(fields: [projectId], references: [id])\n"
        "  @@index([projectId])\n"
        "}\n",
    )
    bad_prisma = _src("bad.prisma", "model Broken { id Int @id")
    ts_orm_src = _src(
        "entities.ts",
        "import { Entity, PrimaryGeneratedColumn, Column, ManyToOne } from 'typeorm';\n"
        "import { pgTable, serial, integer } from 'drizzle-orm/pg-core';\n"
        "import mongoose from 'mongoose';\n"
        "@Entity('accounts')\n"
        "export class Account {\n"
        "  @PrimaryGeneratedColumn() id: number;\n"
        "  @ManyToOne(() => Owner) owner: Owner;\n"
        "}\n"
        "export const logs = pgTable('logs', {\n"
        "  id: serial('id').primaryKey(),\n"
        "  accountId: integer('account_id').references(() => accounts.id),\n"
        "});\n"
        "const itemSchema = new mongoose.Schema({ owner: { ref: 'User' } });\n",
    )
    deps = [
        _dep("qdrant-client"),  # manifest-only -> CONFIGURATION_CONFIRMED
        _dep("neo4j"),
    ]
    imp_only = _src("neo.py", "import neo4j\n")  # import-only -> INFERRED

    res = analyze_databases_with_diagnostics([sql_src, sa_src, prisma_src, bad_prisma, ts_orm_src, imp_only], deps)
    by_name = {m.name: m for m in res.matches}
    assert by_name["PostgreSQL"].status in {EvidenceStatus.INFERRED, EvidenceStatus.CONFIGURATION_CONFIRMED}
    assert by_name["Redis"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["SQLAlchemy"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Qdrant"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert by_name["Neo4j"].status == EvidenceStatus.INFERRED
    assert by_name["TypeORM"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Drizzle ORM"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Mongoose ODM"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert res.diagnostics.schema_parse_errors == 1

    ent_names = {e["name"] for e in res.schema.entities}
    assert {"users", "orders", "customers", "invoices", "projects", "Task", "accounts", "logs", "itemSchema"}.issubset(ent_names)
    assert len(res.schema.relationships) >= 6
    assert len(res.schema.indexes) >= 3
    assert {e["name"] for e in res.schema.enums} == {"user_role", "Status"}
    assert "db/migrations/001_init.sql" in res.schema.migrations

    serialized = json.dumps([m.model_dump(mode="json") for m in res.matches])
    assert "DB_PASS_SENTINEL" not in serialized
    assert "REDIS_PASS_SENTINEL" not in serialized


def test_auth_architecture_separation_and_route_linking() -> None:
    auth_py = _src(
        "auth.py",
        "import jwt\n"
        "from fastapi import FastAPI, Depends\n"
        "from fastapi.security import OAuth2PasswordBearer, HTTPBearer, APIKeyHeader, HTTPBasic\n"
        "from starlette.middleware.sessions import SessionMiddleware\n"
        "from rest_framework.permissions import IsAuthenticated\n"
        "app = FastAPI()\n"
        "oauth2 = OAuth2PasswordBearer(tokenUrl='/token')\n"
        "bearer = HTTPBearer()\n"
        "api_key = APIKeyHeader(name='X-API-Key')\n"
        "basic = HTTPBasic()\n"
        "app.add_middleware(SessionMiddleware, secret_key='JWT_SIGNING_SECRET_SENTINEL')\n"
        "def verify_jwt_role(): return jwt.decode('tok', 'JWT_SIGNING_SECRET_SENTINEL', algorithms=['HS256'])\n"
        "class MyView:\n"
        "    permission_classes = [IsAuthenticated]\n"
        "@app.get('/admin')\n"
        "def admin_panel(u=Depends(verify_jwt_role)): return {}\n",
    )
    auth_ts = _src(
        "guard.ts",
        "import { UseGuards, SetMetadata } from '@nestjs/common';\n"
        "import cookieParser from 'cookie-parser';\n"
        "cookieParser();\n"
        "@UseGuards(AuthGuard('jwt'))\n"
        "@Roles('admin')\n"
        "export class AdminController {}\n",
    )
    api_res = analyze_apis_with_diagnostics([auth_py], [])
    matches = discover_auth_architecture([auth_py, auth_ts], [], routes=api_res.routes)
    by_name = {m.name: m for m in matches}
    assert by_name["JWT Authentication"].category == "authentication"
    assert by_name["JWT Authentication"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert "GET /admin" in by_name["JWT Authentication"].evidence[0].details["protected_routes"]
    assert by_name["OAuth 2.0"].category == "authentication"
    assert by_name["Session Authentication"].category == "authentication"
    assert by_name["Cookie-Based Authentication"].category == "authentication"
    assert by_name["API Key Authentication"].category == "authentication"
    assert by_name["HTTP Basic Authentication"].category == "authentication"
    assert by_name["Bearer Token Authentication"].category == "authentication"
    assert by_name["Authentication Middleware & Guards"].category == "authentication"
    assert by_name["RBAC & Permission Authorization"].category == "authorization"
    assert by_name["RBAC & Permission Authorization"].evidence[0].details["security_verified"] is False
    assert "JWT_SIGNING_SECRET_SENTINEL" not in json.dumps([m.model_dump(mode="json") for m in matches])


def test_architecture_relationships_flow_and_unresolved_dynamic() -> None:
    route_f = _src(
        "routes.py",
        "from fastapi import FastAPI, Depends\n"
        "from services import UserService\n"
        "def require_jwt(): pass\n"
        "app = FastAPI()\n"
        "@app.get('/users')\n"
        "def list_users(u=Depends(require_jwt)):\n"
        "    return UserService().get_users()\n",
    )
    svc_f = _src(
        "services.py",
        "import httpx\n"
        "from repos import UserRepository\n"
        "class UserService:\n"
        "    def get_users(self):\n"
        "        httpx.get('https://ext.example.com/status')\n"
        "        getattr(self, 'hook')()\n"
        "        return UserRepository().fetch_all()\n",
    )
    repo_f = _src(
        "repos.py",
        "from models import UserModel\n"
        "class UserRepository:\n"
        "    def fetch_all(self):\n"
        "        return UserModel\n",
    )
    model_f = _src(
        "models.py",
        "from sqlalchemy import Column, Integer\n"
        "from sqlalchemy.orm import DeclarativeBase\n"
        "import psycopg\n"
        "class Base(DeclarativeBase): pass\n"
        "class UserModel(Base):\n"
        "    __tablename__ = 'users'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "conn = psycopg.connect()\n",
    )
    files = [route_f, svc_f, repo_f, model_f]
    api_res = analyze_apis_with_diagnostics(files, [])
    db_res = analyze_databases_with_diagnostics(files, [])
    graph = build_architecture_relationships(
        files=files,
        routes=api_res.routes,
        clients=api_res.clients,
        databases=db_res.matches,
        schema=db_res.schema,
    )
    assert graph.unresolved_count >= 1
    assert any(
        "handler:list_users" in flow
        and "service:UserService" in flow
        and "repository:UserRepository" in flow
        and "model:UserModel" in flow
        and "db:PostgreSQL" in flow
        for flow in graph.flows
    )
    assert any(e.relation == "protected_by" and e.verification == "direct" for e in graph.edges)
    assert any(e.relation == "calls_external_api" for e in graph.edges)


def test_phase_c_dependency_mappings() -> None:
    assert KNOWN_PACKAGE_TO_MODULES["djangorestframework"] == ("rest_framework",)
    assert KNOWN_PACKAGE_TO_MODULES["tortoise-orm"] == ("tortoise",)
    assert KNOWN_PACKAGE_TO_MODULES["qdrant-client"] == ("qdrant_client",)
    assert KNOWN_PACKAGE_TO_MODULES["opensearch-py"] == ("opensearchpy",)
    assert "drizzle-orm" in KNOWN_NPM_PHASE_C_MODULES
    assert "jsonwebtoken" in KNOWN_NPM_PHASE_C_MODULES

    py = _src("app.py", "from rest_framework import views\nimport qdrant_client\nv = views\n")
    deps = [
        _dep("djangorestframework"),
        _dep("qdrant-client"),
        _dep("prisma", ecosystem="npm", manifest="package.json"),
    ]
    report = analyze_dependency_usage([py], deps)
    by_name = {r.normalized_name: r for r in report.dependencies}
    assert by_name["djangorestframework"].status == UsageStatus.REFERENCED
    assert by_name["qdrant-client"].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_name["prisma"].status == UsageStatus.DECLARED


def test_full_phase_c_service_integration_round_trip_privacy_and_incomplete_spec(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text(
        "fastapi>=0.115\nsqlalchemy>=2.0\npsycopg>=3.2\nhttpx>=0.27\npyjwt>=2.9\nlanggraph>=0.2\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI, Depends\n"
        "from langgraph.graph import StateGraph\n"
        "import jwt\n"
        "import httpx\n"
        "from sqlalchemy import create_engine, Column, Integer\n"
        "from sqlalchemy.orm import DeclarativeBase\n"
        "class Base(DeclarativeBase): pass\n"
        "class Account(Base):\n"
        "    __tablename__ = 'accounts'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "engine = create_engine('postgresql+psycopg://u:DB_SECRET_999@db.local/app')\n"
        "def verify_jwt(): return jwt.decode('t', 'JWT_SECRET_888', algorithms=['HS256'])\n"
        "app = FastAPI()\n"
        "g = StateGraph(dict)\n"
        "@app.get('/api/v1/accounts')\n"
        "def list_accounts(user=Depends(verify_jwt)):\n"
        "    httpx.get('https://user:pass@partner.example.com/v1?api_key=HTTP_SECRET_777')\n"
        "    return Account\n",
        encoding="utf-8",
    )
    (tmp_path / "openapi.json").write_text("{broken json RAW_SPEC_SECRET_666", encoding="utf-8")

    report = IntelligenceService().analyze_project("proj_phase_c_full", tmp_path)
    # FastAPI appears once (deduplicated).
    fa_matches = [m for m in report.frameworks if m.name == "FastAPI"]
    assert len(fa_matches) == 1
    assert fa_matches[0].status == EvidenceStatus.SOURCE_CONFIRMED
    assert len(report.apis) == 1
    assert report.apis[0].name == "GET /API/V1/ACCOUNTS"
    assert any(m.name == "HTTPX Client" and m.category == "api_client" for m in report.frameworks)
    assert any(m.name == "JWT Authentication" and m.category == "authentication" for m in report.frameworks)
    assert any(m.name == "SQLAlchemy" and m.category == "orm" for m in report.databases)
    assert any(m.name == "Database Schema & Relationships" and m.category == "database_schema" for m in report.databases)
    assert any(m.name == "LangGraph Orchestrator" for m in report.agents)

    # Malformed OpenAPI triggers incomplete coverage UNKNOWN finding without dropping confirmed matches.
    cov_f = next(f for f in report.findings if f.id == "proj_phase_c_full:intel:analysis_coverage")
    assert cov_f.evidence_status == EvidenceStatus.UNKNOWN
    assert cov_f.metadata["api_spec_parse_errors"] == 1
    assert any(f.category == "architecture_relationship" for f in report.findings)

    raw_json = report.model_dump_json()
    round_tripped = IntelligenceReport.model_validate_json(raw_json)
    assert len(round_tripped.apis) == 1
    for sentinel in ("DB_SECRET_999", "JWT_SECRET_888", "HTTP_SECRET_777", "RAW_SPEC_SECRET_666"):
        assert sentinel not in raw_json


def test_phase_c_audit_regressions() -> None:
    # 1. Router mounted via include_router() AFTER route decorator still resolves prefix.
    after_mount = _src(
        "late_mount.py",
        "from fastapi import FastAPI, APIRouter\n"
        "app = FastAPI()\n"
        "r = APIRouter(prefix='/orders')\n"
        "@r.get('/all')\n"
        "def list_all(): return []\n"
        "app.include_router(r, prefix='/api/v3')\n",
    )
    api_late = analyze_apis_with_diagnostics([after_mount], [])
    assert any(
        rt.framework == "fastapi" and rt.path_template == "/api/v3/orders/all" and not rt.is_dynamic
        for rt in api_late.routes
    )

    # 2. Unrelated useQuery() must NOT trigger graphql_js when only GraphQLClient was imported.
    react_q = _src(
        "comp.ts",
        "import { GraphQLClient } from 'graphql-request';\n"
        "import { useQuery } from '@tanstack/react-query';\n"
        "useQuery({ queryKey: ['a'] });\n",
    )
    cli_res = analyze_apis_with_diagnostics([react_q], [])
    gql_m = next(m for m in cli_res.client_matches if m.name == "GraphQL Client (JS/TS)")
    assert gql_m.status == EvidenceStatus.INFERRED

    # 3. Comment mentioning postgresql:// must NOT create a PostgreSQL match.
    comment_only = _src("notes.py", "# Example: postgresql://u:p@host/db\nx = 1\n")
    db_comment = analyze_databases_with_diagnostics([comment_only], [])
    assert db_comment.matches == []

    # 4. Non-DRF class defining permission_classes & non-NestJS Roles() must NOT trigger RBAC.
    fake_auth_py = _src("cfg.py", "class CustomCfg:\n    permission_classes = ['read']\n")
    fake_auth_ts = _src("roles.ts", "Roles('admin');\n")
    assert discover_auth_architecture([fake_auth_py, fake_auth_ts], []) == []

    # 5. Unrelated dict.items() / obj.users() must NOT create fake model edges without import.
    sql_f = _src("schema.sql", "CREATE TABLE items (id INT PRIMARY KEY);\n")
    unrelated_f = _src(
        "svc.py",
        "class PlainService:\n"
        "    def run(self, d):\n"
        "        return list(d.items())\n",
    )
    db_r = analyze_databases_with_diagnostics([sql_f, unrelated_f], [])
    graph = build_architecture_relationships(
        files=[sql_f, unrelated_f],
        routes=[],
        clients=[],
        databases=db_r.matches,
        schema=db_r.schema,
    )
    assert not any(
        e.source == "service:PlainService" and e.target.startswith("model:")
        for e in graph.edges
    )

    # 6. Aliased SQLAlchemy 2.0 DeclarativeBase subclass is extracted accurately.
    sa_alias = _src(
        "sa_alias.py",
        "from sqlalchemy import Column, Integer\n"
        "from sqlalchemy.orm import DeclarativeBase as DB\n"
        "class AppBase(DB): pass\n"
        "class Widget(AppBase):\n"
        "    __tablename__ = 'widgets'\n"
        "    id = Column(Integer, primary_key=True)\n",
    )
    sa_res = analyze_databases_with_diagnostics([sa_alias], [])
    assert any(e["name"] == "widgets" and e["kind"] == "sqlalchemy_model" for e in sa_res.schema.entities)

