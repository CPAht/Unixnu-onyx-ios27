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

    """Patch-series guards for the iOS 27.x route (os_profile ipados-27.0.1-24A446).

    The xnu-12377.121.6 zzz-boot-progress patch carries
    `#if defined(XNU_SHENG_PMGR) && XNU_SHENG_PMGR` CONTEXT lines in its
    bsd/kern/bsd_init.c:778 hunk - the same requirement the 17.7.11 zzz had -
    so the device series must keep vendoring sheng-platform-power FIRST
    (XNU_SHENG_PMGR stays undefined; the block compiles to nothing). The
    native-hook-defaults patch is regenerated per kernel line: the osfmk/conf/files
    hunk context differs between 10063 (:190) and 12377 (:188, static_if_common).
    """

    def test_os_profile_is_the_27x_kernel_line(self):
        self.assertEqual(self.board["board"]["os_profile"], "ios-27.2-24B119")
        self.assertEqual(self.board["package"]["defconfig"],
                         {"ios-27.2-24B119": "onyx_defconfig"})

    def test_patch_series_keeps_the_four_layers(self):
        self.assertEqual(
            self.board["kernel"]["patch_series"],
            ["arch:patches/xnu/series", "soc:patches/xnu/series",
             "device:patches/xnu/series", "os:patches/xnu/series"])

    def test_series_first_entry_is_the_sheng_patch(self):
        import hashlib
        lines = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(lines[0], "sheng-platform-power.patch",
                         "the 12377 zzz-boot-progress :778 hunk needs the SHENG block "
                         "already applied; the device series must lead with it")
        upstream = ROOT / "../UniXNU/patches/xnu/sheng-platform-power.patch"
        vendored = ROOT / "patches/xnu/sheng-platform-power.patch"
        self.assertEqual(
            hashlib.sha256(vendored.read_bytes()).hexdigest(),
            hashlib.sha256(upstream.read_bytes()).hexdigest(),
            "vendored sheng patch drifted from upstream UniXNU/patches/xnu")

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
        self.assertIn("static_if_common.c", patch,
                      "the files hunk must carry the xnu-12377 context")

    def test_unixnu_stack_shift_patch_is_in_the_series(self):
        # AMFI's CoreEntitlements stack check misfires on the 4 KiB kernel
        # (copyDictionary failed with 14); the prelink binds AMFI's
        # PAGE_SHIFT_CONST GOT site to _unixnu_kernel_stack_shift (15), which
        # this patch defines. Recorded in the 24A446 fixture evidence.
        lines = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertIn("unixnu-stack-shift.patch", lines)
        patch = (ROOT / "patches/xnu/unixnu-stack-shift.patch").read_text(encoding="utf-8")
        self.assertIn("unixnu_kernel_stack_shift = 15", patch)

    def test_16k_pages_route_is_wired(self):
        # The peridot V57AP route: native 16 KiB boot pages, standalone
        # threaded-starts kernel (chained fixups off), prelink non-blocking.
        self.assertEqual(self.board["arch"]["page_size"], 16384)
        defconfig = (ROOT / "configs/onyx_defconfig").read_text(encoding="utf-8")
        self.assertIn("CONFIG_XNU_ARM64_16K_PAGES=y", defconfig)
        self.assertNotIn("CONFIG_XNU_KERNEL_CHAINED_FIXUPS=y", defconfig)
        entries = [line.strip() for line in (ROOT / "patches/xnu/series").read_text().splitlines()
                   if line.strip() and not line.startswith("#")]
        self.assertIn("onyx-16k-pages.patch", entries)
        patch = (ROOT / "patches/xnu/onyx-16k-pages.patch").read_text(encoding="utf-8")
        self.assertIn("__ARM_16K_PG__", patch)
        self.assertIn("__ARM64_PMAP_SUBPAGE_L1__", patch)

    def test_sheng_block_is_compile_time_dead_in_onyx_defconfig(self):
        text = (ROOT / "configs/onyx_defconfig").read_text()
        self.assertNotIn("XNU_SHENG_PMGR", text,
                         "sheng must stay undefined on onyx: the vendored patch exists "
                         "to satisfy the zzz context, not to enable sheng platform code")
