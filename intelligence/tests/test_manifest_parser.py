"""Focused unit tests for the static multi-ecosystem dependency manifest parser."""

from __future__ import annotations

from pathlib import Path

from intelligence.repository.scanner import ScannedFile
from intelligence.scanners import (
    DeclaredDependency,
    normalize_package_name,
    parse_declared_dependencies,
    parse_manifests,
    to_dependency_matches,
)
from shared.enums import EvidenceStatus


def _make_file(rel_path: str, content: str, *, language: str = "text") -> ScannedFile:
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path("/virtual") / rel_path,
        extension=Path(rel_path).suffix.lower(),
        language=language,
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
    )


def test_requirements_extras_markers_comments_continuations_and_malformed() -> None:
    content = (
        "# Core dependencies\n"
        "\n"
        "psycopg[binary]>=3.2.0\n"
        "uvicorn[standard, http2]>=0.32.0  # ASGI server\n"
        'passlib[bcrypt]>=1.7.4; python_version >= "3.12"\n'
        "requests>=2.31.0,\\\n"
        "  <3.0.0\n"
        "click==8.1.7 --hash=sha256:abcdef0123456789\n"
        "-r requirements-base.txt\n"
        "--extra-index-url https://pypi.example.com/simple\n"
        "bad===\n"
        "psycopg[unclosed>=1.0\n"
        ">=1.0.0\n"
    )
    res = parse_manifests([_make_file("backend/requirements.txt", content)])
    by_name = {d.name: d for d in res.dependencies}

    assert by_name["psycopg"].version == ">=3.2.0"
    assert by_name["psycopg"].extras == ("binary",)
    assert by_name["psycopg"].line_number == 3
    assert by_name["psycopg"].ecosystem == "python"
    assert by_name["psycopg"].group == "production"

    assert by_name["uvicorn"].extras == ("standard", "http2")
    assert by_name["uvicorn"].version == ">=0.32.0"
    assert by_name["uvicorn"].line_number == 4

    assert by_name["passlib"].extras == ("bcrypt",)
    assert by_name["passlib"].markers == 'python_version >= "3.12"'
    assert by_name["passlib"].line_number == 5

    assert by_name["requests"].version == ">=2.31.0, <3.0.0"
    assert by_name["requests"].line_number == 6

    assert by_name["click"].version == "==8.1.7"
    assert by_name["click"].line_number == 8

    # Three malformed entries should emit non-fatal warnings without dropping valid deps
    warning_lines = [w.line_number for w in res.warnings]
    assert res.manifests_parsed == ["backend/requirements.txt"]
    assert 11 in warning_lines
    assert 12 in warning_lines
    assert 13 in warning_lines


def test_requirements_dev_group_and_vcs_credential_redaction() -> None:
    content = (
        "pytest>=8.3.0\n"
        "-e git+https://builduser:faketokenvalue999@github.com/org/private-lib.git#egg=private_lib\n"
    )
    res = parse_manifests([_make_file("requirements-dev.txt", content)])
    by_name = {d.name: d for d in res.dependencies}
    assert by_name["pytest"].group == "development"
    assert by_name["private_lib"].is_dynamic is True
    assert by_name["private_lib"].group == "development"
    assert "faketokenvalue999" not in (by_name["private_lib"].version or "")
    assert "faketokenvalue999" not in by_name["private_lib"].raw_declaration
    assert "[REDACTED]" in by_name["private_lib"].raw_declaration


def test_package_json_groups_and_accurate_line_numbers() -> None:
    content = (
        "{\n"
        '  "name": "codelens-web",\n'
        '  "dependencies": {\n'
        '    "react": "^18.3.1",\n'
        '    "@scope/local-ui": "workspace:*"\n'
        "  },\n"
        '  "devDependencies": {\n'
        '    "vitest": "^2.1.5"\n'
        "  },\n"
        '  "optionalDependencies": {\n'
        '    "fsevents": "^2.3.3"\n'
        "  },\n"
        '  "peerDependencies": {\n'
        '    "react-dom": "^18.3.1"\n'
        "  }\n"
        "}\n"
    )
    res = parse_manifests([_make_file("frontend/package.json", content, language="json")])
    by_name = {d.name: d for d in res.dependencies}

    assert by_name["react"].group == "production"
    assert by_name["react"].line_number == 4
    assert by_name["react"].ecosystem == "npm"
    assert by_name["react"].is_dynamic is False

    assert by_name["@scope/local-ui"].is_dynamic is True
    assert by_name["@scope/local-ui"].line_number == 5

    assert by_name["vitest"].group == "development"
    assert by_name["vitest"].line_number == 8

    assert by_name["fsevents"].group == "optional"
    assert by_name["fsevents"].line_number == 11

    assert by_name["react-dom"].group == "peer"
    assert by_name["react-dom"].line_number == 14


def test_pyproject_toml_pep621_optional_build_and_poetry_with_line_numbers() -> None:
    content = (
        "[build-system]\n"
        "requires = [\n"
        '    "setuptools>=69.0",\n'
        "]\n"
        "\n"
        "[project]\n"
        'name = "demo-app"\n'
        "dependencies = [\n"
        '    "psycopg[binary]>=3.2.0",\n'
        '    "fastapi>=0.115.0",\n'
        "]\n"
        "\n"
        "[project.optional-dependencies]\n"
        "dev = [\n"
        '    "pytest>=8.3.0",\n'
        "]\n"
        "\n"
        "[tool.poetry.dependencies]\n"
        'python = "^3.12"\n'
        'uvicorn = { extras = ["standard"], version = ">=0.32.0" }\n'
        'optional-sdk = { version = "^1.0", optional = true }\n'
        "\n"
        "[tool.poetry.group.dev.dependencies]\n"
        'ruff = "^0.8.0"\n'
        "\n"
        "[tool.poetry.group.docs.dependencies]\n"
        'mkdocs = "^1.6.0"\n'
        "\n"
        "[tool.poetry.group.analytics.dependencies]\n"
        'pandas = "^2.2.0"\n'
    )
    res = parse_manifests([_make_file("pyproject.toml", content, language="toml")])
    by_name = {d.name: d for d in res.dependencies}

    assert "python" not in by_name
    assert by_name["setuptools"].group == "build"
    assert by_name["setuptools"].line_number == 3

    assert by_name["psycopg"].group == "production"
    assert by_name["psycopg"].extras == ("binary",)
    assert by_name["psycopg"].line_number == 9

    assert by_name["fastapi"].group == "production"
    assert by_name["fastapi"].line_number == 10

    assert by_name["pytest"].group == "optional"
    assert by_name["pytest"].line_number == 15

    assert by_name["uvicorn"].group == "production"
    assert by_name["uvicorn"].extras == ("standard",)
    assert by_name["uvicorn"].version == ">=0.32.0"
    assert by_name["uvicorn"].line_number == 20

    assert by_name["optional-sdk"].group == "optional"
    assert by_name["optional-sdk"].line_number == 21

    assert by_name["ruff"].group == "development"
    assert by_name["ruff"].line_number == 24

    assert by_name["mkdocs"].group == "development"
    assert by_name["mkdocs"].line_number == 27

    assert by_name["pandas"].group == "optional"
    assert by_name["pandas"].line_number == 30


def test_pipfile_parsing_and_line_numbers() -> None:
    content = (
        "[packages]\n"
        'requests = ">=2.31.0"\n'
        'uvicorn = {extras = ["standard"], version = ">=0.32.0"}\n'
        "\n"
        "[dev-packages]\n"
        'pytest = "*"\n'
    )
    res = parse_manifests([_make_file("Pipfile", content, language="toml")])
    by_name = {d.name: d for d in res.dependencies}
    assert by_name["requests"].group == "production"
    assert by_name["requests"].line_number == 2
    assert by_name["uvicorn"].extras == ("standard",)
    assert by_name["pytest"].group == "development"
    assert by_name["pytest"].line_number == 6


def test_java_maven_pom_xml_and_gradle_parsing() -> None:
    pom = (
        '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
        "  <properties>\n"
        "    <spring.version>6.1.0</spring.version>\n"
        "  </properties>\n"
        "  <dependencies>\n"
        "    <dependency>\n"
        "      <groupId>org.springframework</groupId>\n"
        "      <artifactId>spring-core</artifactId>\n"
        "      <version>${spring.version}</version>\n"
        "    </dependency>\n"
        "    <dependency>\n"
        "      <groupId>junit</groupId>\n"
        "      <artifactId>junit</artifactId>\n"
        "      <version>4.13.2</version>\n"
        "      <scope>test</scope>\n"
        "    </dependency>\n"
        "    <dependency>\n"
        "      <groupId>com.example</groupId>\n"
        "      <artifactId>dyn-lib</artifactId>\n"
        "      <version>${missing.ver}</version>\n"
        "    </dependency>\n"
        "  </dependencies>\n"
        "  <build>\n"
        "    <plugins>\n"
        "      <plugin>\n"
        "        <artifactId>maven-compiler-plugin</artifactId>\n"
        "        <version>3.13.0</version>\n"
        "      </plugin>\n"
        "    </plugins>\n"
        "  </build>\n"
        "</project>\n"
    )
    gradle = (
        "dependencies {\n"
        '    implementation("org.slf4j:slf4j-api:2.0.12")\n'
        "    testImplementation 'org.junit.jupiter:junit-jupiter:5.11.0'\n"
        "    compileOnly group: 'org.projectlombok', name: 'lombok', version: '1.18.34'\n"
        '    annotationProcessor("org.mapstruct:mapstruct-processor:1.6.0")\n'
        '    implementation("com.example:dynamic:$extVersion")\n'
        "    implementation(libs.spring.boot.web)\n"
        '    implementation(project(":core"))\n'
        "}\n"
    )
    res = parse_manifests(
        [
            _make_file("pom.xml", pom, language="xml"),
            _make_file("build.gradle.kts", gradle, language="kotlin"),
        ]
    )
    maven_by_name = {d.name: d for d in res.dependencies if d.ecosystem == "maven"}
    assert maven_by_name["org.springframework:spring-core"].version == "6.1.0"
    assert maven_by_name["org.springframework:spring-core"].group == "production"
    assert maven_by_name["org.springframework:spring-core"].line_number == 6
    assert maven_by_name["junit:junit"].group == "development"
    assert maven_by_name["com.example:dyn-lib"].group == "unresolved"
    assert maven_by_name["com.example:dyn-lib"].is_dynamic is True
    assert maven_by_name["org.apache.maven.plugins:maven-compiler-plugin"].group == "build"

    gradle_by_name = {d.name: d for d in res.dependencies if d.ecosystem == "gradle"}
    assert gradle_by_name["org.slf4j:slf4j-api"].group == "production"
    assert gradle_by_name["org.slf4j:slf4j-api"].line_number == 2
    assert gradle_by_name["org.junit.jupiter:junit-jupiter"].group == "development"
    assert gradle_by_name["org.projectlombok:lombok"].group == "optional"
    assert gradle_by_name["org.mapstruct:mapstruct-processor"].group == "build"
    assert gradle_by_name["com.example:dynamic"].group == "unresolved"
    assert gradle_by_name["com.example:dynamic"].is_dynamic is True
    assert gradle_by_name["libs.spring.boot.web"].group == "unresolved"
    assert gradle_by_name["libs.spring.boot.web"].is_dynamic is True
    assert all("core" not in name for name in gradle_by_name)


def test_go_mod_cargo_toml_composer_json_and_gemfile() -> None:
    go_mod = (
        "module example.com/app\n"
        "\n"
        "go 1.22\n"
        "\n"
        "require (\n"
        "\tgithub.com/gin-gonic/gin v1.10.0\n"
        "\tgolang.org/x/sys v0.25.0 // indirect\n"
        ")\n"
        "\n"
        "require github.com/google/uuid v1.6.0\n"
    )
    cargo = (
        "[package]\n"
        'name = "demo"\n'
        "\n"
        "[dependencies]\n"
        'serde = "1.0.210"\n'
        'tokio = { version = "1.40", features = ["full"], optional = true }\n'
        "\n"
        "[dev-dependencies]\n"
        'criterion = "0.5"\n'
        "\n"
        "[build-dependencies]\n"
        'cc = "1.1"\n'
        "\n"
        "[target.'cfg(unix)'.dependencies]\n"
        'libc = "0.2"\n'
    )
    composer = (
        "{\n"
        '  "require": {\n'
        '    "php": "^8.2",\n'
        '    "ext-json": "*",\n'
        '    "symfony/console": "^7.1"\n'
        "  },\n"
        '  "require-dev": {\n'
        '    "phpunit/phpunit": "^11.0"\n'
        "  }\n"
        "}\n"
    )
    gemfile = (
        'source "https://rubygems.org"\n'
        'gem "rails", "~> 7.1"\n'
        "group :development, :test do\n"
        '  gem "rspec-rails", "~> 7.0"\n'
        "end\n"
        'gem "custom_lib", git: "https://github.com/org/custom_lib.git"\n'
    )
    res = parse_manifests(
        [
            _make_file("go.mod", go_mod, language="go_mod"),
            _make_file("Cargo.toml", cargo, language="toml"),
            _make_file("composer.json", composer, language="json"),
            _make_file("Gemfile", gemfile, language="ruby"),
        ]
    )
    by_eco_name = {(d.ecosystem, d.name): d for d in res.dependencies}

    assert by_eco_name[("go", "github.com/gin-gonic/gin")].line_number == 6
    assert by_eco_name[("go", "github.com/gin-gonic/gin")].detection_method == "go_mod_direct"
    assert by_eco_name[("go", "golang.org/x/sys")].detection_method == "go_mod_indirect"
    assert by_eco_name[("go", "github.com/google/uuid")].line_number == 10

    assert by_eco_name[("rust", "serde")].group == "production"
    assert by_eco_name[("rust", "serde")].line_number == 5
    assert by_eco_name[("rust", "tokio")].group == "optional"
    assert by_eco_name[("rust", "tokio")].extras == ("full",)
    assert by_eco_name[("rust", "criterion")].group == "development"
    assert by_eco_name[("rust", "cc")].group == "build"
    assert by_eco_name[("rust", "libc")].line_number == 15

    assert ("composer", "php") not in by_eco_name
    assert ("composer", "ext-json") not in by_eco_name
    assert by_eco_name[("composer", "symfony/console")].group == "production"
    assert by_eco_name[("composer", "symfony/console")].line_number == 5
    assert by_eco_name[("composer", "phpunit/phpunit")].group == "development"

    assert by_eco_name[("rubygems", "rails")].version == "~> 7.1"
    assert by_eco_name[("rubygems", "rails")].group == "production"
    assert by_eco_name[("rubygems", "rspec-rails")].group == "development"
    assert by_eco_name[("rubygems", "custom_lib")].is_dynamic is True


def test_missing_and_malformed_manifests_do_not_crash() -> None:
    empty_res = parse_manifests([_make_file("app.py", "print('hello')\n", language="python")])
    assert empty_res.dependencies == []
    assert empty_res.manifests_parsed == []
    assert empty_res.warnings == []

    bad_json = _make_file("package.json", "{ broken json", language="json")
    bad_toml = _make_file("pyproject.toml", "[project\nbad = ", language="toml")
    dtd_xml = _make_file(
        "pom.xml",
        '<!DOCTYPE foo [<!ENTITY xxe "boom">]><project>&xxe;</project>',
        language="xml",
    )
    bad_xml = _make_file("sub/pom.xml", "<project><dependencies></project>", language="xml")

    res = parse_manifests([bad_json, bad_toml, dtd_xml, bad_xml])
    assert res.dependencies == []
    assert set(res.manifests_skipped) == {
        "package.json",
        "pyproject.toml",
        "pom.xml",
        "sub/pom.xml",
    }
    codes = {w.manifest_file: w.code for w in res.warnings}
    assert codes["package.json"] == "malformed_manifest"
    assert codes["pyproject.toml"] == "malformed_manifest"
    assert codes["pom.xml"] == "unsafe_xml_dtd"
    assert codes["sub/pom.xml"] == "malformed_manifest"


def test_duplicate_dependencies_normalization_and_no_active_usage_claim() -> None:
    req = _make_file("requirements.txt", "Py_YAML>=6.0\npy-yaml==6.0.2\n")
    deps = parse_declared_dependencies([req])
    assert len(deps) == 2
    assert deps[0].normalized_name == "py-yaml"
    assert deps[1].normalized_name == "py-yaml"
    assert normalize_package_name("scikit_learn", "python") == "scikit-learn"
    assert normalize_package_name("my_crate", "rust") == "my-crate"
    assert normalize_package_name("@Scope/Pkg", "npm") == "@scope/pkg"
    assert normalize_package_name("github.com/Gin-Gonic/Gin", "go") == "github.com/Gin-Gonic/Gin"

    matches = to_dependency_matches(deps)
    assert len(matches) == 1
    match = matches[0]
    assert match.name == "Py_YAML"
    assert match.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert match.status != EvidenceStatus.SOURCE_CONFIRMED
    assert len(match.evidence) == 2
    assert "not verified" in (match.notes or "").lower()

    # Dynamic unresolved declaration never claims SOURCE_CONFIRMED or CONFIGURATION_CONFIRMED.
    dyn = DeclaredDependency(
        name="libs.spring.boot",
        version=None,
        manifest_file="build.gradle.kts",
        line_number=None,
        ecosystem="gradle",
        group="unresolved",
        is_dynamic=True,
    )
    dyn_match = to_dependency_matches([dyn])[0]
    assert dyn_match.status == EvidenceStatus.UNKNOWN
    assert dyn_match.evidence[0].source == "build.gradle.kts"
    assert dyn_match.evidence[0].line_start is None


def test_repository_own_manifests_parse_bracketed_extras() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    req_file = repo_root / "backend" / "requirements.txt"
    pyproject_file = repo_root / "pyproject.toml"
    pkg_json_file = repo_root / "frontend" / "package.json"

    files = [
        _make_file("backend/requirements.txt", req_file.read_text(encoding="utf-8")),
        _make_file("pyproject.toml", pyproject_file.read_text(encoding="utf-8"), language="toml"),
        _make_file("frontend/package.json", pkg_json_file.read_text(encoding="utf-8"), language="json"),
    ]
    res = parse_manifests(files)
    req_deps = {d.name: d for d in res.dependencies if d.manifest_file == "backend/requirements.txt"}
    py_deps = {d.name: d for d in res.dependencies if d.manifest_file == "pyproject.toml"}

    assert req_deps["psycopg"].extras == ("binary",)
    assert req_deps["uvicorn"].extras == ("standard",)
    assert py_deps["psycopg"].extras == ("binary",)
    assert py_deps["passlib"].extras == ("bcrypt",)
    assert py_deps["pytest"].group == "optional"
    assert py_deps["setuptools"].group == "build"
    assert py_deps["fastapi"].line_number is not None and py_deps["fastapi"].line_number > 1


def test_git_url_credential_redaction_covers_userinfo_and_token_only() -> None:
    raw_values = [
        "UNPREFIXED_PRIVATE_CRED_12345",
        "sample_user_id",
        "sample_pass_value",
        "ghp_1234567890abcdefghijklmnop",
        "glpat-sample_gitlab_value_99",
        "USERNAME_SLOT_CRED_67890",
    ]
    content = (
        f"-e git+https://{raw_values[0]}@github.com/org/repo_a.git#egg=pkg_a\n"
        f"-e git+https://{raw_values[1]}:{raw_values[2]}@github.com/org/repo_b.git#egg=pkg_b\n"
        f"git+https://{raw_values[3]}@github.com/org/repo_c.git#egg=pkg_c\n"
        f"git+https://{raw_values[4]}@gitlab.com/org/repo_d.git#egg=pkg_d\n"
        f"-e git+https://{raw_values[5]}:x-oauth-basic@github.com/org/repo_e.git#egg=pkg_e\n"
        "-e git+ssh://git@github.com/org/repo_ssh.git#egg=pkg_ssh\n"
    )
    res = parse_manifests([_make_file("requirements.txt", content)])
    matches = to_dependency_matches(res.dependencies)
    by_name = {d.name: d for d in res.dependencies}

    assert set(by_name) == {"pkg_a", "pkg_b", "pkg_c", "pkg_d", "pkg_e", "pkg_ssh"}
    for key in ("pkg_a", "pkg_b", "pkg_c", "pkg_d", "pkg_e"):
        assert "[REDACTED]@" in (by_name[key].version or "")
        assert "repo_" in (by_name[key].version or "")
    assert "github.com/org/repo_a.git" in (by_name["pkg_a"].version or "")
    assert "gitlab.com/org/repo_d.git" in (by_name["pkg_d"].version or "")
    # Conventional SSH username "git@" is preserved on ssh:// URLs.
    assert "git@github.com/org/repo_ssh.git" in (by_name["pkg_ssh"].version or "")

    # Ensure no raw credential leaks anywhere in dependencies, warnings, or match metadata.
    serialized_parts: list[str] = []
    for dep in res.dependencies:
        serialized_parts.extend(
            [dep.name, dep.version or "", dep.raw_declaration, dep.markers or ""]
        )
    for warn in res.warnings:
        serialized_parts.append(warn.message)
    for match in matches:
        serialized_parts.append(match.notes or "")
        for ev in match.evidence:
            serialized_parts.extend([ev.snippet or "", str(ev.details)])

    joined = " ".join(serialized_parts)
    for leaked_candidate in raw_values:
        assert leaked_candidate not in joined


def test_pom_xml_comments_plugin_deps_managed_deps_and_missing_artifact() -> None:
    pom = (
        '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'  # L1
        "  <!--\n"  # L2
        "  <dependencies>\n"  # L3
        "    <dependency>\n"  # L4 (commented out - must be ignored!)
        "      <groupId>fake.comment</groupId>\n"  # L5
        "      <artifactId>ghost</artifactId>\n"  # L6
        "      <version>0.0.1</version>\n"  # L7
        "    </dependency>\n"  # L8
        "  </dependencies>\n"  # L9
        "  -->\n"  # L10
        "  <dependencyManagement>\n"  # L11
        "    <dependencies>\n"  # L12
        "      <dependency>\n"  # L13 (managed)
        "        <groupId>org.springframework.boot</groupId>\n"  # L14
        "        <artifactId>spring-boot-dependencies</artifactId>\n"  # L15
        "        <version>3.3.0</version>\n"  # L16
        "        <type>pom</type>\n"  # L17
        "        <scope>import</scope>\n"  # L18
        "      </dependency>\n"  # L19
        "    </dependencies>\n"  # L20
        "  </dependencyManagement>\n"  # L21
        "  <dependencies>\n"  # L22
        "    <dependency>\n"  # L23 (valid direct)
        "      <groupId>org.slf4j</groupId>\n"  # L24
        "      <artifactId>slf4j-api</artifactId>\n"  # L25
        "      <version>2.0.12</version>\n"  # L26
        "    </dependency>\n"  # L27
        "    <dependency>\n"  # L28 (missing artifactId - per-entry warning!)
        "      <groupId>com.broken</groupId>\n"  # L29
        "    </dependency>\n"  # L30
        "    <dependency>\n"  # L31 (valid direct after malformed)
        "      <groupId>junit</groupId>\n"  # L32
        "      <artifactId>junit</artifactId>\n"  # L33
        "      <version>4.13.2</version>\n"  # L34
        "      <scope>test</scope>\n"  # L35
        "    </dependency>\n"  # L36
        "  </dependencies>\n"  # L37
        "  <build>\n"  # L38
        "    <plugins>\n"  # L39
        "      <plugin>\n"  # L40 (plugin)
        "        <artifactId>maven-surefire-plugin</artifactId>\n"  # L41
        "        <version>3.2.5</version>\n"  # L42
        "        <dependencies>\n"  # L43
        "          <dependency>\n"  # L44 (nested plugin dep - must NOT shift counts!)
        "            <groupId>org.nested</groupId>\n"  # L45
        "            <artifactId>plugin-helper</artifactId>\n"  # L46
        "          </dependency>\n"  # L47
        "        </dependencies>\n"  # L48
        "      </plugin>\n"  # L49
        "    </plugins>\n"  # L50
        "  </build>\n"  # L51
        "</project>\n"  # L52
    )
    res = parse_manifests([_make_file("pom.xml", pom, language="xml")])
    assert res.manifests_parsed == ["pom.xml"]
    assert res.manifests_skipped == []

    by_name = {d.name: d for d in res.dependencies}
    assert "fake.comment:ghost" not in by_name
    assert "org.nested:plugin-helper" not in by_name

    assert by_name["org.springframework.boot:spring-boot-dependencies"].line_number == 13
    assert by_name["org.springframework.boot:spring-boot-dependencies"].detection_method == (
        "maven_dependency_management"
    )
    assert by_name["org.slf4j:slf4j-api"].line_number == 23
    assert by_name["org.slf4j:slf4j-api"].detection_method == "maven_dependency"
    assert by_name["junit:junit"].line_number == 31
    assert by_name["junit:junit"].group == "development"
    assert by_name["org.apache.maven.plugins:maven-surefire-plugin"].line_number == 40
    assert by_name["org.apache.maven.plugins:maven-surefire-plugin"].detection_method == (
        "maven_plugin"
    )

    assert len(res.warnings) == 1
    assert res.warnings[0].code == "malformed_requirement"
    assert res.warnings[0].line_number == 28


def test_gradle_map_dynamic_detection_and_platform_declarations() -> None:
    gradle = (
        "dependencies {\n"
        "    implementation group: '$dynGroup', name: 'pkg-a', version: '1.0'\n"
        "    implementation group: 'com.example', name: '$dynName', version: '1.0'\n"
        "    implementation group: 'com.example', name: 'pkg-c', version: '$dynVer'\n"
        '    implementation(platform("org.springframework.boot:spring-boot-dependencies:3.3.0"))\n'
        '    implementation(enforcedPlatform("com.example:bom:$bomVer"))\n'
        "    implementation(platform(libs.spring.boot.bom))\n"
        "}\n"
    )
    res = parse_manifests([_make_file("build.gradle.kts", gradle, language="kotlin")])
    by_name = {d.name: d for d in res.dependencies}

    for dyn_key in ("$dynGroup:pkg-a", "com.example:$dynName", "com.example:pkg-c"):
        assert by_name[dyn_key].group == "unresolved"
        assert by_name[dyn_key].is_dynamic is True

    assert by_name["org.springframework.boot:spring-boot-dependencies"].group == "production"
    assert by_name["org.springframework.boot:spring-boot-dependencies"].is_dynamic is False
    assert by_name["org.springframework.boot:spring-boot-dependencies"].detection_method == (
        "gradle_platform:implementation"
    )

    assert by_name["com.example:bom"].group == "unresolved"
    assert by_name["com.example:bom"].is_dynamic is True
    assert by_name["libs.spring.boot.bom"].group == "unresolved"
    assert by_name["libs.spring.boot.bom"].is_dynamic is True
    assert by_name["libs.spring.boot.bom"].version is None

    dyn_warnings = [w for w in res.warnings if w.code == "dynamic_declaration"]
    assert {w.line_number for w in dyn_warnings} == {2, 3, 4, 6, 7}

    matches_by_name = {m.name: m for m in to_dependency_matches(res.dependencies)}
    assert matches_by_name["$dynGroup:pkg-a"].status == EvidenceStatus.UNKNOWN
    assert matches_by_name["com.example:$dynName"].status == EvidenceStatus.UNKNOWN
    assert matches_by_name["com.example:pkg-c"].status == EvidenceStatus.UNKNOWN
    assert matches_by_name["libs.spring.boot.bom"].status == EvidenceStatus.UNKNOWN
    assert (
        matches_by_name["org.springframework.boot:spring-boot-dependencies"].status
        == EvidenceStatus.CONFIGURATION_CONFIRMED
    )


def test_gemfile_nested_conditional_blocks_preserve_group() -> None:
    gemfile = (
        "group :development do\n"
        "  if some_condition\n"
        '    gem "debug"\n'
        "  end\n"
        "\n"
        '  gem "rspec"\n'
        "  gem 'wdm', '>= 0.1' if Gem.win_platform?\n"
        '  gem "solargraph"\n'
        "end\n"
        'gem "puma", "~> 6.0"\n'
    )
    res = parse_manifests([_make_file("Gemfile", gemfile, language="ruby")])
    by_name = {d.name: d for d in res.dependencies}
    assert by_name["debug"].group == "development"
    assert by_name["rspec"].group == "development"
    assert by_name["wdm"].group == "development"
    assert by_name["solargraph"].group == "development"
    assert by_name["puma"].group == "production"


def test_json_line_index_nested_escaped_and_large_package_json() -> None:
    dep_lines = [f'    "pkg-{i}": "^{i}.0.0"' for i in range(200)]
    content = (
        "{\n"
        '  "name": "large-\\"quoted\\"-app",\n'
        '  "scripts": {\n'
        '    "note": "literal { \\"dependencies\\": { \\"fake\\": \\"1.0\\" } }"\n'
        "  },\n"
        '  "dependencies": {\n'
        + ",\n".join(dep_lines)
        + "\n  },\n"
        '  "devDependencies": {\n'
        '    "escaped-\\"key\\"": "^1.0.0"\n'
        "  }\n"
        "}\n"
    )
    res = parse_manifests([_make_file("package.json", content, language="json")])
    by_name = {d.name: d for d in res.dependencies}
    assert "fake" not in by_name
    assert by_name["pkg-0"].line_number == 7
    assert by_name["pkg-100"].line_number == 107
    assert by_name["pkg-199"].line_number == 206
    assert by_name['escaped-"key"'].line_number == 209
    assert by_name['escaped-"key"'].group == "development"
