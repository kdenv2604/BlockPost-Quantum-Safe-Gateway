"""Проверки запрета чужой архитектуры и неподтверждённой комплектной SQLite."""

import importlib.util
import struct
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('gateway_package', Path(__file__).with_name('package.py'))
PACKAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PACKAGE)


def elf(machine, kind):
    data = bytearray(64)
    data[:8] = b'\x7fELF\x02\x01\x01\x00'
    struct.pack_into('<HHI', data, 16, kind, machine, 1)
    return bytes(data)


class NativePackageChecks(unittest.TestCase):
    def test_release_archive_labels(self):
        prefix = 'BlockPost-Quantum-Safe-Gateway'
        qemu_targets = {'linux-ppc64le', 'freebsd-powerpc64le'}
        for target in PACKAGE.TARGETS:
            with self.subTest(target=target):
                extension = '.zip' if target.startswith('windows-') else '.tar.gz'
                label = f'{target}-QEMU' if target in qemu_targets else target
                self.assertEqual(PACKAGE.archive_name('4.0.1', target), f'{prefix}-4.0.1-{label}{extension}')
                self.assertEqual(PACKAGE.archive_name('4.0.0', target), f'{prefix}-4.0.0-{target}{extension}')

    def test_helper_architectures_are_not_interchangeable(self):
        revision = '1' * 40
        for target in ('linux-riscv64', 'linux-ppc64le'):
            data = elf(PACKAGE.TARGETS[target].machine, 2) + revision.encode() + b'\0' + PACKAGE.TLS_PROFILE.encode()
            PACKAGE.verify_helper(target, data, revision)
            other = 'linux-riscv64' if target == 'linux-ppc64le' else 'linux-ppc64le'
            with self.assertRaisesRegex(ValueError, 'architecture'):
                PACKAGE.verify_helper(other, data, revision)

    def test_sqlite_architecture_and_receipt_are_both_required(self):
        for target in ('linux-riscv64', 'linux-ppc64le'):
            data = elf(PACKAGE.TARGETS[target].machine, 3)
            receipt = {'sqlite': {'sha256': PACKAGE.digest(data), 'version': PACKAGE.SQLITE_SOURCE['version'],
                                  'sourceSha3_256': PACKAGE.SQLITE_SOURCE['sha3_256']}}
            PACKAGE.verify_bundled_sqlite(target, data, receipt)
            other = 'linux-riscv64' if target == 'linux-ppc64le' else 'linux-ppc64le'
            with self.assertRaisesRegex(ValueError, 'shared library'):
                PACKAGE.verify_bundled_sqlite(other, data, receipt)
            receipt['sqlite']['sha256'] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'receipt'):
                PACKAGE.verify_bundled_sqlite(target, data, receipt)


if __name__ == '__main__':
    unittest.main(verbosity=2)
