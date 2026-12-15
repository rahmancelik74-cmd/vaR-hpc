"""Exercise edition selection and license safeguards without CUDA or a GPU."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import portable_notices as pn


class PackageTerms(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stage = Path(temp.name) / 'stage'
        self.stage.mkdir()
        self.source = ROOT / 'packaging'

    def test_cpu_is_independent(self):
        with patch.object(pn, 'build_headers', side_effect=AssertionError):
            self.assertIsNone(pn.write_notices(self.source, self.stage))
        notice = (self.stage / 'THIRD_PARTY_NOTICES.txt').read_text('ascii')
        self.assertTrue(notice.startswith('THIRD-PARTY NOTICES - MC LAB PORTABLE CPU\n'))
        self.assertNotIn('CUDA LOCAL', notice)
        self.assertFalse((self.stage / 'licenses').exists())

    def test_cuda_bundle(self):
        name = 'cub/device/device_radix_sort.cuh'
        path = self.stage / name
        path.parent.mkdir(parents=True)
        path.write_text('// SPDX-FileCopyrightText: Copyright 2026 Test\n'
                        '// SPDX-License-Identifier: BSD-3\nint excluded;\n', encoding='ascii')
        with patch.object(pn, 'build_headers', return_value=(self.stage, [name])):
            meta = pn.write_notices(self.source, self.stage, self.stage)
        self.assertEqual(meta['header_counts'], {'cub': 1})
        notice = (self.stage / 'THIRD_PARTY_NOTICES.txt').read_text('ascii')
        self.assertIn('MC LAB CUDA LOCAL', notice)
        self.assertNotIn('PORTABLE CPU', notice)
        self.assertNotIn('No CUDA/NVIDIA libraries', notice)
        folder = self.stage / 'licenses'
        self.assertEqual(len(list(folder.iterdir())), 5)
        for file in folder.iterdir():
            self.assertIn('licenses/' + file.name, notice)
        listing = (folder / 'CCCL-HEADER-NOTICES.txt').read_text('utf-8')
        self.assertIn('Copyright 2026 Test', listing)
        self.assertNotIn('int excluded;', listing)
        self.assertIn('BSD-3-Clause', listing)
        cub = (folder / 'cub-3.4.3-LICENSE.txt').read_text('utf-8')
        for fragment in ['Duane Merrill', 'Redistributions in binary form', 'THIS SOFTWARE IS PROVIDED']:
            self.assertIn(fragment, cub)

    def test_license_modification_stops_the_build(self):
        source = self.stage.parent / 'copy'
        shutil.copytree(self.source / 'licenses', source / 'licenses')
        shutil.copyfile(self.source / 'THIRD_PARTY_NOTICES.txt', source / 'THIRD_PARTY_NOTICES.txt')
        (source / 'licenses/cub-3.4.3-LICENSE.txt').write_bytes(b'incomplete')
        with patch.object(pn, 'build_headers', return_value=(self.stage, [])):
            with self.assertRaisesRegex(ValueError, 'Unexpected upstream license'):
                pn.write_notices(source, self.stage, self.stage)

    def test_untagged_and_unknown_inputs(self):
        self.assertEqual(pn.license_for('cub/detail/temporary_storage.cuh',
                                       'Apache License, Version 2.0'), 'Apache-2.0')
        self.assertEqual(pn.license_for('cuda/__utility/no_init.h', ''),
                         'Apache-2.0 WITH LLVM-exception')
        for text in ['', '// SPDX-License-Identifier: Unknown']:
            with self.assertRaises(ValueError):
                pn.license_for('unreviewed.h', text)

    def test_missing_copyright(self):
        (self.stage / 'sample.cuh').write_text('// SPDX-License-Identifier: BSD-3\n', encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'Missing BSD copyright'):
            pn.header_notices(self.stage, ['sample.cuh'])


if __name__ == '__main__':
    unittest.main()
