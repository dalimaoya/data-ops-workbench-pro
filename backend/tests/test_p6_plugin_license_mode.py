"""P6 Phase 2: gate_plugin 的 LICENSE_MODE 一致性。

扩展插件(AI/脱敏/备份/审计导出/智能导入等)经 require_plugin_enabled → gate_plugin 收口。
让它与 capability 桥接一致:legacy_open 无 license=base 不变;freemium 无 license=付费插件关。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.models  # noqa: F401
from app.domains.license import gate
from app.domains.license.gate import LicenseState


def test_gate_plugin_respects_license_mode():
    orig = gate.get_license_state
    try:
        # 无 license:legacy_open → base 不变;freemium → 付费插件关
        gate.get_license_state = lambda db: LicenseState(present=False, status="active")
        gate.set_license_mode_override("legacy_open")
        assert gate.gate_plugin("plugin-ai-assistant", True, None) is True
        gate.set_license_mode_override("freemium")
        assert gate.gate_plugin("plugin-ai-assistant", True, None) is False

        # base=False 永远 False(gate_plugin 只收紧不放宽)
        assert gate.gate_plugin("plugin-ai-assistant", False, None) is False

        # active license:plugin_keys / modules 命中才放行
        gate.get_license_state = lambda db: LicenseState(
            present=True, status="active", plugin_keys={"plugin-ai-assistant"})
        assert gate.gate_plugin("plugin-ai-assistant", True, None) is True
        assert gate.gate_plugin("plugin-data-mask", True, None) is False
        gate.get_license_state = lambda db: LicenseState(
            present=True, status="active", modules={"plugin-smart-import"})
        assert gate.gate_plugin("plugin-smart-import", True, None) is True

        # invalid:同样按 mode 回退(不反向多锁)
        gate.get_license_state = lambda db: LicenseState(present=True, status="invalid")
        gate.set_license_mode_override("freemium")
        assert gate.gate_plugin("plugin-ai-assistant", True, None) is False
        gate.set_license_mode_override("legacy_open")
        assert gate.gate_plugin("plugin-ai-assistant", True, None) is True
    finally:
        gate.get_license_state = orig
        gate.set_license_mode_override(None)


if __name__ == "__main__":
    test_gate_plugin_respects_license_mode()
    print("ok")
