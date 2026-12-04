"""Go structural detector regressions."""

from __future__ import annotations

from desloppify.languages import get_lang
from desloppify.languages._framework.runtime_support.runtime import make_lang_run
from desloppify.languages.go.phases import phase_structural


def test_flat_directory_overload_ignores_colocated_go_test_files(tmp_path):
    package_dir = tmp_path / "crowded"
    package_dir.mkdir()
    (package_dir / "impl.go").write_text(
        "package crowded\n\nfunc Impl() {}\n", encoding="utf-8"
    )
    for index in range(1, 20):
        (package_dir / f"case{index:02}_test.go").write_text(
            "package crowded\n\nimport \"testing\"\n\n"
            f"func TestCase{index:02}(t *testing.T) {{}}\n",
            encoding="utf-8",
        )

    issues, _potentials = phase_structural(tmp_path, make_lang_run(get_lang("go")))

    assert not any(issue["detector"] == "flat_dirs" for issue in issues)
