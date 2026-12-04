"""TypeScript coverage integration regressions."""

from __future__ import annotations

from pathlib import Path

import desloppify.engine.detectors.test_coverage.discovery as coverage_discovery
import desloppify.languages.typescript.test_coverage as ts_coverage
from desloppify.engine.detectors.test_coverage.detector import detect_test_coverage
from desloppify.engine.policy.zones import FileZoneMap, Zone, ZoneRule


def test_imported_component_test_is_direct_coverage_without_basename_pairing(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ts_coverage, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(coverage_discovery, "get_project_root", lambda: tmp_path)
    component_path = Path("src/components/Profile.tsx")
    test_path = Path("src/test/interactions.test.tsx")
    component_path.parent.mkdir(parents=True)
    test_path.parent.mkdir(parents=True)
    component_path.write_text(
        "export function Profile({ onSave }) {\n"
        "  const [name, setName] = useState('');\n"
        "  const submit = () => onSave(name);\n"
        "  return <form onSubmit={submit}>\n"
        "    <input value={name} onChange={event => setName(event.target.value)} />\n"
        "    <button type='submit'>Save</button>\n"
        "  </form>;\n"
        "}\n"
        "export const normalizeName = value => value.trim();\n"
        "export const profileLabel = value => `Profile: ${value}`;\n"
    )
    test_path.write_text(
        "import { Profile } from '../components/Profile';\n"
        "import { render, screen, fireEvent } from '@testing-library/react';\n"
        "test('submits the edited profile', () => {\n"
        "  const onSave = vi.fn();\n"
        "  render(<Profile onSave={onSave} />);\n"
        "  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Ada' } });\n"
        "  fireEvent.click(screen.getByRole('button', { name: 'Save' }));\n"
        "  expect(onSave).toHaveBeenCalledWith('Ada');\n"
        "});\n"
    )
    files = [str(component_path), str(test_path)]
    zone_map = FileZoneMap(
        files,
        [ZoneRule(Zone.TEST, ["/test/", ".test.", ".spec."])],
    )
    graph = {
        str(component_path): {"imports": set(), "importer_count": 0},
        str(test_path): {"imports": set(), "importer_count": 0},
    }

    issues, potential = detect_test_coverage(graph, zone_map, "typescript")

    assert potential > 0
    assert not any(
        issue["file"] == str(component_path) and issue["name"] == "transitive_only"
        for issue in issues
    )
