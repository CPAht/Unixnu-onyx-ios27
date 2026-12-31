import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DevicePortPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = tomllib.loads((ROOT / "board.toml").read_text(encoding="utf-8"))
        cls.dts = (ROOT / "dts/onyx-bringup.dts").read_text(encoding="utf-8")

    def test_the_example_gate_is_off_because_this_is_the_device_port(self):
        """Example = true is for a copy of the template, not for this repository.

        The upstream guard refuses every build path while it is true
        (scripts/unixnu/config.py refuse_example) and scripts/check-inputs.py
        reports board.example as an error, so leaving it on would keep the
        official pipeline unable to run on a repository that is a real port.
        """
        self.assertIs(self.board["board"]["example"], False)
        self.assertIn("reg = <0x8 0xc0000000 0x3 0x2a6e7000>;", self.dts,
                      "the DTS carries the device-verified DRAM window from docs/stage1-memmap-correlation.json; "
                      "revert to a placeholder only if that correlation is withdrawn")

    def test_menu_payload_enables_tools_without_guessing_private_inputs(self):
        self.assertIs(self.board["payload"].get("tools"), True)
        self.assertEqual(self.board["package"]["unixnu"], "../UniXNU")
        self.assertEqual(self.board["payload"]["adt"]["unique_chip_id"], "required")
        bootimg = self.board.get("bootimg", {})
        self.assertNotIn("dtb", bootimg)
        self.assertNotIn("firmware_dtb", bootimg)


if __name__ == "__main__":
    unittest.main()


class KernelPatchSeriesOrderTests(unittest.TestCase):
    board = tomllib.loads((ROOT / "board.toml").read_text(encoding="utf-8"))

    """iOS 27.2 route guards (2026-12-31 pivot from ipados-17.7.11-21H461).

    The 24A446 profile runs xnu-12377.121.6 (arm64e, 4K hardware pages) via the
    arm64e arch layer. Its zzz-boot-progress patch is authored against the
    UNSHIFTED bsd/kern/bsd_init.c, so the 17.7.11-era vendored
    sheng-platform-power patch must stay OUT of the device series - applying it
    would shift bsd_init.c and break the 12377 zzz hunks. native-hook-defaults
    stays for every xnu version built with Xcode 26.2's ld-prime.
    """

    def test_os_profile_is_the_27x_kernel_line(self):
        self.assertEqual(self.board["board"]["os_profile"], "ipados-27.0.1-24A446")
        self.assertEqual(self.board["package"]["defconfig"],
                         {"ipados-27.0.1-24A446": "onyx_defconfig"})

    def test_patch_series_keeps_the_four_layers(self):
        self.assertEqual(
            self.board["kernel"]["patch_series"],
            ["arch:patches/xnu/series", "soc:patches/xnu/series",
             "device:patches/xnu/series", "os:patches/xnu/series"])

    def test_sheng_platform_power_is_gone_from_the_device_series(self):
        entries = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                   if line.strip() and not line.startswith("#")]
        self.assertNotIn("sheng-platform-power.patch", entries,
                         "the 12377 zzz-boot-progress context is the unshifted "
                         "bsd_init.c; the vendored sheng patch would break it")
        self.assertFalse((ROOT / "patches/xnu/sheng-platform-power.patch").exists(),
                         "the vendored 17.7.11 sheng patch must not linger")

    def test_native_hook_defaults_patch_is_in_the_series(self):
        # Xcode 26.2 ld-prime rejects weak undefined symbols in -static kernel
        # links; the patch carries weak default definitions for the seven hooks
        # ArmCpu probes with weak_import (see the patch header).
        lines = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertIn("native-hook-defaults.patch", lines)
        patch = (ROOT / "patches/xnu/native-hook-defaults.patch").read_text(encoding="utf-8")
        self.assertIn("osfmk/kern/native_hook_defaults.c", patch)
        self.assertIn("arm64_platform_sleep_hook", patch)
        self.assertIn("__attribute__((weak))", patch)

    def test_sheng_block_is_compile_time_dead_in_onyx_defconfig(self):
        text = (ROOT / "configs/onyx_defconfig").read_text()
        self.assertNotIn("XNU_SHENG_PMGR", text,
                         "sheng must stay undefined on onyx: no patch may enable "
                         "sheng platform code on this board")
