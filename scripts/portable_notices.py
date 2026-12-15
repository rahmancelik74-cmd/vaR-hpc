"""Edition-specific third-party materials for the Windows packages."""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import re
import subprocess

VERSION = '3.4.3'
# Original files from https://github.com/NVIDIA/cccl/tree/v3.4.3
LICENSES = {
    'NVIDIA-CCCL': 'f96f51edda77fb9897de29d924d615e6bd153f4969db85fc6b7a22d7a624631e',
    'cub': '2e15eba2e130f3e80d9e91724c7dce3781ce99316324681ff54b00c1fc9759b3',
    'thrust': '9e42656b2b02223cee05e2344fee5673d9d5b731ac686ad1e3e543ace6ea6b95',
    'libcudacxx': '9ee2cae049d12b3c0f21c435c6f4516ecfb7cca4f5901aa8a40017a7c3192eed',
}
TERMS = {'BSD-3-Clause', 'Apache-2.0', 'Apache-2.0 WITH LLVM-exception', 'BSL-1.0'}
CUDA_TEXT = """NVIDIA CUDA Local
The GPU executable includes code compiled from NVIDIA CUDA Core Compute
Libraries (CCCL) 3.4.3 headers. The upstream license files and the additional
copyright notices from the headers used by this build are provided together:
  licenses/NVIDIA-CCCL-3.4.3-LICENSE.txt  (overall terms)
  licenses/cub-3.4.3-LICENSE.txt          (CUB, BSD 3-Clause)
  licenses/thrust-3.4.3-LICENSE.txt       (Apache 2.0 and additional terms)
  licenses/libcudacxx-3.4.3-LICENSE.txt   (libcu++, including LLVM exceptions)
  licenses/CCCL-HEADER-NOTICES.txt       (file-specific notices and terms)
Sources: https://github.com/NVIDIA/cccl/tree/v3.4.3 and the local CUDA Toolkit.

The installed NVIDIA driver and CUDA 13.x Toolkit supply GPU support.
This directory contains no NVIDIA driver or CUDA DLLs. The local GPU path
checks for cudart64_13.dll and curand64_10.dll in the installed Toolkit.
NVIDIA components retain their own terms, including the applicable Toolkit
agreement. See the installed EULA.txt and https://docs.nvidia.com/cuda/eula/."""


def build_headers(build):
    """Use the same compiler root and Ninja dependencies as the packaged engine."""
    cache = (build / 'CMakeCache.txt').read_text(encoding='utf-8')
    def tool(key):
        return Path(next(line.split('=', 1)[1] for line in cache.splitlines()
                         if line.startswith(key + ':FILEPATH=')))
    root = (tool('CMAKE_CUDA_COMPILER').parent.parent / 'include/cccl').resolve(strict=True)
    version = (root / 'cuda/std/__cccl/version.h').read_text(encoding='utf-8')
    if not re.search(r'^#define\s+CCCL_VERSION\s+3004003\b', version, re.M):
        raise ValueError('Review the CUDA license bundle for this CCCL version before packaging')
    data = subprocess.check_output([str(tool('CMAKE_MAKE_PROGRAM')), '-C', str(build),
                                    '-t', 'deps', 'CMakeFiles/mc_cuda.dir/src/cuda.cu.obj'])
    # Ninja can mix code-page paths and UTF-8 from different compiler tools.
    lines = data.replace(b'\\', b'/').splitlines()
    if not lines or not lines[0].endswith(b'(VALID)'):
        raise ValueError('Missing current Ninja dependencies for the CUDA engine')
    paths = {Path(line.strip().decode('mbcs')).resolve(strict=True).relative_to(root).as_posix()
             for line in lines[1:] if b'/cccl/' in line.lower()}
    if 'cub/device/device_radix_sort.cuh' not in paths or not {'cub','thrust','cuda'} <= {
            p.split('/')[0] for p in paths}:
        raise ValueError('Incomplete CCCL input inventory')
    return root, sorted(paths)


def license_for(name, text):
    ids = set(re.findall(r'SPDX-License-Identifier:\s*([^\r\n]+)', text))
    if not ids:
        # Reviewed untagged libcu++ headers and the explicit Apache preamble in CUB.
        if name.startswith('cuda/__ptx/instructions/generated/') or name == 'cuda/__utility/no_init.h':
            return 'Apache-2.0 WITH LLVM-exception'
        if name == 'cub/detail/temporary_storage.cuh' and 'Apache License, Version 2.0' in text:
            return 'Apache-2.0'
    if ids == {'BSD-3'}:
        return 'BSD-3-Clause'
    if len(ids) != 1 or not ids <= TERMS:
        raise ValueError('Review the license of CCCL input ' + name)
    return ids.pop()


def header_notices(root, names):
    groups = defaultdict(list)
    counts = Counter()
    for name in names:
        text = (root / name).read_text(encoding='utf-8')
        terms = license_for(name, text)
        # Preserve the complete credit blocks, including multiline and non-SPDX
        # notices such as the Kokkos attribution and the Boost-derived portions.
        comments = re.findall(r'(?:^//[^\n]*(?:\n|$))+|/\*[\s\S]*?\*/', text, re.M)
        credits = [c.strip() for c in comments if 'copyright' in c.lower()]
        if terms == 'BSD-3-Clause' and not credits:
            raise ValueError('Missing BSD copyright notice for ' + name)
        groups[terms, '\n'.join(credits)].append(name)
        counts[name.split('/')[0]] += 1
    lines = ['NVIDIA CCCL ' + VERSION + ' - source header notices',
             'Read with the four license files listed in THIRD_PARTY_NOTICES.txt.',
             'Paths are relative to the Toolkit include/cccl directory.',
             'Groups cover build inputs. The linked executable may use only portions.',
             'The upstream files and these additional attributions apply together.']
    for (terms, credits), files in sorted(groups.items()):
        lines.extend(['', 'License: ' + terms, *('  ' + f for f in files)])
        if credits:
            lines.extend(['', credits])
    return '\n'.join(lines) + '\n', dict(sorted(counts.items()))


def write_notices(packaging, stage, cuda_build=None):
    template = (packaging / 'THIRD_PARTY_NOTICES.txt').read_text(encoding='ascii')
    if any(template.count(key) != 1 for key in ('@EDITION@', '@ACCELERATOR@')):
        raise ValueError('Invalid third-party notice template')
    title, message, metadata = 'PORTABLE CPU', 'This CPU edition contains no NVIDIA CUDA components.', None
    if cuda_build is not None:
        title, message = 'CUDA LOCAL', CUDA_TEXT
        root, headers = build_headers(cuda_build)
        directory = stage / 'licenses'
        directory.mkdir(exist_ok=True)
        for component, expected in LICENSES.items():
            filename = f'{component}-{VERSION}-LICENSE.txt'
            content = (packaging / 'licenses' / filename).read_bytes()
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError('Unexpected upstream license bytes: ' + filename)
            (directory / filename).write_bytes(content)
        listing, counts = header_notices(root, headers)
        (directory / 'CCCL-HEADER-NOTICES.txt').write_text(listing, encoding='utf-8')
        metadata = {'version': VERSION, 'header_counts': counts}
    result = template.replace('@EDITION@', title).replace('@ACCELERATOR@', message)
    (stage / 'THIRD_PARTY_NOTICES.txt').write_text(result, encoding='ascii')
    return metadata
