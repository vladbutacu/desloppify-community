"""JVM imports resolve through Maven and Gradle module source roots."""

import pytest

from desloppify.languages._framework.treesitter import is_available
from desloppify.languages._framework.treesitter.imports.resolver_cache import (
    reset_import_cache,
)
from desloppify.languages._framework.treesitter.imports.resolvers_backend import (
    resolve_java_import,
    resolve_kotlin_import,
)


@pytest.mark.parametrize(
    ("module_build_file", "source_root"),
    [
        ("pom.xml", "src/main/java"),
        ("build.gradle.kts", "src/main/java"),
        ("build.gradle", "src/main/java"),
    ],
)
def test_java_import_resolves_across_maven_and_gradle_modules(
    tmp_path, module_build_file, source_root
):
    consumer = tmp_path / "app"
    dependency = tmp_path / "shared"
    (consumer / "pom.xml").parent.mkdir(parents=True)
    (consumer / "pom.xml").write_text("<project/>", encoding="utf-8")
    (dependency / module_build_file).parent.mkdir(parents=True)
    (dependency / module_build_file).write_text("", encoding="utf-8")
    target = dependency / source_root / "com" / "acme" / "Record.java"
    target.parent.mkdir(parents=True)
    target.write_text("package com.acme; class Record {}", encoding="utf-8")

    assert resolve_java_import(
        "com.acme.Record", str(consumer / "App.java"), str(tmp_path)
    ) == str(target)


def test_jvm_resolver_retains_flat_source_root_fallback(tmp_path):
    target = tmp_path / "src" / "main" / "java" / "com" / "acme" / "Record.java"
    target.parent.mkdir(parents=True)
    target.write_text("package com.acme; class Record {}", encoding="utf-8")

    assert resolve_java_import(
        "com.acme.Record", str(tmp_path / "App.java"), str(tmp_path)
    ) == str(target)


def test_java_discovery_does_not_hide_later_kotlin_roots(tmp_path):
    java = tmp_path / "app" / "src" / "main" / "java" / "com" / "acme" / "App.java"
    java.parent.mkdir(parents=True)
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "build.gradle.kts").write_text("", encoding="utf-8")
    java.write_text("package com.acme; class App {}", encoding="utf-8")
    assert resolve_java_import("com.acme.App", str(java), str(tmp_path)) == str(java)

    target = (
        tmp_path / "shared" / "src" / "main" / "kotlin" / "com" / "acme" / "Feature.kt"
    )
    target.parent.mkdir(parents=True)
    target.write_text("package com.acme\nclass Feature", encoding="utf-8")
    assert resolve_kotlin_import("com.acme.Feature", str(java), str(tmp_path)) == str(
        target
    )


def test_duplicate_module_import_prefers_unique_owner_module_candidate(tmp_path):
    owner = tmp_path / "app"
    duplicate = tmp_path / "shared"
    for module in (owner, duplicate):
        (module / "build.gradle").parent.mkdir(parents=True, exist_ok=True)
        (module / "build.gradle").write_text("", encoding="utf-8")
    local = owner / "src" / "main" / "java" / "com" / "acme" / "Record.java"
    remote = duplicate / "src" / "main" / "java" / "com" / "acme" / "Record.java"
    for target in (local, remote):
        target.parent.mkdir(parents=True)
        target.write_text("package com.acme; class Record {}", encoding="utf-8")
    source = owner / "src" / "main" / "java" / "com" / "acme" / "App.java"

    assert resolve_java_import("com.acme.Record", str(source), str(tmp_path)) == str(
        local
    )


def test_duplicate_cross_module_import_without_local_candidate_is_ambiguous(tmp_path):
    source_module = tmp_path / "app"
    (source_module / "build.gradle").parent.mkdir(parents=True)
    (source_module / "build.gradle").write_text("", encoding="utf-8")
    source = source_module / "src" / "main" / "java" / "com" / "acme" / "App.java"
    for module in (tmp_path / "one", tmp_path / "two"):
        (module / "pom.xml").parent.mkdir(parents=True)
        (module / "pom.xml").write_text("<project/>", encoding="utf-8")
        target = module / "src" / "main" / "java" / "com" / "acme" / "Record.java"
        target.parent.mkdir(parents=True)
        target.write_text("package com.acme; class Record {}", encoding="utf-8")

    assert resolve_java_import("com.acme.Record", str(source), str(tmp_path)) is None


def test_module_source_root_cache_resets_when_project_changes(tmp_path):
    owner = tmp_path / "app"
    (owner / "build.gradle").parent.mkdir(parents=True)
    (owner / "build.gradle").write_text("", encoding="utf-8")
    source = owner / "src" / "main" / "java" / "com" / "acme" / "App.java"
    source.parent.mkdir(parents=True)
    source.write_text("package com.acme; class App {}", encoding="utf-8")
    assert resolve_java_import("com.acme.Missing", str(source), str(tmp_path)) is None

    module = tmp_path / "shared"
    module.mkdir()
    (module / "pom.xml").write_text("<project/>", encoding="utf-8")
    target = module / "src" / "main" / "java" / "com" / "acme" / "Record.java"
    target.parent.mkdir(parents=True)
    target.write_text("package com.acme; class Record {}", encoding="utf-8")
    reset_import_cache()

    assert resolve_java_import("com.acme.Record", str(source), str(tmp_path)) == str(
        target
    )


@pytest.mark.parametrize("build_file", ["pom.xml", "build.gradle", "build.gradle.kts"])
@pytest.mark.skipif(not is_available(), reason="tree-sitter not installed")
def test_java_dependency_graph_rebuilds_roots_for_each_scan(tmp_path, build_file):
    from desloppify.languages._framework.treesitter.imports.graph import (
        ts_build_dep_graph,
    )
    from desloppify.languages._framework.treesitter.specs.compiled import JAVA_SPEC

    app = tmp_path / "app"
    app_build = app / "build.gradle"
    app_build.parent.mkdir(parents=True)
    app_build.write_text("", encoding="utf-8")
    source = app / "src" / "main" / "java" / "com" / "acme" / "App.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        "package com.acme; import com.shared.Record; class App { Record value; }",
        encoding="utf-8",
    )

    graph = ts_build_dep_graph(tmp_path, JAVA_SPEC, [str(source)])
    assert graph[str(source)]["imports"] == set()

    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / build_file).write_text("", encoding="utf-8")
    target = shared / "src" / "main" / "java" / "com" / "shared" / "Record.java"
    target.parent.mkdir(parents=True)
    target.write_text("package com.shared; class Record {}", encoding="utf-8")
    graph = ts_build_dep_graph(tmp_path, JAVA_SPEC, [str(source), str(target)])

    assert graph[str(source)]["imports"] == {str(target)}


@pytest.mark.skipif(not is_available(), reason="tree-sitter not installed")
def test_java_graph_ignores_excluded_duplicate_module_candidate(tmp_path):
    from desloppify.languages._framework.treesitter.imports.graph import (
        ts_build_dep_graph,
    )
    from desloppify.languages._framework.treesitter.specs.compiled import JAVA_SPEC

    app = tmp_path / "app"
    included = tmp_path / "shared"
    excluded = tmp_path / "excluded"
    for module, build_file in (
        (app, "build.gradle"),
        (included, "pom.xml"),
        (excluded, "build.gradle.kts"),
    ):
        module.mkdir()
        (module / build_file).write_text("", encoding="utf-8")

    source = app / "src" / "main" / "java" / "com" / "acme" / "App.java"
    target = included / "src" / "main" / "java" / "com" / "shared" / "Record.java"
    duplicate = excluded / "src" / "main" / "java" / "com" / "shared" / "Record.java"
    for file, text in (
        (
            source,
            "package com.acme; import com.shared.Record; class App { Record row; }",
        ),
        (target, "package com.shared; class Record {}"),
        (duplicate, "package com.shared; class Record {}"),
    ):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    graph = ts_build_dep_graph(tmp_path, JAVA_SPEC, [str(source), str(target)])

    assert graph[str(source)]["imports"] == {str(target)}
