"""Repository consistency tests for innova-climate (parity, translations, manifest, icons, brand)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "innova_climate"
VENDORED_LIB_DIR = INTEGRATION_DIR / "innova_modbus"
UPSTREAM_LIB_DIR = REPO_ROOT / "innova_modbus" / "src" / "innova_modbus"

SHARED_LIB_FILES = (
    "__init__.py",
    "const.py",
    "device.py",
    "model.py",
    "py.typed",
)

RE_SINGLE_QUOTED_PLACEHOLDER = re.compile(r"'\{[^}]+\}'")
RE_URL = re.compile(r"https?://", re.IGNORECASE)


def _flatten_keys(data: dict[str, Any], prefix: str = "") -> set[str]:
    """Return flattened dotted leaf keys for structural comparison."""
    keys: set[str] = set()
    for key, value in data.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys.update(_flatten_keys(value, full_key))
        else:
            keys.add(full_key)
    return keys


def _iter_strings(data: Any) -> list[tuple[str, str]]:
    """Yield (dotted_path, value) pairs for all string leaves in a nested dict."""
    items: list[tuple[str, str]] = []

    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                _walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            for idx, v in enumerate(node):
                _walk(v, f"{path}[{idx}]")
        elif isinstance(node, str):
            items.append((path, node))

    _walk(data, "")
    return items


def test_vendored_innova_modbus_byte_parity() -> None:
    """Verify bundled innova_modbus files match the standalone package byte-for-byte."""
    for filename in SHARED_LIB_FILES:
        upstream = UPSTREAM_LIB_DIR / filename
        vendored = VENDORED_LIB_DIR / filename
        assert upstream.exists(), f"Missing upstream file: {upstream}"
        assert vendored.exists(), f"Missing vendored file: {vendored}"
        assert upstream.read_bytes() == vendored.read_bytes(), (
            f"Mismatch between {upstream} and {vendored}"
        )


def test_translations_consistency_and_hassfest_rules() -> None:
    """Verify strings.json is absent and translations satisfy parity and Hassfest checks."""
    assert not (INTEGRATION_DIR / "strings.json").exists()

    en_path = INTEGRATION_DIR / "translations" / "en.json"
    nl_path = INTEGRATION_DIR / "translations" / "nl.json"
    assert en_path.exists()
    assert nl_path.exists()

    en_data = json.loads(en_path.read_text(encoding="utf-8"))
    nl_data = json.loads(nl_path.read_text(encoding="utf-8"))

    assert _flatten_keys(en_data) == _flatten_keys(nl_data)

    for lang, data in (("en", en_data), ("nl", nl_data)):
        for path, text in _iter_strings(data):
            assert not RE_SINGLE_QUOTED_PLACEHOLDER.search(text), (
                f"Single-quoted placeholder found in {lang}.json at {path}: {text!r}"
            )
            assert not RE_URL.search(text), (
                f"URL found in {lang}.json translation string at {path}: {text!r}"
            )


def test_manifest_hassfest_and_marketplace_compliance() -> None:
    """Verify manifest.json key ordering and 2026 Marketplace metadata."""
    manifest = json.loads(
        (INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8")
    )
    keys = list(manifest.keys())

    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:]), (
        "Remaining manifest.json keys must be alphabetical"
    )
    assert manifest["categories"] == ["climate"]
    assert manifest["connectivity"] == ["modbus"]
    assert manifest["version"] == "2.0.0"
    assert "requirements" not in manifest


def test_icons_json_and_services_alignment() -> None:
    """Verify icons.json has no duplicate state==default icons and matches services.yaml."""
    icons = json.loads((INTEGRATION_DIR / "icons.json").read_text(encoding="utf-8"))
    services_yaml = yaml.safe_load(
        (INTEGRATION_DIR / "services.yaml").read_text(encoding="utf-8")
    )

    for platform, entities in icons.get("entity", {}).items():
        for entity_key, icon_def in entities.items():
            default_icon = icon_def.get("default")
            for state_key, state_icon in icon_def.get("state", {}).items():
                assert state_icon != default_icon, (
                    f"{platform}.{entity_key} state '{state_key}' duplicates default icon {default_icon}"
                )

    assert set(icons.get("services", {}).keys()) == set(services_yaml.keys())


def test_brand_assets_layout() -> None:
    """Verify Home Assistant 2026.3+ brand/ assets and removal of legacy root icons."""
    brand_dir = INTEGRATION_DIR / "brand"
    for filename in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png"):
        path = brand_dir / filename
        assert path.is_file() and path.stat().st_size > 0, (
            f"Missing brand asset: {path}"
        )

    assert not (INTEGRATION_DIR / "icon.png").exists()
    assert not (INTEGRATION_DIR / "icon@2x.png").exists()
