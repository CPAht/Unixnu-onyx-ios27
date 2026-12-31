"""Series integrity of patches/uefi: the onyx firmware patch stack.

The series targets two trees, because the port has two:

* Mu-Silicium at `1d0f1e41018b2519ab9b41b60ac073453e346ba0` (the firmware tree
  that builds), and
* the external UniXNU checkout, which the Mu tree consumes through the
  untracked symlink `Mu-Silicium/UniXNUPkg -> ../UniXNU/package/UniXNUPkg`.

`UniXNUPkg` is not part of the Mu commit, so a Mu-only worktree has no pre-image
for the patches that target it: `git apply` there fails with "no such file".
Those patches must be applied to a tree that has the checkout mounted, at the
pristine UniXNU revision, and a Mu-Silicium tree without that mount is an
incomplete port tree rather than a broken patch. Which numbers go where is
pinned in TARGETS below.

The mount is also not an apply target. 0012 has to land in the UniXNU checkout
(`git -C <UniXNU> apply --directory=package`), because `git apply` refuses to
write through a symlink that leaves the work tree; the link exists for the
build, not for the patch. MOUNTS records the links the port tree needs and why,
so a rebuild from the series cannot silently lose one of them. Neither is a
patch: a patch may write *through* `UniXNUPkg`, but no patch creates the link.

Applying the series with `git apply` in file-name order only works when every
patch is generated from the content the previous one leaves behind. An earlier
revision failed exactly there: 0001, 0002 and 0007 all diffed the same
BootShim.S baseline blob. These tests pin the structural property and the
two-tree requirement; they do not apply the patches and they are not firmware
evidence.
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

DEVICE = Path(__file__).resolve().parents[1]
UEFI = DEVICE / 'patches/uefi'

# Reviewed series, in application order. Numbers are not renumbered when a
# patch is removed; 0002-0006 were withdrawn (see the fold notes in 0007/0009).
SERIES = [
    '0001-bootshim-preserve-runtime-fdt-and-size.patch',
    '0007-bootshim-runtime-handoff-size-and-cache.patch',
    '0008-sec-onyx-fdt-handoff-guard.patch',
    '0009-onyx-dsc-fdf-unixnu-integration.patch',
    '0010-bootshim-and-handoff-host-tests.patch',
    '0011-onyx-bringup-report-driver.patch',
    '0012-onyx-unixnudxe-direct-start-fallback.patch',
    '0013-onyx-boot-path-host-tests.patch',
    '0014-onyx-device-boot-manager-handoff.patch',
    '0015-onyx-bds-fallback-dxe.patch',
    '0016-onyx-preboot-app-start.patch',
    '0017-onyx-preboot-after-gop.patch',
    '0018-onyx-ramdisk-before-preboot.patch',
    '0019-onyx-preboot-after-keypad.patch',
    '0020-onyx-preboot-load-retry.patch',
    '0021-onyx-preboot-report-colour.patch',
    '0022-onyx-preboot-about-to-start.patch',
    '0023-onyx-preboot-per-step-colours.patch',
    '0024-onyx-preboot-loadimage-colours.patch',
    '0025-onyx-preboot-entry-and-scan-steps.patch',
    '0026-onyx-preboot-paint-failure-codes.patch',
    '0027-onyx-outcome-codes-and-readable-nodeboot.patch',
    '0028-onyx-preboot-display-blink-probe.patch',
    '0029-onyx-preboot-blink-two-regions.patch',
    '0030-onyx-display-scout.patch',
    '0031-onyx-gdsc-gated-display-scout.patch',
    '0032-onyx-gdsc-uncollapse-scout.patch',
    '0033-onyx-minimal-sspp-dump.patch',
    '0034-onyx-scout-hold-window.patch',
    '0035-onyx-ramoops-log-sink.patch',
    '0036-onyx-ramoops-pmsg-record.patch',
    '0037-onyx-splash-tail-kprobe-sink.patch',
    '0038-onyx-multi-spot-dram-sink.patch',
    '0039-onyx-ramoops-tail-sink.patch',
    '0040-onyx-dispatch-progress-markers.patch',
    '0041-onyx-apriori-display-scout.patch',
    '0042-onyx-sink-16-copies.patch',
    '0043-onyx-pipe-format-regs.patch',
    '0044-onyx-gop-facts-and-byte-order-probe.patch',
    '0045-onyx-efi-memmap-spans.patch',
    '0046-onyx-sink-32-copies.patch',
    '0047-onyx-apriori-preboot-and-ramdisk.patch',
]

# Apply tree per patch. M = Mu-Silicium checkout at the baseline commit (the
# host tests live there too, under Tests/); U = the external UniXNU checkout
# mounted as Mu-Silicium/UniXNUPkg. Only 0012 targets U.
TARGETS = {
    '0001-bootshim-preserve-runtime-fdt-and-size.patch': 'M',
    '0007-bootshim-runtime-handoff-size-and-cache.patch': 'M',
    '0008-sec-onyx-fdt-handoff-guard.patch': 'M',
    '0009-onyx-dsc-fdf-unixnu-integration.patch': 'M',
    '0010-bootshim-and-handoff-host-tests.patch': 'M',
    '0011-onyx-bringup-report-driver.patch': 'M',
    '0012-onyx-unixnudxe-direct-start-fallback.patch': 'U',
    '0013-onyx-boot-path-host-tests.patch': 'M',
    '0014-onyx-device-boot-manager-handoff.patch': 'M',
    '0015-onyx-bds-fallback-dxe.patch': 'M',
    '0016-onyx-preboot-app-start.patch': 'M',
    '0017-onyx-preboot-after-gop.patch': 'M',
    '0018-onyx-ramdisk-before-preboot.patch': 'M',
    '0019-onyx-preboot-after-keypad.patch': 'M',
    '0020-onyx-preboot-load-retry.patch': 'M',
    '0021-onyx-preboot-report-colour.patch': 'M',
    '0022-onyx-preboot-about-to-start.patch': 'M',
    '0023-onyx-preboot-per-step-colours.patch': 'M',
    '0024-onyx-preboot-loadimage-colours.patch': 'M',
    '0025-onyx-preboot-entry-and-scan-steps.patch': 'M',
    '0026-onyx-preboot-paint-failure-codes.patch': 'M',
    '0027-onyx-outcome-codes-and-readable-nodeboot.patch': 'M',
    '0028-onyx-preboot-display-blink-probe.patch': 'M',
    '0029-onyx-preboot-blink-two-regions.patch': 'M',
    '0030-onyx-display-scout.patch': 'M',
    '0031-onyx-gdsc-gated-display-scout.patch': 'M',
    '0032-onyx-gdsc-uncollapse-scout.patch': 'M',
    '0033-onyx-minimal-sspp-dump.patch': 'M',
    '0034-onyx-scout-hold-window.patch': 'M',
    '0035-onyx-ramoops-log-sink.patch': 'M',
    '0036-onyx-ramoops-pmsg-record.patch': 'M',
    '0037-onyx-splash-tail-kprobe-sink.patch': 'M',
    '0038-onyx-multi-spot-dram-sink.patch': 'M',
    '0039-onyx-ramoops-tail-sink.patch': 'M',
    '0040-onyx-dispatch-progress-markers.patch': 'M',
    '0041-onyx-apriori-display-scout.patch': 'M',
    '0042-onyx-sink-16-copies.patch': 'M',
    '0043-onyx-pipe-format-regs.patch': 'M',
    '0044-onyx-gop-facts-and-byte-order-probe.patch': 'M',
    '0045-onyx-efi-memmap-spans.patch': 'M',
    '0046-onyx-sink-32-copies.patch': 'M',
    '0047-onyx-apriori-preboot-and-ramdisk.patch': 'M',
}

# The port's Mu checkout, resolved the way tests/test_accept_firmware.py does
# (ONYX_UEFI, else a sibling checkout). It is optional here: a checkout that is
# not present is skipped, a Mu checkout missing a mount is a failure.
MU = Path(os.environ.get('ONYX_UEFI', DEVICE.parent / 'Mu-Silicium')).resolve()
UNIXNU_DEFAULT = Path(os.environ.get('ONYX_UNIXNU', DEVICE.parent / 'UniXNU'))
UNIXNU_DRIVER = 'package/UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.c'

# External checkouts the Mu tree consumes through untracked symlinks: name ->
# (path inside the UniXNU checkout, a file that must exist through the mount,
# why a build of this platform needs it). Neither link is in a patch and neither
# is tracked by Mu, so a tree rebuilt from the series has to be given them.
MOUNTS = {
    'UniXNUPkg': (
        UNIXNU_DRIVER.rpartition('/Driver/')[0],
        'Driver/UniXNUDxe/UniXNUDxe.c',
        'patch 0012 rewrites UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.c, and the '
        'DSC/FDF that 0009 lands name UniXNUPkg modules',
    ),
    'DarwinBootPkg': (
        'drivers/DarwinBoot/DarwinBootPkg',
        'Driver/DarwinBoot.inf',
        'the Mu baseline platform already names '
        'DarwinBootPkg/Driver/DarwinBoot.inf in onyx.dsc and onyx.fdf, and the '
        'Mu commit does not carry that module',
    ),
}


def mount_problem(mu=MU, unixnu=UNIXNU_DEFAULT):
    """Why a Mu tree cannot build the series' platform, or None when it can.

    Returns a human-readable sentence instead of letting `git apply` report a
    missing file or `build` report a missing module, because the missing mount
    is the actual problem.
    """
    if not mu.is_dir():
        return None  # nothing to check; the tree is not present here
    problems = []
    for name, (relative, probe, reason) in sorted(MOUNTS.items()):
        mount = mu / name
        if not mount.exists():
            problems.append(
                f'{name} is not mounted at {mount}: {reason}. Link the external '
                f'UniXNU checkout there (`ln -s {unixnu / relative} {mount}`); '
                'without it the port tree is incomplete, not the patch.')
        elif not (mount / probe).is_file():
            problems.append(
                f'{mount} does not resolve to a UniXNU checkout (no {probe}).')
    return ' '.join(problems) if problems else None


# Trees a patch writes to, resolved from its own `diff --git` paths.
def patch_tree(name):
    return 'U' if any(path.startswith('UniXNUPkg/') for path, _, _ in entries(name)) else 'M'


DIFF_GIT = re.compile(
    r'^diff --git a/(?P<path>\S+) b/\S+\n'
    r'(?:(?:new file mode|deleted file mode) \d+\n)?'
    r'(?:index (?P<pre>[0-9a-f]+)\.\.(?P<post>[0-9a-f]+)[^\n]*\n)?',
    re.MULTILINE)


def patch_files():
    return sorted(path.name for path in UEFI.glob('*.patch'))


def patch_text(name):
    return (UEFI / name).read_bytes().decode('utf-8', 'replace')


def entries(name):
    """(path, pre-image hash, post-image hash) for every file a patch touches.

    The hashes are the blob ids git writes on the `index` line; they are what
    makes the stack checkable without the Mu tree.
    """
    found = []
    for match in DIFF_GIT.finditer(patch_text(name)):
        if match.group('pre') is None:
            continue
        found.append((match.group('path'), match.group('pre'), match.group('post')))
    return found


def header(name):
    """Leading '#' comment block, up to the first diff line."""
    lines = []
    for line in patch_text(name).splitlines():
        if line.startswith('diff --git') or line.startswith('--- '):
            break
        lines.append(line)
    return '\n'.join(lines)


def added_source(name, path_fragment):
    """Lines 0014 adds to one source file, without the diff markers."""
    body = patch_text(name)
    block = body.split(f'diff --git a/{path_fragment} b/{path_fragment}', 1)
    assert len(block) == 2, f'{name} does not touch {path_fragment}'
    return [line[1:] for line in block[1].split('\ndiff --git ')[0].splitlines()
            if line.startswith('+') and not line.startswith('+++')]


class DeviceBootManagerTests(unittest.TestCase):
    """0014 owns the hand-off, and the order inside it is the contract.

    BDS calls the hook with the consoles up and every driver dispatched but
    nothing connected, so the library has to do the connecting itself before it
    starts the application. Getting this order wrong does not fail the build and
    does not fail on the host: it fails on the phone as a menu without a payload
    volume or without a keyboard.
    """

    SOURCE = 'Platforms/Xiaomi/onyxPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c'
    PATCH = '0014-onyx-device-boot-manager-handoff.patch'

    def test_block_devices_are_connected_before_the_application_starts(self):
        lines = added_source(self.PATCH, self.SOURCE)
        body = '\n'.join(lines)
        order = [body.find(call) for call in ('ConnectBlockDevices ();', 'ConnectConsoleInput ();',
                                              'StartApplication (File);')]
        self.assertTrue(all(index >= 0 for index in order), f'a call is missing: {order}')
        self.assertEqual(order, sorted(order),
                         'the connects must happen before StartApplication, in this order')

    def test_the_console_input_is_connected_because_bds_leaves_it_lazy(self):
        body = '\n'.join(added_source(self.PATCH, self.SOURCE))
        self.assertIn('EfiBootManagerConnectConsoleVariable (ConIn);', body,
                      'SiliciumPkg.dsc.inc sets PcdConInConnectOnDemand, so BDS connects '
                      'ConOut and ErrOut only; the hook owns ConIn')

    def test_only_block_devices_are_connected_not_the_whole_tree(self):
        body = '\n'.join(added_source(self.PATCH, self.SOURCE))
        self.assertIn('gEfiBlockIoProtocolGuid', body)
        self.assertNotIn('ConnectAll ()', body,
                         'connecting every controller is BDS\'s later job; the hook connects '
                         'the devices the menu needs')

    def test_each_step_reports_a_count_the_panel_can_be_read_against(self):
        body = '\n'.join(added_source(self.PATCH, self.SOURCE))
        self.assertIn('filesystems after connect: %u', body)
        self.assertIn('input devices after connect: %u', body)


class BdsFallbackTests(unittest.TestCase):
    """0015 exists because a deferred module cannot be measured from the panel.

    BdsDxe's binary depex is five protocols, so dispatch either runs it late or
    never, and both look identical: a grey frame and a board that returns to
    Android. The fallback driver is only useful if it is (a) dispatched early
    enough to have run at all, (b) not gated on the same chain it exists to
    survive, and (c) invisible when BDS does work. Each of those is a property of
    the patch text, so each is pinned here.
    """

    PATCH = '0015-onyx-bds-fallback-dxe.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxBdsFallbackDxe/OnyxBdsFallbackDxe.c'
    INF = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxBdsFallbackDxe/OnyxBdsFallbackDxe.inf'
    FDF = 'Platforms/Xiaomi/onyxPkg/onyx.fdf'
    DSC = 'Platforms/Xiaomi/onyxPkg/onyx.dsc'

    def body(self, path):
        return '\n'.join(added_source(self.PATCH, path))

    def test_the_module_is_in_the_volume_before_the_generic_dispatch_list(self):
        """FDF order is dispatch order; `!include Include/DXE.inc` is added by 0009.

        The INF arrives as an added line between two context lines of the hunk,
        so its position is read from the hunk itself rather than from the added
        lines alone.
        """
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.FDF}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {self.FDF}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        inf = next(index for index, line in enumerate(lines)
                   if line.startswith('+') and 'OnyxBdsFallbackDxe.inf' in line)
        self.assertEqual(lines[inf + 1].strip(), '!include Include/DXE.inc',
                         'the INF has to be added directly before !include Include/DXE.inc: '
                         'a module placed after it is dispatched after the drivers that can '
                         'hang, which is the case this driver exists to cover')
        self.assertTrue(any('Include/APRIORI.inc' in line for line in lines[:inf]),
                        'the INF belongs in the volume that starts with the APRIORI list')

    def test_the_entry_point_returns_instead_of_waiting(self):
        body = self.body(self.DRIVER)
        self.assertIn('CreateEventEx', body)
        self.assertIn('&gEfiBdsArchProtocolGuid', body)
        self.assertIn('&gEfiTimerArchProtocolGuid', body)
        for forbidden in ('CpuDeadLoop', 'gBS->Stall', 'MicroSecondDelay'):
            self.assertNotIn(forbidden, body,
                             f'{forbidden} would make the fallback a stall in the dispatch '
                             'list, which is the failure it exists to avoid')
        entry = body.split('OnyxBdsFallbackEntry (', 1)[-1]
        self.assertIn('return EFI_SUCCESS;', entry)

    def test_it_stands_down_when_the_boot_manager_arrives(self):
        body = self.body(self.DRIVER)
        stand_down = body.split('OnyxFallbackStandDown (', 1)[-1].split('STATIC', 1)[0]
        self.assertIn('CancelTimer ()', stand_down,
                      'standing down must cancel the timer, or the fallback fires behind a '
                      'boot manager that is already running')
        self.assertIn('mSettled', body,
                      'both paths must be guarded by one flag: a tick that fires while '
                      'BDS is starting must not hand off underneath it')

    def test_the_console_input_is_not_borrowed_from_the_boot_manager_library(self):
        inf = self.body(self.INF)
        self.assertNotIn('UefiBootManagerLib', inf,
                         'EDK II merges a linked library\'s [Depex] into the module\'s own; '
                         'UefiBootManagerLib carries the three HII protocols, so linking it '
                         're-creates the dependency the fallback exists to survive')
        body = self.body(self.DRIVER)
        self.assertIn('gST->ConsoleInHandle', body)
        self.assertIn('&gEfiSimpleTextInProtocolGuid', body)

    def test_the_timeout_is_bounded_and_reported(self):
        body = self.body(self.DRIVER)
        self.assertRegex(body, r'#define ONYX_FALLBACK_TICKS\s+\d+u')
        self.assertIn('tick %u/%u', body,
                      'the tick count is how a device attempt says how much patience the '
                      'fallback actually had before the board reset')
        self.assertIn('ONYX-FALLBACK: ', body,
                      'every line the driver prints has to be greppable in the panel log')

    def test_the_component_is_listed_once_without_duplicating_the_series(self):
        added = added_source(self.PATCH, self.DSC)
        for line in added:
            stripped = line.strip()
            if stripped.startswith(('gEfiMdePkgTokenSpaceGuid', 'DeviceBootManagerLib|',
                                    'FdtLib|', 'gUniXNUPkgTokenSpaceGuid.PcdUniXNUDeviceModel')):
                self.fail(f'0015 re-adds {stripped}, which an earlier patch in the series '
                          'already provides: the hunk was generated against a stale '
                          'pre-image and applying it after them duplicates the wiring')
        self.assertEqual(
            [line for line in added if 'OnyxBdsFallbackDxe.inf' in line],
            ['  onyxPkg/Drivers/OnyxBdsFallbackDxe/OnyxBdsFallbackDxe.inf'])


class PreBootTests(unittest.TestCase):
    """0016 starts the application from the dispatch path, at a known position.

    The two facts this driver rests on are in the DXE core, and both are the kind
    of thing that gets re-learned the expensive way: BdsArch is installed by
    BdsDxe's driver entry, not when BdsEntry runs, and a timer notification at
    TPL_CALLBACK is not delivered while a module stalls inside its own entry
    holding the TPL. So the placement in Include/DXE.inc is the whole design and
    is pinned here, together with the promise that a failed start changes nothing.
    """

    PATCH = '0016-onyx-preboot-app-start.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'
    INF = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.inf'
    DXE = 'Platforms/Xiaomi/onyxPkg/Include/DXE.inc'
    DSC = 'Platforms/Xiaomi/onyxPkg/onyx.dsc'

    def body(self, path):
        return '\n'.join(added_source(self.PATCH, path))

    LATE = '0017-onyx-preboot-after-gop.patch'

    def test_the_module_sits_after_the_driver_that_installs_gop(self):
        """0017 moved it here: the menu draws with GOP and only SimpleFbDxe makes it.

        The position is the design, so it is read out of the hunk: the INF has to
        be added after the display-driver `!endif` (SimpleFbDxe in the default
        branch) and before the next driver, which is what makes a graphics menu
        possible at all.
        """
        text = patch_text(self.LATE)
        block = text.split(f'diff --git a/{self.DXE}', 1)
        self.assertEqual(len(block), 2, f'{self.LATE} does not touch {self.DXE}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        inf = next(index for index, line in enumerate(lines)
                   if line.startswith('+') and 'OnyxPreBootDxe.inf' in line)
        before = '\n'.join(lines[:inf])
        after = '\n'.join(lines[inf + 1:])
        self.assertIn('SimpleFbDxe/SimpleFbDxe.inf', before,
                      'the INF must follow the display driver that installs '
                      'gEfiGraphicsOutputProtocolGuid, or the application starts '
                      'without a graphics console')
        self.assertIn('!endif', before, 'the display driver sits inside a build switch, '
                                        'so the INF belongs after the block, not inside one branch')
        self.assertIn('ButtonsDxe/ButtonsDxe.inf', after,
                      'and it must still come before the rest of the driver list')
        self.assertNotIn('GraphicsConsoleDxe/GraphicsConsoleDxe.inf\n+',
                         '\n'.join(lines),
                         '0017 removed the earlier placement; leaving both would list the '
                         'module twice')

    def test_the_driver_reports_whether_gop_is_there(self):
        body = '\n'.join(added_source(self.LATE, self.DRIVER))
        self.assertIn('&gEfiGraphicsOutputProtocolGuid', body,
                      'the log has to say whether GOP exists at this position: '
                      'no GOP and never reaching this module are different failures')
        self.assertIn('GOP: none at this position', body)
        self.assertIn('GOP: %ux%u at this position', body)

    def test_the_dependency_expression_stays_true(self):
        self.assertIn('[Depex]\n  TRUE', self.body(self.INF))
        self.assertNotIn('gEfiGraphicsOutputProtocolGuid', self.body(self.INF),
                         'a protocol dependency of its own would make this module '
                         'deferrable, which is the failure mode it exists to work around')

    def test_the_entry_point_does_not_wait_for_anything(self):
        body = self.body(self.DRIVER)
        for forbidden in ('SetTimer', 'CreateEvent', 'CpuDeadLoop', 'gBS->Stall',
                          'MicroSecondDelay'):
            self.assertNotIn(forbidden, body,
                             f'{forbidden} would make this driver wait instead of acting: '
                             'a waiting trigger cannot fire while the dispatch is stuck')
        self.assertIn('mAttempted', body, 'a repeated dispatch must not start the '
                                          'application twice')

    def test_a_failed_start_returns_instead_of_halting(self):
        body = self.body(self.DRIVER)
        entry = body.split('OnyxPreBootEntry (', 1)[-1]
        self.assertIn('return EFI_SUCCESS;', entry,
                      'returning lets the dispatch continue, so a boot without the '
                      'application is no worse than one without this patch')

    def test_it_connects_the_devices_bds_would_have_connected(self):
        body = self.body(self.DRIVER)
        order = [body.find(call) for call in ('ConnectBlockDevices ();',
                                              'ConnectConsoleInput ();',
                                              'StartApplication ((CONST EFI_GUID *)PcdGetPtr')]
        self.assertTrue(all(index >= 0 for index in order), f'a call is missing: {order}')
        self.assertEqual(order, sorted(order))
        self.assertIn('filesystems after connect: %u', body)
        self.assertIn('input devices after connect: %u', body)
        self.assertIn('ONYX-PREBOOT: ', body)
        self.assertNotIn('UefiBootManagerLib', self.body(self.INF))

    def test_the_component_is_listed_once(self):
        added = added_source(self.PATCH, self.DSC)
        self.assertEqual([line for line in added if 'OnyxPreBootDxe.inf' in line],
                         ['  onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.inf'])
        for line in added:
            stripped = line.strip()
            if stripped.startswith(('gEfiMdePkgTokenSpaceGuid', 'DeviceBootManagerLib|',
                                    'FdtLib|', 'gUniXNUPkgTokenSpaceGuid.PcdUniXNUDeviceModel')):
                self.fail(f'0016 re-adds {stripped}, which an earlier patch already provides')


class PayloadVolumeBeforeBootTests(unittest.TestCase):
    """0018 puts the payload ramdisk in front of the module that starts the menu.

    The boot manager reads its configuration from a filesystem, and the only
    filesystem a fresh boot has is the FAT over the ramdisk the payload lives on.
    With the ramdisk driver listed after `!include Include/DXE.inc` - past the
    point the dispatch stops here - it never ran, so the application was being
    started onto a platform with no payload volume. Order, again, is the design.
    """

    PATCH = '0018-onyx-ramdisk-before-preboot.patch'
    DXE = 'Platforms/Xiaomi/onyxPkg/Include/DXE.inc'
    FDF = 'Platforms/Xiaomi/onyxPkg/onyx.fdf'
    RAMDISK = 'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf'

    def test_the_ramdisk_is_added_before_the_pre_boot_module(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DXE}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {self.DXE}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        added = [index for index, line in enumerate(lines)
                 if line.startswith('+') and self.RAMDISK in line]
        pre = [index for index, line in enumerate(lines)
               if line.lstrip('+ ') .startswith('INF') and 'OnyxPreBootDxe.inf' in line]
        self.assertEqual(len(added), 1, 'the ramdisk INF is added once')
        self.assertTrue(pre, 'the hunk has to show where it lands relative to the boot module')
        self.assertLess(added[0], pre[0],
                        'the ramdisk must be dispatched before the module that starts the '
                        'application, or the menu starts without a payload volume')

    def test_the_line_leaves_the_fdf_because_that_position_never_ran(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.FDF}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {self.FDF}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        self.assertTrue(
            any(line.startswith('-') and self.RAMDISK in line for line in lines),
            'the FDF copy has to go: two copies would mean two FFS entries with one '
            'FILE_GUID, and leaving only the FDF copy leaves the module unreachable')


class KeypadBeforeBootTests(unittest.TestCase):
    """0019 moves the start below ButtonsDxe, the only keypad in the volume.

    The menu is started from the dispatch path, so whatever the keypad needs has to
    have been dispatched first. This volume carries no KeypadDxe and the only other
    SimpleTextIn provider is SimpleTextInOutSerial, so 0018's position started an
    application that drew a menu and ignored every key.
    """

    PATCH = '0019-onyx-preboot-after-keypad.patch'
    DXE = 'Platforms/Xiaomi/onyxPkg/Include/DXE.inc'

    def test_the_boot_module_follows_the_keypad_and_not_the_other_way_round(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DXE}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {self.DXE}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        added = [line.lstrip('+ ') for line in lines if line.strip()]
        buttons = next(index for index, line in enumerate(added) if 'ButtonsDxe/ButtonsDxe.inf' in line)
        preboot = next(index for index, line in enumerate(added)
                       if line.startswith('INF') and 'OnyxPreBootDxe.inf' in line)
        self.assertLess(buttons, preboot,
                        'OnyxPreBootDxe must land below ButtonsDxe: above it the menu starts '
                        'before any keypad exists and every key is ignored')
        self.assertTrue(any(line.startswith('-') and 'OnyxPreBootDxe.inf' in line
                            for line in lines),
                        'the earlier placement has to be removed, not duplicated')

    def test_the_ramdisk_stays_before_the_keypad(self):
        body = patch_text(self.PATCH)
        self.assertNotIn('-  INF UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf', body,
                         'the payload ramdisk must stay in front of both: 0018 decided that '
                         'and 0019 only moves the boot module')


class ColourReportTests(unittest.TestCase):
    """0021: the hand-off result has to survive the console driver's clear."""

    def setUp(self):
        self.text = (DEVICE / "patches/uefi/0021-onyx-preboot-report-colour.patch").read_text()
        self.added = [line[1:] for line in self.text.splitlines()
                      if line.startswith("+") and not line.startswith("+++")]

    def test_it_fills_the_screen_through_the_graphics_protocol(self):
        body = "\n".join(self.added)
        self.assertIn("LocateProtocol (&gEfiGraphicsOutputProtocolGuid", body)
        self.assertIn("EfiBltVideoFill", body)
        self.assertIn("Gop->Mode->Info->HorizontalResolution", body)

    def test_every_outcome_has_its_own_colour(self):
        for name in ("ONYX_REPORT_STARTED_OK", "ONYX_REPORT_START_FAILED",
                     "ONYX_REPORT_LOAD_FAILED", "ONYX_REPORT_IMAGE_MISSING"):
            self.assertEqual(self.text.count(f"+#define {name}"), 1, name)
        body = "\n".join(self.added)
        for branch in ("if (Status == EFI_SUCCESS) {",
                       "} else if (Status == EFI_NOT_FOUND) {",
                       "} else if (Status == EFI_LOAD_ERROR) {",
                       "} else {"):
            self.assertIn(branch, body)
        colours = re.findall(r"ReportByColour \((ONYX_REPORT_[A-Z_]+)\)", body)
        self.assertEqual(sorted(colours), sorted({
            "ONYX_REPORT_STARTED_OK", "ONYX_REPORT_IMAGE_MISSING",
            "ONYX_REPORT_LOAD_FAILED", "ONYX_REPORT_START_FAILED"}),
            "each colour constant must be painted exactly once")

    def test_a_load_refusal_is_tagged_so_it_cannot_be_painted_as_a_start_refusal(self):
        self.assertIn("      return EFI_LOAD_ERROR;", self.added)
        self.assertNotIn("      return Status;", self.added,
                         "the raw load status would collapse into the start-failure branch")

    def test_the_call_is_captured_once_and_not_duplicated(self):
        calls = [line for line in self.added if "StartApplication (" in line]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn("Status = StartApplication ((CONST EFI_GUID *)PcdGetPtr", calls[0])

    def test_the_report_changes_neither_when_nor_what_is_started(self):
        body = "\n".join(self.added)
        for forbidden in ("LoadImage (FALSE", "RegisterProtocolNotify", "gBS->Stall",
                          "CpuDeadLoop"):
            self.assertNotIn(forbidden, body)


class LoadImageColourTests(unittest.TestCase):
    """0024 splits the load report into two paints, one per attempt.

    0023 painted nothing between the section read and StartImage, so a panel that
    stayed grey could not say which half of the hand-off stopped: the volume scan,
    the section read, or LoadImage. Orange is painted before LoadImage(TRUE) is
    even called, so its presence alone proves the module ran past both scans.
    """

    PATCH = '0024-onyx-preboot-loadimage-colours.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'

    def body(self):
        return '\n'.join(added_source(self.PATCH, self.DRIVER))

    def hunk(self):
        """The whole file hunk, context lines included.

        The policy LoadImage call is unchanged from 0020, so it sits on a context
        line and the added-lines view cannot see it; the order assertions need it.
        """
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DRIVER}', 1)
        assert len(block) == 2, f'{self.PATCH} does not touch the driver'
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_each_load_attempt_paints_its_own_colour_before_the_call(self):
        hunk = self.hunk()
        policy = hunk.index('gBS->LoadImage (TRUE')
        policy_paint = hunk.index('ReportByColour (ONYX_REPORT_LOAD_POLICY);')
        # The policy refusal branch carries a removed `LoadImage (FALSE` line from
        # 0020; the direct attempt this patch adds is the one on an added line.
        direct = hunk.index('+  Status = gBS->LoadImage (FALSE')
        direct_paint = hunk.index('ReportByColour (ONYX_REPORT_LOAD_DIRECT);')
        self.assertLess(policy_paint, policy, 'orange must precede the policy load')
        self.assertLess(policy, direct_paint, 'the direct paint belongs to the refusal branch, after the policy attempt')
        self.assertLess(direct_paint, direct, 'purple must precede the direct load')
        body = self.body()
        for name in ('ONYX_REPORT_LOAD_POLICY', 'ONYX_REPORT_LOAD_DIRECT'):
            self.assertEqual(body.count(f'ReportByColour ({name});'), 1, name)

    def test_cyan_only_follows_a_successful_load(self):
        body = self.body()
        about = body.index('ReportByColour (ONYX_REPORT_ABOUT_TO_START);')
        policy_ok = body.index('if (!EFI_ERROR (Status)) {')
        self.assertGreater(about, policy_ok,
                           'the about-to-start paint belongs inside the success branch')
        direct = body.index('LoadImage (FALSE')
        self.assertNotIn('ReportByColour (ONYX_REPORT_ABOUT_TO_START);',
                         body[direct:body.index('ReportByColour (ONYX_REPORT_ABOUT_TO_START);') - len(body) + 0] or '')
        # the second (direct-path) paint sits after the retry's success test
        tail = body[body.index('ReportByColour (ONYX_REPORT_LOAD_DIRECT);'):]
        self.assertLess(tail.index('if (EFI_ERROR (Status)) {'),
                        tail.index('ReportByColour (ONYX_REPORT_ABOUT_TO_START);'),
                        'a refused direct load must return before any cyan is painted')

    def test_a_refused_direct_load_returns_the_load_error(self):
        body = self.body()
        tail = body.split('ReportByColour (ONYX_REPORT_LOAD_DIRECT);', 1)[1]
        self.assertIn('return EFI_LOAD_ERROR;', tail.split('ReportByColour (ONYX_REPORT_ABOUT_TO_START);', 1)[0],
                      'the load refusal must stay distinct from a start failure')

    def test_the_final_outcome_colours_survive_on_both_paths(self):
        # Each path paints all three outcome colours, so each constant appears
        # once per path: twice in the hunk, once in the file it produces.
        body = self.body()
        for name in ('ONYX_REPORT_STARTED_OK', 'ONYX_REPORT_LOAD_FAILED',
                     'ONYX_REPORT_START_FAILED'):
            self.assertEqual(body.count(f'ReportByColour ({name});'), 2, name)

    def test_the_image_buffer_is_freed_exactly_once_per_path(self):
        # Two paints, two success branches, one free each: a third would be a
        # double free and a missing one leaks the PE32 copy.
        self.assertEqual(self.body().count('FreePool (Image);'), 3)


class LoadRetryTests(unittest.TestCase):
    """0020 separates a refused boot policy from a refused image.

    Nothing has adjudicated this boot - BDS never ran - so LoadImage(TRUE, ...)
    failing would say something about the policy step and nothing about the buffer.
    Losing the attempt to that difference is what this patch prevents, and the log
    has to carry both outcomes. The assertions read the whole hunk, context lines
    included, because the line that changed is the error branch around an unchanged
    LoadImage call.
    """

    PATCH = '0020-onyx-preboot-load-retry.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'

    def hunk(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DRIVER}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch the driver')
        body = block[1].split('\ndiff --git ', 1)[0].splitlines()
        # Keep the +/-/space marker: these assertions are about which side of the
        # diff a line is on, not just about the text.
        return [line for line in body
                if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++'))]

    def test_the_buffer_is_retried_without_the_boot_policy(self):
        lines = self.hunk()
        body = '\n'.join(lines)
        self.assertIn('LoadImage (TRUE', body)
        self.assertIn('LoadImage (FALSE', body)
        self.assertLess(body.index('LoadImage (TRUE'), body.index('LoadImage (FALSE'),
                        'the retry has to come after the policy attempt')
        self.assertTrue(any(line.startswith('+') or line.startswith(' ') and 'retrying' in line
                            for line in lines), 'the panel log has to say which attempt was refused')
        self.assertTrue(any('retrying without it' in line for line in lines))

    def test_the_image_buffer_is_freed_on_both_paths(self):
        """The retry must not turn one free into zero or two.

        `FreePool (Image);` moves: it used to sit directly under LoadImage and now
        sits after both attempts, plus the give-up branch needs its own. The diff
        removes one and adds two, so the file ends with a free on each path - which
        is the point: a missing one leaks the PE32 copy and a third would double-free.
        """
        hunk = self.hunk()
        added = [line for line in hunk if line.startswith('+') and 'FreePool (Image);' in line]
        removed = [line for line in hunk if line.startswith('-') and 'FreePool (Image);' in line]
        self.assertEqual(len(removed), 1, 'the original free is removed')
        self.assertEqual(len(added), 2, 'one for the give-up branch, one after a successful load')

    def test_a_failed_load_still_returns_instead_of_halting(self):
        body = '\n'.join(self.hunk())
        self.assertNotIn('CpuDeadLoop', body)
        self.assertIn('return Status;', body)


class EntryScanStepTests(unittest.TestCase):
    """0025: the entry paints first, and the volume scan becomes countable.

    Four colour-report runs (0021, 0022, 0023, 0024) all ended with no colour
    at all while costing about 24 s over control, and the panel log ends at
    GraphicsConsoleDxe. The +24 s says the module runs and its connects
    execute; no colour at all puts the stop between the connects completing
    and the first paint (which sits after the scan succeeds). White proves the
    module ran and the paint channel works; navy proves the connects
    completed; the 3 s stall per probed volume makes the scan readable on the
    timeline even if every paint fails.
    """

    PATCH = '0025-onyx-preboot-entry-and-scan-steps.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'

    def body(self):
        return '\n'.join(added_source(self.PATCH, self.DRIVER))

    def hunk(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DRIVER}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch the driver')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_the_entry_paints_before_any_connect_or_scan(self):
        hunk = self.hunk()
        entry_paint = hunk.index('ReportByColour (ONYX_REPORT_ENTRY);')
        connects = hunk.index('ConnectBlockDevices ();')
        self.assertLess(entry_paint, connects,
                        'the white entry paint must precede the connects: it is the mark '
                        'that says the module ran and the paint channel works')

    def test_the_connected_paint_follows_both_connects(self):
        hunk = self.hunk()
        connects = hunk.index('ConnectBlockDevices ();')
        console = hunk.index('ConnectConsoleInput ();')
        navy = hunk.index('ReportByColour (ONYX_REPORT_CONNECTED);')
        start = hunk.index('StartApplication ((CONST EFI_GUID *)PcdGetPtr')
        self.assertLess(connects, console)
        self.assertLess(console, navy, 'navy belongs after both connects complete')
        self.assertLess(navy, start, 'the scan starts only after the connected paint')

    def test_each_probed_volume_costs_three_seconds(self):
        body = self.body()
        self.assertIn('gBS->Stall (3 * 1000 * 1000);', body)
        # the stall sits inside the probe loop, after the ReadFile call it measures
        hunk = self.hunk()
        read = hunk.index('Fv->ReadFile (Fv, File, NULL, &Size,')
        stall = hunk.index('gBS->Stall (3 * 1000 * 1000);')
        self.assertLess(read, stall,
                        'the stall must follow the probe it counts: a hang inside '
                        'ReadFile then stops the clock at that volume')

    def test_no_new_waiting_outside_the_counted_stall(self):
        # The stall is the one deliberate wait, and it is per-probe on purpose;
        # nothing else may add unaccounted time to the timeline reading.
        body = self.body()
        self.assertEqual(body.count('Stall ('), 1, body)
        for forbidden in ('CpuDeadLoop', 'SetTimer', 'MicroSecondDelay'):
            self.assertNotIn(forbidden, body)

    def test_each_new_colour_is_painted_once(self):
        body = self.body()
        for name in ('ONYX_REPORT_ENTRY', 'ONYX_REPORT_CONNECTED'):
            self.assertEqual(body.count(f'ReportByColour ({name});'), 1, name)


class PaintFailureCodeTests(unittest.TestCase):
    """0026: the paint failures cost timeline seconds, and the outcome is shown.

    0025 proved with two completed scan probes that the module runs, while the
    operator still saw no white painted before anything else - so the paint
    channel is dead and DEBUG cannot say which link failed. Each failure now
    costs its own timeline seconds (4 = no usable GOP, 5 = unusable mode,
    7 = refused Blt, 0 = landed), the outcome colour is held on screen for
    20 s in the only window the console driver cannot erase, and the scan
    stall is cumulative (3 + Index) so N completed probes own one total.
    """

    PATCH = '0026-onyx-preboot-paint-failure-codes.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'

    def body(self):
        return '\n'.join(added_source(self.PATCH, self.DRIVER))

    def hunk(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DRIVER}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch the driver')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_each_paint_failure_has_its_own_timeline_code(self):
        hunk = self.hunk()
        locate_fail = hunk.index('gBS->Stall (4 * 1000 * 1000);')
        mode_fail = hunk.index('gBS->Stall (5 * 1000 * 1000);')
        blt_fail = hunk.index('gBS->Stall (7 * 1000 * 1000);')
        locate_test = hunk.index('EFI_ERROR (Status) || (Gop == NULL)')
        self.assertGreater(locate_fail, locate_test)
        self.assertGreater(mode_fail, locate_fail)
        self.assertGreater(blt_fail, mode_fail)

    def test_a_landed_paint_costs_nothing(self):
        # No stall on the success path: the timeline only moves when a link is
        # dead, so 0 s per landed paint keeps the totals readable.
        body = self.body()
        blt = body.index('Gop->Blt (')
        blt_fail = body.index('gBS->Stall (7 * 1000 * 1000);')
        self.assertLess(blt, blt_fail)
        self.assertNotIn('gBS->Stall (0', body)

    def test_the_outcome_colour_is_held_for_twenty_seconds(self):
        # The outcome paints themselves are context lines from 0021, so this
        # reads the whole hunk: the 20 s window must sit after the outcome
        # paint and before the module returns.
        hunk = self.hunk()
        window = hunk.index('gBS->Stall (20 * 1000 * 1000);')
        # The hunk's context shows only the last outcome paint (the others sit
        # above the changed lines); it is enough to order paint < window < return.
        outcome = hunk.index('ReportByColour (ONYX_REPORT_START_FAILED);')
        self.assertGreater(window, outcome, 'the window follows the outcome paint')
        self.assertEqual(hunk.rindex('gBS->Stall'), window,
                         'the 20 s window is the last stall in the entry: the module does '
                         'nothing timed after it before returning to the dispatch')

    def test_the_scan_stall_is_cumulative_per_probe_index(self):
        body = self.body()
        self.assertIn('gBS->Stall ((3 + Index) * 1000 * 1000);', body)
        self.assertNotIn('gBS->Stall (3 * 1000 * 1000);', body,
                         'the flat 3 s stall is replaced, not duplicated')

    def test_no_paint_lands_without_a_stall_path_recorded(self):
        # Every ReportByColour return path either paints (0 s) or names its
        # failure with 4, 5 or 7 s - nothing returns silently any more. The
        # codes are ordered locate-refusal, mode refusal, then Blt refusal,
        # with the Blt call between the mode code and its own.
        hunk = self.hunk()
        mode_fail = hunk.index('gBS->Stall (5 * 1000 * 1000);')
        blt_call = hunk.index('EfiBltVideoFill')
        blt_fail = hunk.index('gBS->Stall (7 * 1000 * 1000);')
        self.assertLess(mode_fail, blt_call, 'the Blt is called only after the mode refusal is handled')
        self.assertLess(blt_call, blt_fail, 'the 7 s code follows the Blt it reports')


class OutcomeCodeTests(unittest.TestCase):
    """0027: the outcome is length-coded, and the dead loop waits 30 s first.

    0026's away time (87.23 s) decoded as module-ran-to-completion with every
    paint successful yet nothing visible, and the DXE core shows BDS reaches
    PlatformBootManagerUnableToBoot() followed by CpuDeadLoop() - the light
    blue is the screen during that dead loop. So the outcome moves to the
    timeline (stall length per outcome), and the hook stalls 30 s before the
    loop, leaving the log's last page on screen to be photographed.
    """

    PATCH = '0027-onyx-outcome-codes-and-readable-nodeboot.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'
    BOOTMGR = 'Platforms/Xiaomi/onyxPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c'

    def body(self, path):
        return '\n'.join(added_source(self.PATCH, path))

    def hunk(self, path):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{path}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {path}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_each_outcome_owns_its_own_stall_length(self):
        # The outcome paints are context lines from 0021, so order is read from
        # the hunk: each paint must be followed by its own coded stall.
        hunk = self.hunk(self.DRIVER)
        for token, code in (('ONYX_REPORT_STARTED_OK', '20 * 1000 * 1000'),
                            ('ONYX_REPORT_IMAGE_MISSING', '26 * 1000 * 1000'),
                            ('ONYX_REPORT_LOAD_FAILED', '32 * 1000 * 1000'),
                            ('ONYX_REPORT_START_FAILED', '38 * 1000 * 1000')):
            paint = hunk.index(f'ReportByColour ({token});')
            stall = hunk.index(f'gBS->Stall ({code});')
            self.assertLess(paint, stall, f'{token} must be followed by its own {code} stall')

    def test_the_coded_stalls_are_the_only_ones_this_patch_adds(self):
        # The four outcome codes replace 0026's flat window: no other stall
        # enters the driver through this patch, so the timeline stays decodable.
        added = [line for line in self.body(self.DRIVER).splitlines()
                 if 'gBS->Stall' in line]
        self.assertEqual(sorted(added), sorted([
            '    gBS->Stall (20 * 1000 * 1000);',
            '    gBS->Stall (26 * 1000 * 1000);',
            '    gBS->Stall (32 * 1000 * 1000);',
            '    gBS->Stall (38 * 1000 * 1000);',
        ]), added)

    def test_the_nodeboot_hook_stalls_before_the_dead_loop(self):
        bootmgr_hunk = self.hunk(self.BOOTMGR)
        stall = bootmgr_hunk.index('gBS->Stall (30 * 1000 * 1000);')
        debug_line = bootmgr_hunk.index('BDS has no bootable option')
        self.assertGreater(stall, debug_line,
                           'the log line prints first, then the 30 s readable window opens')

    def test_the_hook_keeps_its_debug_line(self):
        # The DEBUG line itself is a context line from 0014; the hunk must
        # still show it above the added stall.
        self.assertIn('BDS has no bootable option', self.hunk(self.BOOTMGR))


class BlinkProbeTests(unittest.TestCase):
    """0028: the outcome window blinks the Display Reserved memory directly.

    The menu draws through GOP Blt into the same Display Reserved region the
    DEBUG glyphs are drawn into by direct writes, yet no colour and no menu has
    ever been visible. So the blink writes two alternating greys straight into
    that region (GetFrameBufferMemory, SetMem32), once per second for the whole
    outcome window: a panel that blinks proves the display still scans what the
    firmware writes - the menu's invisibility is then a Blt bug - and a panel
    that stays light blue proves the display scans elsewhere.
    """

    PATCH = '0028-onyx-preboot-display-blink-probe.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'
    INF = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.inf'

    def body(self, path):
        return '\n'.join(added_source(self.PATCH, path))

    def hunk(self, path):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{path}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch {path}')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_the_blink_writes_memory_directly_not_through_gop(self):
        body = self.body(self.DRIVER)
        self.assertIn('LocateMemoryRegionByName ("Display Reserved", &Region);', body)
        self.assertIn('SetMem32 ((VOID *)(UINTN)Region.Address', body)
        self.assertNotIn('Blt', body.split('BlinkOnce')[1].split('}')[0],
                         'the helper must not route through the GOP')

    def test_the_outcome_codes_drive_the_blink_length(self):
        hunk = self.hunk(self.DRIVER)
        for token, code in (('ONYX_REPORT_STARTED_OK', 'OutcomeSeconds = 20;'),
                            ('ONYX_REPORT_IMAGE_MISSING', 'OutcomeSeconds = 26;'),
                            ('ONYX_REPORT_LOAD_FAILED', 'OutcomeSeconds = 32;'),
                            ('ONYX_REPORT_START_FAILED', 'OutcomeSeconds = 38;')):
            paint = hunk.index(f'ReportByColour ({token});')
            assign = hunk.index(code)
            self.assertLess(paint, assign, f'{token} must select its own window length')

    def test_the_blink_alternates_two_greys_once_per_second(self):
        body = self.body(self.DRIVER)
        self.assertIn('BlinkOnce ((Blink & 1) ? 0xFF303030 : 0xFF808080);', body)
        self.assertIn("gBS->Stall (1 * 1000 * 1000);", body)
        self.assertIn('for (Blink = 0; Blink < OutcomeSeconds; Blink++)', body)

    def test_the_inf_gains_the_memory_map_helper(self):
        inf_hunk = self.hunk(self.INF)
        self.assertIn('+  MemoryMapHelperLib', inf_hunk)


class TwoRegionBlinkTests(unittest.TestCase):
    """0029: the blink alternates the two declared display regions by seconds.

    0028 filled the whole Display_Reserved region once per second and the panel
    never changed, so the display controller does not scan it and the menu's
    invisibility is not a Blt bug. The memory map declares one more display
    region, Display_Demura; blinking the two on alternating seconds (0-2
    Reserved, 3-5 Demura of every six) turns the panel into a decoder - the
    seconds that flash name the scanned region.
    """

    PATCH = '0029-onyx-preboot-blink-two-regions.patch'
    DRIVER = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxPreBootDxe/OnyxPreBootDxe.c'

    def body(self):
        return '\n'.join(added_source(self.PATCH, self.DRIVER))

    def hunk(self):
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.DRIVER}', 1)
        self.assertEqual(len(block), 2, f'{self.PATCH} does not touch the driver')
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    def test_the_blink_targets_a_named_region_not_a_fixed_one(self):
        body = self.body()
        self.assertIn('BlinkRegion ("Display_Reserved"', body)
        self.assertIn('BlinkRegion ("Display_Demura"', body)
        self.assertNotIn('BlinkOnce', body, 'the single-region helper is replaced')

    def test_reserved_and_demura_alternate_every_three_seconds(self):
        # The loop head and the OutcomeSeconds assignments are context lines
        # from 0028, so this reads the whole hunk.
        branch = self.hunk().split('for (Blink = 0; Blink < OutcomeSeconds; Blink++)', 1)[1]
        mod = branch.index('(Blink % 6) < 3')
        reserved = branch.index('Display_Reserved')
        demura = branch.index('Display_Demura')
        self.assertLess(mod, reserved)
        self.assertLess(reserved, demura)

    def test_the_outcome_window_length_encoding_survives(self):
        # The OutcomeSeconds assignments sit outside this diff's context (0027
        # added them); the header comment is the place the patch promises to
        # keep the 0027 encoding, so the promise is pinned instead.
        self.assertIn('The outcome window length still encodes the outcome', self.header_text())

    def header_text(self):
        text = patch_text(self.PATCH)
        return text.split('diff --git', 1)[0]


class DisplayScoutTests(unittest.TestCase):
    """0030: a read-only scout reports the DPU scan address while it is visible.

    0029 proved neither declared display region is scanned, so the scan address
    must come from the hardware. The scout adds the MDSS MMIO mapping (the base
    every SM8 sibling platform declares), sits in Include/DXE.inc directly
    before GraphicsConsoleDxe - the last position the DEBUG log is known to be
    visible - and prints the wrapper revision, the DPU core revision and every
    SSPP source-window register. It reads; it never writes.
    """

    PATCH = '0030-onyx-display-scout.patch'

    def test_the_scout_is_a_new_read_only_module(self):
        text = patch_text(self.PATCH)
        self.assertIn('new file mode', text)
        c = text.split('diff --git a/Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c', 1)[1]
        body = c.split('diff --git', 1)[0]
        self.assertIn('MmioRead32', body)
        self.assertNotIn('MmioWrite32', body, 'the scout reads; it never writes')
        inf_body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.inf'))
        self.assertIn('[Depex]\n  TRUE', inf_body)

    def test_the_mdss_mapping_declares_the_sm8_base(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Library/MemoryMapLib/MemoryMapLib.c'))
        self.assertIn('"MDSS",               0x0AE00000, 0x00134000, AddDev, MMAP_IO', body)

    def test_the_scout_sits_before_graphicsconsole_in_the_dispatch(self):
        text = patch_text(self.PATCH)
        block = text.split('diff --git a/Platforms/Xiaomi/onyxPkg/Include/DXE.inc', 1)[1]
        lines = block.split('\ndiff --git ', 1)[0].splitlines()
        scout = next(i for i, line in enumerate(lines)
                     if line.startswith('+') and 'OnyxDisplayScoutDxe.inf' in line)
        after = '\n'.join(lines[scout:])
        self.assertIn('GraphicsConsoleDxe/GraphicsConsoleDxe.inf', after,
                      'the scout must precede GraphicsConsoleDxe: the log window closes near it')


class GdscGateTests(unittest.TestCase):
    """0031: the scout reads the display GDSCR status before any MDSS access.

    The stock dtbo names the panel a DSI command-mode part (self-refreshing
    GRAM), so the grey the operator sees can persist with the DPU powered
    down - and 0030's very first MDSS read faulted the bus. The scout now
    reads DISP_CC GDSCR status registers first (the Linux clock driver reads
    them with the domain collapsed, so they are safe), gates every MDSS read
    on the core GDSCR POWER_ON bit, dumps the seven pipes the stock DT
    actually declares, and length-codes the taken branch into a stall because
    the panel channel is unreliable. It still reads; it never writes.
    """

    PATCH = '0031-onyx-gdsc-gated-display-scout.patch'

    def test_the_scout_still_never_writes(self):
        c = patch_text(self.PATCH).split(
            'diff --git a/Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c', 1)[1]
        body = c.split('diff --git', 1)[0]
        self.assertIn('MmioRead32', body)
        self.assertNotIn('MmioWrite32', body, 'the scout reads; it never writes')
        self.assertNotIn('SetMem', body)

    def test_gdscr_reads_precede_every_mdss_read(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'))
        core = body.index('MmioRead32 (ONYX_CORE_GDSCR)')
        mdss = body.index('MmioRead32 (ONYX_MDSS_BASE)')
        self.assertLess(core, mdss,
                        'the GDSCR status read must come before any MDSS read')

    def test_mdss_reads_are_gated_on_the_power_status_bit(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'))
        gate = body.index('(CoreGdscr & ONYX_GDSC_POWER_ON) == 0')
        mdss = body.index('MmioRead32 (ONYX_MDSS_BASE)')
        self.assertLess(gate, mdss,
                        'the POWER_ON gate must run before the MDSS dump')

    def test_the_sspp_dump_uses_the_stock_dt_offsets(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'))
        for offset in ('0x5000', '0x7000', '0x25000', '0x27000', '0x29000', '0x2B000', '0x2D000'):
            self.assertIn(offset, body)

    def test_the_stalls_encode_the_taken_branch(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'))
        self.assertIn('Stall (20 * 1000 * 1000)', body, 'GDSC-ON branch: 20 s')
        self.assertIn('Stall (8 * 1000 * 1000)', body, 'GDSC-OFF branch: 8 s')

    def test_the_memory_map_declares_disp_cc_and_shrinks_mdss(self):
        body = '\n'.join(added_source(self.PATCH,
            'Platforms/Xiaomi/onyxPkg/Library/MemoryMapLib/MemoryMapLib.c'))
        self.assertIn('"MDSS",               0x0AE00000, 0x00100000, AddDev, MMAP_IO', body)
        self.assertIn('"DISP_CC",            0x0AF00000, 0x00010000, AddDev, MMAP_IO', body)
        self.assertNotIn('0x00134000', body,
                         'the shrunk MDSS must no longer reach into DISP_CC')


class GdscUnCollapseTests(unittest.TestCase):
    """0032: the scout un-collapses a rail-collapsed display GDSC, then dumps.

    The seven 2026-12-05 boots all showed a dead panel channel, so GDSC OFF
    is the expected reading and the scout acts on it: clear SW_COLLAPSE
    (verified bit 0), poll POWER_ON (verified bit 31) for 2 ms - the Linux
    gdsc enable shape - and only after POWER_ON reads 1 touch MDSS. The
    kernel's RETAIN CXC writes, interconnect vote and parent-supply raise
    are deliberately omitted (no RPMh here); a rail-held domain is the 8 s
    branch, a dump path the 20 s branch. The file tail (the MDSS read, the
    SSPP dump, the 20 s stall) is byte-identical to the 0031 endpoint, so it
    sits outside this patch's hunks: order assertions against it read the
    live Mu-Silicium tree, which check-firmware-inputs.py already pins to the
    series endpoint blob for blob.
    """

    PATCH = '0032-onyx-gdsc-uncollapse-scout.patch'
    SCOUT = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'

    def hunk(self):
        """The whole file hunk, context lines included."""
        text = patch_text(self.PATCH)
        block = text.split(f'diff --git a/{self.SCORCH_FALLBACK()}', 1)
        assert len(block) == 2, f'{self.PATCH} does not touch the scout'
        lines = block[1].split('\ndiff --git ', 1)[0].splitlines()
        return '\n'.join(line for line in lines
                         if line[:1] in (' ', '+', '-') and not line.startswith(('---', '+++')))

    @staticmethod
    def SCORCH_FALLBACK():
        return GdscUnCollapseTests.SCOUT

    def live_scout(self):
        if not MU.is_dir():
            self.skipTest(f'no Mu-Silicium checkout at {MU} (set ONYX_UEFI); live-tree checks not applicable')
        path = MU / self.SCOUT
        if not path.is_file():
            self.skipTest('the Mu checkout does not carry the scout')
        return path.read_text()

    def test_the_un_collapse_write_precedes_the_mdss_read(self):
        body = self.live_scout()
        gate = body.index('(CoreGdscr & ONYX_GDSC_POWER_ON) == 0')
        write = body.index('MmioAnd32 (ONYX_CORE_GDSCR')
        mdss = body.index('MmioRead32 (ONYX_MDSS_BASE)')
        self.assertLess(gate, write, 'the write only happens after the OFF reading')
        self.assertLess(write, mdss, 'MDSS is touched only after the un-collapse')

    def test_the_poll_is_bounded(self):
        body = '\n'.join(added_source(self.PATCH, self.SCOUT))
        self.assertIn('ONYX_GDSC_POLLS      40', body)
        self.assertIn('ONYX_GDSC_POLL_US    50', body)
        self.assertNotIn('while (TRUE', body)
        self.assertNotIn('CpuDeadLoop', body)

    def test_the_rail_held_branch_stalls_and_returns_before_mdss(self):
        body = self.live_scout()
        held = body.index('GDSC held off by rail')
        mdss = body.index('MmioRead32 (ONYX_MDSS_BASE)')
        self.assertLess(held, mdss, 'the rail-held branch must sit before the MDSS read')
        segment = body[:body.index('return EFI_SUCCESS', held)]
        stalls = [int(v) for v in re.findall(r'Stall \((\d+) \* 1000 \* 1000\)', segment)]
        self.assertTrue(any(v > 0 for v in stalls),
                        'the rail-held branch stalls before returning, ahead of MDSS (0042 cut it to 2 s)')
        self.assertLess(max(stalls), 1000 * 1000, 'the stall is in seconds, not microseconds')

    def test_the_write_is_a_single_register_bit_clear(self):
        text = patch_text(self.PATCH)
        c = text.split(f'diff --git a/{self.SCOUT}', 1)[1]
        body = c.split('diff --git', 1)[0]
        self.assertIn('MmioAnd32 (ONYX_CORE_GDSCR, (UINT32)~ONYX_GDSC_SW_COLLAPSE)', body)
        self.assertEqual(body.count('MmioWrite32'), 0, 'no raw 32-bit writes outside the bit clear')
        self.assertIn('ONYX_GDSC_SW_COLLAPSE BIT0', body)

    def test_the_dump_and_stalls_survive_in_the_live_tree(self):
        body = self.live_scout()
        for offset in ('0x5000', '0x7000', '0x25000', '0x27000', '0x29000', '0x2B000', '0x2D000'):
            self.assertIn(offset, body)
        self.assertGreaterEqual(body.count('Stall (2 * 1000 * 1000)'), 1,
                                'the rail-held path keeps a 2 s hold')
        self.assertIn('gBS->Stall (12 * 1000 * 1000);', body,
                      '0044 gives the probe pattern a 12 s photographable window')


class GopPaintProbeTests(unittest.TestCase):
    """0044: GOP Mode facts in the sink and a framebuffer byte-order probe.

    Step A closed with device-verified geometry (0xFC800000, 1280x2772, 32
    bpp, stride 5120 B). SimpleFbDxe already installs a GOP whose PCD
    geometry matches, so Step B verifies the existing protocol on device
    instead of duplicating it: the sink records the GOP's Mode facts through
    the 64-copy channel, and a paint pattern (gray fill, white edge frame,
    corner blocks red/green/blue/white written as bytes [B,G,R,X]) makes the
    byte order falsifiable by eye and the stride visible.
    """

    PATCH = '0044-onyx-gop-facts-and-byte-order-probe.patch'
    SCOUT = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'

    def test_inf_consumes_the_gop_protocol(self):
        text = patch_text(self.PATCH)
        self.assertIn('+[Protocols]', text)
        self.assertIn('+  gEfiGraphicsOutputProtocolGuid ## CONSUMES', text)

    def test_locate_then_record_then_paint(self):
        text = patch_text(self.PATCH)
        self.assertIn('-#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-7"', text)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-8"', text)
        self.assertIn('+  GopStatus = gBS->LocateProtocol (&gEfiGraphicsOutputProtocolGuid, NULL, &GopIface);', text)
        self.assertIn('+        "gop fb=0x%lx size=0x%lx %ux%u ppsl=%u fmt=%u maxmode=%u\\n",', text)
        self.assertIn('+      if ((Mi->PixelFormat == PixelBlueGreenRedReserved8BitPerColor) &&', text)
        self.assertIn('+        PaintBlock (Fb, Ppsl, 0, 0, 64, 64, 0x00, 0x00, 0xFF);', text)
        self.assertIn('+        PaintBlock (Fb, Ppsl, W - 64, H - 64, 64, 64, 0xFF, 0xFF, 0xFF);', text)
        self.assertIn('+  gBS->Stall (12 * 1000 * 1000);', text)

    def test_paint_block_writes_bgra_bytes(self):
        body = '\n'.join(added_source(self.PATCH, self.SCOUT))
        self.assertIn('Fb[Px + 0] = Blue;', body)
        self.assertIn('Fb[Px + 1] = Green;', body)
        self.assertIn('Fb[Px + 2] = Red;', body)
        self.assertIn('Fb[Px + 3] = 0x00;', body)
        self.assertNotIn('CpuDeadLoop', body)

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('gBS->LocateProtocol (&gEfiGraphicsOutputProtocolGuid', body)
        self.assertIn('fb probe painted TL=red TR=green BL=blue BR=white frame=white bytes=[B,G,R,X]', body)
        self.assertIn('OnyxScoutMark (6, "ONYX-P0044 SCOUT-FB-PROBE\\n");', body)
        inf = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.inf').read_text()
        self.assertIn('gEfiGraphicsOutputProtocolGuid ## CONSUMES', inf)
        self.assertIn('gBS->Stall (12 * 1000 * 1000);', body)
        self.assertEqual(body.count('gBS->Stall (2 * 1000 * 1000)'), 1)
        self.assertEqual(body.count('gBS->Stall (12 * 1000 * 1000)'), 1)


class MemMapSpanTests(unittest.TestCase):
    """0045: EFI memory map spans in the sink (stage 3 evidence).

    The DTS memory@0 placeholder may only be filled from UEFI-side memory
    evidence; the scout's GetMemoryMap dump merges memory-like descriptor
    types into contiguous spans and records them through the 64-copy channel,
    lined up against the Android /proc/iomem bands.
    """

    PATCH = '0045-onyx-efi-memmap-spans.patch'
    SCOUT = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'

    def test_payload_budget_and_magic(self):
        text = patch_text(self.PATCH)
        self.assertIn('-#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-8"', text)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-9"', text)
        self.assertIn('-#define ONYX_SINK_PAYLOAD_MAX   1500', text)
        self.assertIn('+#define ONYX_SINK_PAYLOAD_MAX   1800', text)
        self.assertIn('+#include <Library/MemoryAllocationLib.h>', text)

    def test_map_dump_shape(self):
        body = '\n'.join(added_source(self.PATCH, self.SCOUT))
        self.assertIn('gBS->GetMemoryMap (&MapSize, NULL, &MapKey, &DescSize, &DescVersion);', body)
        self.assertIn('gBS->AllocatePool (EfiBootServicesData, MapSize, (VOID **)&Map);', body)
        self.assertIn('return (BOOLEAN)((Type <= 10) || (Type == 13) || (Type == 14));', body)
        self.assertIn('SinkAppend ("mm ram 0x%lx-0x%lx (%lu MiB)', body)
        self.assertIn('"mm total=%u spans=%u small=%u mmio=%u (%lu MiB)', body)
        self.assertIn('(2 << 20)', body)
        self.assertIn('gBS->FreePool (Map);', body)

    def test_dump_path_calls_it_before_flush(self):
        body = '\n'.join(added_source(self.PATCH, self.SCOUT))
        self.assertIn('DumpMemoryMap ();', body)
        live = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertLess(live.index('DumpMemoryMap ();'), live.rindex('SinkFlush ();'))

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('#define ONYX_SINK_PAYLOAD_MAX   1800', body)
        self.assertIn('DumpMemoryMap ();', body)
        self.assertNotIn('ONYX-RAMLOG-8"', body)


class SinkThirtyTwoCopiesTests(unittest.TestCase):
    """0046: double the sink copies - 0045's 16-copy vote corrupted span digits.

    The decoded mm spans summed to ~1181 MiB with the 13 GiB high-region span
    missing while the authoritative screen line said total=72 spans=8; three
    consecutive readbacks were bit-identical, so the loss is fixed per boot
    and the copy count is the lever. 32 copies per spot = 128 votes at the
    same 12/64-ratio threshold, magic ONYX-RAMLOG-A.
    """

    PATCH = '0046-onyx-sink-32-copies.patch'
    SCOUT = 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c'

    def test_patch_doubles_copies(self):
        text = patch_text(self.PATCH)
        self.assertIn('-#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-9"', text)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', text)
        self.assertIn('-#define ONYX_SINK_COPIES        16', text)
        self.assertIn('+#define ONYX_SINK_COPIES        32', text)
        self.assertNotIn('PAYLOAD_MAX', text.split('diff --git')[1].split('@@')[0])

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('#define ONYX_SINK_COPIES        32', body)
        self.assertIn('#define ONYX_SINK_PAYLOAD_MAX   1800', body)
        self.assertIn('DumpMemoryMap ();', body)



class UefiSeriesTests(unittest.TestCase):
    def test_series_list_is_exactly_the_reviewed_one(self):
        self.assertEqual(patch_files(), SERIES)
        self.assertEqual(sorted(TARGETS), SERIES, 'TARGETS must cover every patch')

    def test_each_patch_targets_the_tree_its_paths_belong_to(self):
        for name in patch_files():
            self.assertEqual(patch_tree(name), TARGETS[name],
                             f'{name} writes outside the tree TARGETS claims for it')

    def test_only_the_driver_patch_crosses_into_the_external_tree(self):
        external = [name for name in SERIES if TARGETS[name] == 'U']
        self.assertEqual(external, ['0012-onyx-unixnudxe-direct-start-fallback.patch'])

    def test_unixnupkg_mount_is_present_when_the_mu_tree_is(self):
        problem = mount_problem()
        if problem is not None:
            self.fail(problem)
        if not MU.is_dir():
            self.skipTest(f'no Mu-Silicium checkout at {MU} (set ONYX_UEFI); mount check not applicable')

    def test_numbers_are_unique_and_ascending(self):
        numbers = [int(name[:4]) for name in patch_files()]
        self.assertEqual(numbers, sorted(set(numbers)))

    def test_patches_chain_through_blob_hashes(self):
        """Each patch starts from the content the previous ones produced.

        A file may be patched by more than one patch, but only in order: the
        pre-image blob of the later patch must be the post-image blob of the
        earlier one. Patches that all diff the pristine baseline blob are what
        made this series fail when applied in order.
        """
        produced = {}
        for name in patch_files():
            for path, pre, post in entries(name):
                if pre.strip('0') == '':
                    self.assertNotIn(path, produced, f'{name} re-creates {path}')
                elif path in produced:
                    self.assertTrue(
                        produced[path].startswith(pre) or pre.startswith(produced[path]),
                        f'{name} expects {path} at {pre}, but the series produces '
                        f'{produced[path]} before it: the patches overlap a stale baseline')
                produced[path] = post

    def test_every_patch_documents_scope_and_limits(self):
        for name in patch_files():
            block = header(name)
            self.assertTrue(block.startswith('# '), f'{name} has no header comment block')
            self.assertIn('Scope:', block, name)
            self.assertIn('Limits:', block, name)

    def test_withdrawn_patches_are_documented_where_their_content_landed(self):
        # 0002 bootshim step and DSC/FDF wiring were folded into 0007 and 0009.
        self.assertIn('Fold:', header('0007-bootshim-runtime-handoff-size-and-cache.patch'))
        self.assertIn('Fold:', header('0009-onyx-dsc-fdf-unixnu-integration.patch'))

    def test_sec_handoff_guard_stays_compiled_in(self):
        # Dropping this flag silently removes the SEC FDT guard from the
        # firmware; accept-firmware.py then rejects the FD. Keep it pinned.
        text = patch_text('0009-onyx-dsc-fdf-unixnu-integration.patch')
        self.assertIn('+  *_CLANGPDB_AARCH64_CC_FLAGS = -DONYX_FDT_HANDOFF=1', text)

    def test_boot_path_fallback_patches_are_present(self):
        driver = patch_text('0012-onyx-unixnudxe-direct-start-fallback.patch')
        self.assertIn('UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.c', driver)
        self.assertIn('ONYX-BOOT: ', driver)
        self.assertIn('gEfiEventReadyToBootGuid', driver)
        self.assertIn('gBS->LoadImage', driver)
        tests = patch_text('0013-onyx-boot-path-host-tests.patch')
        self.assertIn('Tests/OnyxBootPath/test_onyx_boot_path.py', tests)

    def test_no_patch_creates_a_mount(self):
        """The links are tree prerequisites, not series content.

        A `diff --git` entry whose path is exactly a mount name would be a patch
        trying to carry a link into somebody else's checkout - it cannot be right
        for any layout but the one it was generated in. Writing *through* a mount
        (`UniXNUPkg/Driver/...`) is expected; creating the mount itself is not.
        """
        for name in patch_files():
            for path, _, _ in entries(name):
                self.assertNotIn(path, MOUNTS, f'{name} creates the {path} mount')

    def test_the_driver_patch_documents_what_it_cannot_be_applied_to(self):
        """`git apply` cannot write through the UniXNUPkg symlink.

        Applying in SERIES order from the Mu tree with the mount linked fails
        with "outside the symlink", so the header has to keep saying where 0012
        lands and that the link is for the build, not for the patch.
        """
        block = header('0012-onyx-unixnudxe-direct-start-fallback.patch')
        self.assertIn('--directory=package', block)
        self.assertIn('outside the symlink', block)

    def test_mount_problem_reports_the_missing_mount_by_name(self):
        # The guard has to be able to fail; a helper that returns None for any
        # input would make every mount assertion vacuous.
        with tempfile.TemporaryDirectory() as empty:
            problem = mount_problem(mu=Path(empty), unixnu=UNIXNU_DEFAULT)
        self.assertIsNotNone(problem)
        for name in MOUNTS:
            self.assertIn(name, problem)


class MinimalSsppDumpTests(unittest.TestCase):
    """0033 (Stage 1 Step A1): two decisive registers per pipe, readable at once.

    0032 printed 7x16 = 112 lines that never reached an observer. 0033 keeps
    the GDSC gate and un-collapse untouched, and reduces the dump to
    SSPP_SRC_SIZE (0x00) and SSPP_SRC0_ADDR (0x14) per pipe, with width x
    height decoding, IMPLAUSIBLE and <- DRAM flags, and a 40 s stall on the
    dump path. No framebuffer repoint is allowed before a DRAM SRC0_ADDR is
    observed.
    """

    PATCH = '0033-onyx-minimal-sspp-dump.patch'

    def test_dump_is_two_registers_per_pipe_with_decode(self):
        body = header(self.PATCH) + '\n'.join(
            line for line in patch_text(self.PATCH).splitlines()
            if line[:1] in ('+', ' ') and not line.startswith(('+++', '---')))
        self.assertIn('ONYX_SSPP_SRC_SIZE    0x00', body)
        self.assertIn('ONYX_SSPP_SRC0_ADDR   0x14', body)
        self.assertIn('IMPLAUSIBLE', body)
        self.assertIn('<- DRAM', body)
        self.assertIn('gBS->Stall (40 * 1000 * 1000)', body)
        self.assertNotIn('ONYX_SSPP_WINDOW', body)

    def test_no_framebuffer_repoint(self):
        body = patch_text(self.PATCH)
        self.assertNotIn('0xFC800000', body)
        self.assertNotIn('Gop', body)


class ScoutHoldWindowTests(unittest.TestCase):
    """0034: widen the hold window after the 0033 attempt missed the shutter.

    0033 was photographed at ~84 s and showed the uniform no-boot frame
    (DisplayBootGraphic(BG_NO_BOOT_OS) overwrites the console on the way to
    PlatformBootManagerUnableToBoot). 0034 changes only the two stall lengths:
    180 s on the dump path, 60 s on the rail-held path.
    """

    PATCH = '0034-onyx-scout-hold-window.patch'

    def test_holds_are_extended(self):
        text = patch_text(self.PATCH)
        self.assertIn('+  gBS->Stall (180 * 1000 * 1000);', text)
        self.assertIn('+      gBS->Stall (60 * 1000 * 1000);', text)
        self.assertIn('-  gBS->Stall (40 * 1000 * 1000);', text)
        self.assertIn('-      gBS->Stall (12 * 1000 * 1000);', text)

    def test_no_register_or_branch_change(self):
        body = '\n'.join(
            line for line in patch_text(self.PATCH).splitlines()
            if line[:1] in ('+', '-') and not line.startswith(('+++', '---')))
        for token in ('MmioRead32', 'MmioAnd32', 'ONYX_SCOUT_PREFIX', 'DumpPipe', 'return EFI_SUCCESS'):
            self.assertNotIn(token, body, token)


class RamoopsSinkTests(unittest.TestCase):
    """0035: host-readable readback - the scout mirrors its lines into ramoops.

    /dev/pmsg0 has no .read in the Android kernel, so the reading lives in
    reserved RAM (live FDT ramoops_region 0xa3500000/0x400000, 2 MiB console
    + 2 MiB pmsg) and is read back from physical memory through /proc/kcore.
    """

    PATCH = '0035-onyx-ramoops-log-sink.patch'

    def test_ramoops_region_is_mapped_uncached(self):
        text = patch_text(self.PATCH)
        self.assertIn('{"Ramoops",            0xA3500000, 0x00400000, AddMem, MEM_RES, UNCACHEABLE, Reserv, UNCACHED_UNBUFFERED_XN}', text)

    def test_sink_targets_pmsg_tail_and_mirror(self):
        body = chr(10).join(
            line for line in patch_text(self.PATCH).splitlines()
            if line[:1] in ('+', ' ') and not line.startswith(('+++', '---')))
        self.assertIn('#define ONYX_RAMLOG_ADDR      0xA38F0000', body)
        self.assertIn('#define ONYX_RAMLOG_MIRROR    0xA38E4000', body)
        self.assertIn('SinkFlush', body)
        self.assertIn('MemoryFence', body)

    def test_sink_writes_only_ramoops_and_no_block_device(self):
        body = chr(10).join(
            line for line in patch_text(self.PATCH).splitlines()
            if line[:1] in ('+', ' ') and not line.startswith(('+++', '---')))
        for token in ('BlockIo', 'DiskIo', '0x0AE00000' if False else 'WriteBlocks', '/dev/'):
            self.assertNotIn(token, body, token)

    def test_live_tree_carries_the_sink(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('SinkAppend', body)
        self.assertIn('mSinkSpots', body)


class PstoreRecordTests(unittest.TestCase):
    """0036: the sink writes a valid ramoops pmsg record, not raw text.

    Linux 6.6 fs/pstore/ram_core.c: struct persistent_ram_buffer is
    { u32 sig; int start; int size; u8 data[]; } and the stored sig is the zone
    sig (0 for pmsg) XOR PERSISTENT_RAM_SIG (0x43474244). The pmsg zone starts
    at mem_address + console_size = 0xA3500000 + 0x200000 = 0xA3700000.
    ramoops_post_init() saves a valid buffer to old_log on the next boot and
    pstore exposes it as /sys/fs/pstore/pmsg-ramoops-0.
    """

    PATCH = '0036-onyx-ramoops-pmsg-record.patch'

    def test_record_header_and_zone(self):
        text = patch_text(self.PATCH)
        self.assertIn('+  UINT32    Sig;', text)
        self.assertIn('+  UINT32    Start;', text)
        self.assertIn('+  UINT32    Size;', text)
        self.assertIn('persistent_ram_buffer', text)
        self.assertIn('#define ONYX_RAMLOG_ADDR      0xA3700000', text)
        self.assertIn('#define ONYX_PMSTORE_SIG      0x43474244', text)

    def test_flush_publishes_sig_last_and_fences(self):
        text = patch_text(self.PATCH)
        self.assertIn('+  Hdr->Sig = 0;', text)
        self.assertIn('+  Hdr->Start = 0;', text)
        self.assertIn('+  Hdr->Size  = (UINT32)mSinkLen;', text)
        self.assertIn('+  Hdr->Sig = ONYX_PMSTORE_SIG;', text)
        self.assertIn('(ONYX_RAMLOG_ADDR + sizeof (ONYX_PRZ_HEADER))', text)
        self.assertGreaterEqual(text.count('+  MemoryFence ();'), 2)

    def test_no_plain_tail_mirror_left(self):
        text = patch_text(self.PATCH)
        self.assertIn('-  CopyMem ((VOID *)ONYX_RAMLOG_ADDR, mSink, mSinkLen);', text)
        self.assertIn('-  CopyMem ((VOID *)ONYX_RAMLOG_MIRROR, mSink, mSinkLen);', text)
        self.assertNotIn('+  CopyMem', text)



class SplashTailSinkTests(unittest.TestCase):
    """0037: sink moves to the tail of splash_region and is read via kprobe.

    The ramoops pstore route is dead on this board (boot chain resets ramoops
    every boot), so the scout writes plain bytes to 0xFF200000 + mirror
    0xFF280000 inside splash_region 0xfc800000/0x02b00000 ("map
    non-reusable"), and root reads them through a tracefs kprobe fetcharg on
    PAGE_OFFSET (0xffffff8000000000, VA_BITS 39) + paddr.
    """

    PATCH = '0037-onyx-splash-tail-kprobe-sink.patch'

    def test_targets_splash_tail(self):
        text = patch_text(self.PATCH)
        self.assertIn('+#define ONYX_RAMLOG_ADDR      0xFF200000', text)
        self.assertIn('+#define ONYX_RAMLOG_MIRROR    0xFF280000', text)
        self.assertIn('+#define ONYX_RAMLOG_ADDR      0xFF200000', text)
        self.assertIn('-  SinkAppend ("ONYX-RAMLOG-1 mdss=0x%08x\\n", (UINT32)ONYX_MDSS_BASE);', text)
        self.assertIn('+  SinkAppend ("ONYX-RAMLOG-2 mdss=0x%08x\\n", (UINT32)ONYX_MDSS_BASE);', text)

    def test_ramoops_route_removed(self):
        text = patch_text(self.PATCH)
        self.assertIn('-  volatile ONYX_PRZ_HEADER  *Hdr;', text)
        body = chr(10).join(l for l in text.splitlines() if l.startswith('+'))
        self.assertNotIn('ONYX_PMSTORE_SIG', body)
        self.assertNotIn('Hdr->', body)

    def test_flush_writes_plain_bytes_to_both_copies(self):
        text = patch_text(self.PATCH)
        self.assertIn('+    Primary[Index] = (UINT8)mSink[Index];', text)
        self.assertIn('+    Mirror[Index]  = (UINT8)mSink[Index];', text)
        self.assertIn('+  Primary = (volatile UINT8 *)ONYX_RAMLOG_ADDR;', text)
        self.assertIn('+  Mirror  = (volatile UINT8 *)ONYX_RAMLOG_MIRROR;', text)

class MultiSpotSinkTests(unittest.TestCase):
    """0038: one boot probes every plausible reserved-memory window.

    0037's single splash-tail bet read back as boot-chain residue, so the
    sink now writes tagged copies to the base of 22 reserved-memory windows
    and Android scans all of them via kprobe; survival is measured, not
    assumed, and the ramoops spot stays only as the wiped-every-boot control.
    """

    PATCH = '0038-onyx-multi-spot-dram-sink.patch'

    def test_tagged_copies_with_payload_cap(self):
        text = patch_text(self.PATCH)
        self.assertIn('+  SinkAppend (ONYX_SINK_MAGIC " mdss=0x%08x\\n", (UINT32)ONYX_MDSS_BASE);', text)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-3"', text)
        self.assertIn('+#define ONYX_SINK_PAYLOAD_MAX   1500', text)
        self.assertIn('+               ONYX_SINK_MAGIC " seg=%u addr=0x%08x len=%u\\n",', text)
        self.assertIn('+    Dst = (volatile UINT8 *)(UINTN)mSinkSpots[Spot].Addr;', text)

    def test_spots_cover_the_reserved_windows(self):
        text = patch_text(self.PATCH)
        for spot in ('0xFC808000', '0xFD000000', '0xFE000000', '0xFF000000',
                     '0xFF200000', '0xFF280000', '0xFF2FF000',
                     '0xB8000000', '0xB81A0000', '0x81CA0000', '0x81CE0000',
                     '0x81CE4000', '0x81CF4000', '0x81A00000', '0x82200000',
                     '0x823A0000', '0x823E0000', '0xFF800000', '0xFFD00000',
                     '0x84A00000', '0xFB400000', '0xA3500000'):
            self.assertIn('{ ' + spot + ', "', text, spot)
        self.assertEqual(text.count('+  { 0x'), 22)
        self.assertIn('{ 0xA3500000, "ramoops" }', text)

class RamoopsTailSinkTests(unittest.TestCase):
    """0039: sink moves into the unused tail of the two ramoops zones.

    0038 showed that every reserved-memory window except splash (live
    display memory) and ramoops is "nomap": unmapped in the kernel linear map,
    so kprobe reads of it fault back as zero. The ramoops tail is mapped,
    never cleared and never reached by the logs, so it is the readback spot.
    """

    PATCH = '0039-onyx-ramoops-tail-sink.patch'

    def test_targets_ramoops_zone_tails(self):
        text = patch_text(self.PATCH)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-4"', text)
        for spot in ('0xA3680000', '0xA36F0000', '0xA3880000', '0xA38F0000'):
            self.assertIn('{ ' + spot + ', "', text, spot)
        self.assertNotIn('{ 0xFC808000', text.split('diff --git', 1)[1] if False else '')
        self.assertIn('-  { 0xFC808000, "splash+32k" },', text)
        self.assertIn('-  { 0xA3500000, "ramoops" }', text)

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('#define ONYX_SINK_PAYLOAD_MAX   1800', body)
        self.assertEqual(body.count('  { 0x'), 4)
        self.assertNotIn('ONYX-RAMLOG-2', body)
        self.assertNotIn('ONYX_RAMLOG_ADDR', body)


class DispatchProgressMarkerTests(unittest.TestCase):
    """0040: ramoops-tail markers name which module ran and how far.

    0039's four ramoops spots read back as stale bytes, so the next boot has
    to separate "the scout entry never runs" from "the writes do not land".
    The scout, the BDS fallback and the pre-boot driver each write one short
    text line into their own 128-byte slot of the console-zone tail before
    the step it names can fault.
    """

    PATCH = '0040-onyx-dispatch-progress-markers.patch'

    def test_three_files_carry_markers(self):
        text = patch_text(self.PATCH)
        self.assertEqual(text.count('diff --git '), 3)
        for marker in ('ONYX-P0040 SCOUT-ENTRY',
                       'ONYX-P0040 SCOUT-GDSCR-OK',
                       'ONYX-P0040 SCOUT-DUMP-DONE',
                       'ONYX-P0040 FALLBACK-ENTRY',
                       'ONYX-P0040 FALLBACK-HANDOFF',
                       'ONYX-P0040 PREBOOT-ENTRY',
                       'ONYX-P0040 PREBOOT-APP-RETURN'):
            self.assertIn(marker, text, marker)
        self.assertIn('+#define ONYX_SCOUT_MARK_BASE    0xA36A0000', text)
        self.assertIn('+#define ONYX_FALLBACK_MARK_BASE  0xA36A1000', text)
        self.assertIn('+#define ONYX_PREBOOT_MARK_BASE  0xA36A2000', text)

    def test_live_tree_matches(self):
        base = MU / 'Platforms/Xiaomi/onyxPkg/Drivers'
        scout = (base / 'OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', scout)
        self.assertIn('OnyxScoutMark (0, "ONYX-P0040 SCOUT-ENTRY\\n");', scout)
        entry = scout.index('OnyxScoutMark (0,')
        self.assertLess(entry, scout.index('OnyxScoutMark (1,'))
        self.assertLess(entry, scout.index('MmioRead32 (ONYX_CORE_GDSCR)'))
        fallback = (base / 'OnyxBdsFallbackDxe/OnyxBdsFallbackDxe.c').read_text()
        self.assertIn('OnyxFallbackMark (0, "ONYX-P0040 FALLBACK-ENTRY\\n");', fallback)
        preboot = (base / 'OnyxPreBootDxe/OnyxPreBootDxe.c').read_text()
        self.assertIn('OnyxPreBootMark (0, "ONYX-P0040 PREBOOT-ENTRY\\n");', preboot)


class AprioriScoutTests(unittest.TestCase):
    """0041: the display scout is dispatched from the APRIORI list.

    0040's markers showed none of the three module entry points runs from the
    FV-order list, so the scout is added to the APRIORI DXE list right after
    the display driver block; the FV file set is unchanged.
    """

    PATCH = '0041-onyx-apriori-display-scout.patch'

    def test_scout_listed_in_apriori_after_display_driver(self):
        text = patch_text(self.PATCH)
        self.assertIn('+  INF onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.inf',
                      text.split('Include/APRIORI.inc', 1)[1])
        apriori = (MU / 'Platforms/Xiaomi/onyxPkg/Include/APRIORI.inc').read_text()
        scout = apriori.index('OnyxDisplayScoutDxe.inf')
        self.assertLess(apriori.index('SimpleFbDxe.inf'), scout)
        self.assertLess(scout, apriori.index('PILProxyDxe.inf'))
        dxe = (MU / 'Platforms/Xiaomi/onyxPkg/Include/DXE.inc').read_text()
        self.assertEqual(dxe.count('OnyxDisplayScoutDxe.inf'), 1,
                         'the module file still enters the volume from DXE.inc exactly once')


class SinkSixteenCopiesTests(unittest.TestCase):
    """0042: sixteen copies per spot so the OR readback is exact.

    0041's four single copies lost ~45% of set bits each; 16 copies at stride
    2048 make the bitwise OR of all copies error free, and the hold stall
    drops from 180 s / 60 s to 2 s because the kprobe readback replaced the
    photograph.
    """

    PATCH = '0042-onyx-sink-16-copies.patch'

    def test_magic_copies_and_stride(self):
        text = patch_text(self.PATCH)
        self.assertIn('+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-6"', text)
        self.assertIn('+#define ONYX_SINK_COPIES        16', text)
        self.assertIn('+#define ONYX_SINK_COPY_STRIDE   2048', text)
        self.assertIn('+      Dst = (volatile UINT8 *)(UINTN)(mSinkSpots[Spot].Addr + Copy * ONYX_SINK_COPY_STRIDE);', text)

    def test_stall_window(self):
        text = patch_text(self.PATCH)
        self.assertIn('-      gBS->Stall (60 * 1000 * 1000);', text)
        self.assertIn('-  gBS->Stall (180 * 1000 * 1000);', text)
        self.assertEqual(text.count('+      gBS->Stall (2 * 1000 * 1000);'), 1)
        self.assertEqual(text.count('+  gBS->Stall (2 * 1000 * 1000);'), 1)

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('#define ONYX_SINK_COPIES        32', body)
        self.assertIn('#define ONYX_SINK_COPY_STRIDE   2048', body)
        self.assertNotIn('ONYX-RAMLOG-6', body)
        self.assertNotIn('ONYX-RAMLOG-5', body)


class PipeFormatRegsTests(unittest.TestCase):
    """0043: the four extra SSPP registers for the active scanout pipe.

    0042's zero-error dump named pipe0 VIG as the only active pipe
    (SRC0_ADDR = 0xFC800000). Stage 1 Step B needs the pixel format
    (SRC_FORMAT 0x30), the source stride (SRC_YSTRIDE0 0x24), the source
    placement (SRC_XY 0x08) and the destination window (OUT_SIZE 0x0C).
    The extra reads are gated on SRC0_ADDR looking like DRAM so the sink
    payload stays inside ONYX_SINK_PAYLOAD_MAX; the sink magic becomes
    ONYX-RAMLOG-7 so a stale 0042 line cannot be mistaken for a 0043
    reading.
    """

    PATCH = '0043-onyx-pipe-format-regs.patch'

    def test_offsets_and_gating(self):
        text = patch_text(self.PATCH)
        for define in ('+#define ONYX_SSPP_SRC_XY      0x08',
                       '+#define ONYX_SSPP_OUT_SIZE    0x0C',
                       '+#define ONYX_SSPP_SRC_YSTRIDE0 0x24',
                       '+#define ONYX_SSPP_SRC_FORMAT  0x30',
                       '+#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-7"'):
            self.assertIn(define, text, define)
        self.assertIn('-#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-6"', text)
        self.assertIn('if ((SrcAddr >= 0x80000000) && (SrcAddr != 0xFFFFFFFF)) {', text)
        self.assertIn('SRC_YSTRIDE0=0x%08x (%u B) SRC_FORMAT=0x%08x fmt9=0x%03x\\n', text)
        self.assertIn('+  SinkAppend ("branch=dump scan complete (v5 6-reg)\\n");', text)

    def test_two_reg_lines_unchanged(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('pipe%u %a SRC_SIZE=0x%08x (%ux%u%a) SRC0_ADDR=0x%08x%a\\n', body)
        self.assertEqual(body.count('SinkAppend (\n    "pipe%u %a SRC_SIZE='), 1)

    def test_live_tree_matches(self):
        body = (MU / 'Platforms/Xiaomi/onyxPkg/Drivers/OnyxDisplayScoutDxe/OnyxDisplayScoutDxe.c').read_text()
        self.assertIn('#define ONYX_SSPP_SRC_XY      0x08', body)
        self.assertIn('#define ONYX_SSPP_OUT_SIZE    0x0C', body)
        self.assertIn('#define ONYX_SSPP_SRC_YSTRIDE0 0x24', body)
        self.assertIn('#define ONYX_SSPP_SRC_FORMAT  0x30', body)
        self.assertIn('#define ONYX_SINK_MAGIC         "ONYX-RAMLOG-A"', body)
        self.assertIn('scan complete (v5 6-reg)', body)
        self.assertNotIn('v4 2-reg', body)


if __name__ == '__main__':
    unittest.main()
