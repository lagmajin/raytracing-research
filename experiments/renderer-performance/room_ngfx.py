"""Collect a room shader's optional Nsight ELF in a fresh working directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from room_instructions import sass
from room_shutter import native, dest


def frame_metrics(directory):
    # Nsight exports tab-delimited text despite the .xls extension.
    table = directory / "BASE" / "GPUTRACE_FRAME.xls"
    metrics = {}
    if table.exists():
        for line in table.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("\t")
            if sep and any(key in name for key in ("rtcore__", "warps_issue_stalled", "warp_launch_cycles_stalled_shader_cs",
                    "sm__throughput.", "lts__throughput.",
                    "dramc__throughput.", "l1tex__throughput.", "sector_hit_rate",
                    "warps_active_shader_cs", "smsp__inst_executed_pipe_")):
                try:
                    metrics[name] = float(value)
                except ValueError:
                    continue
    return metrics


def text_info(elf):
    data = elf.read_bytes()
    if not data.startswith(b'\x7fELF\x02\x01'):
        raise ValueError('expected little-endian ELF64')
    offset = struct.unpack_from('<Q', data, 40)[0]
    stride, count = struct.unpack_from('<HH', data, 58)
    sections = []
    for index in range(count):
        _, kind, flags, _, start, length = struct.unpack_from('<IIQQQQ', data, offset + index*stride)
        if kind == 1 and flags & 4:
            if start + length > len(data):
                raise ValueError('truncated executable section')
            sections.append(dict(bytes=length, sha256=hashlib.sha256(data[start:start+length]).hexdigest()))
    if not sections:
        raise ValueError('no executable section')
    return sections


def capture(cmd, ngfx, label, compact=False, metric_set=None):
    directory = Path(tempfile.mkdtemp(prefix=label+'-', dir=dest.resolve()))
    if compact:
        remap = directory/'remap.spv'
        subprocess.run(['spirv-opt', '--compact-ids', cmd[7], '-o', remap], check=True)
        subprocess.run(['spirv-val', '--target-env', 'vulkan1.2', remap], check=True)
        cmd[7] = remap
    args = [ngfx, '--activity', 'GPU Trace Profiler', '--exe', Path(cmd[0]).resolve(),
            '--dir', directory, '--args', subprocess.list2cmdline(
                [str(a.resolve()) if isinstance(a, Path) else str(a) for a in cmd[1:]]),
            '--output-dir', directory, '--start-after-submits', '8', '--limit-to-submits', '5',
            '--max-duration-ms', '500', '--real-time-shader-profiler', '--auto-export',
            '--trace-timeout', '45']
    if metric_set is not None:
        args.extend(["--architecture","Ada","--metric-set-id",str(metric_set)])
    print(directory, flush=True)
    log = directory/'ngfx.log'
    with log.open('w') as output:
        status = subprocess.run(args, cwd=directory, stdout=output, stderr=subprocess.STDOUT)
    metrics = frame_metrics(directory)
    if metrics:
        (directory/"frame.json").write_text(json.dumps(metrics, indent=2))
        print(metrics, flush=True)
    elf = directory/'ucode.elf'
    if not elf.exists():
        if status.returncode == 0:
            print(f'NGFX completed without a standalone ELF. Inspect trace in {directory}')
            return None
        raise RuntimeError(f'no diagnostic ELF, inspect {log}')
    result = subprocess.run(['nvdisasm', elf], capture_output=True, check=True, text=True)
    (directory/'disassembly.txt').write_text(result.stdout)
    report = dict(label=label, ngfx_exit=status.returncode, compact=compact, code=text_info(elf),
                  counters_unavailable='Counters unavailable' in log.read_text(errors='replace'),
                  sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
                  warnings=result.stderr.splitlines(),
                  registers=re.findall(r'SHI_REGISTERS=(\d+)', result.stdout),
                  sections=re.findall(r'\.section\s+\.text\.(\S+?),', result.stdout),
                  **sass(result.stdout))
    (directory/'report.json').write_text(json.dumps(report, indent=2))
    print(report, flush=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('room', choices=['kitchen', 'bathroom'])
    parser.add_argument('shader', choices=['roomprofile','roompanels','roomopenings','roomwave','roomglobal','roomwide','openingsfast','warp','duo','lean','dxr'])
    parser.add_argument('--ngfx', type=Path)
    parser.add_argument('--compact-ids', action='store_true', help='renumber Vulkan SPIR-V IDs for a repeat compile')
    parser.add_argument("--ada-set", type=int, choices=[0,1,2])
    args = parser.parse_args()
    if args.compact_ids and args.shader == 'dxr':
        parser.error('ID remapping only applies to Vulkan')
    ngfx = args.ngfx or max((Path(os.environ['ProgramFiles'])/'NVIDIA Corporation').glob(
        'Nsight Graphics */host/*/ngfx.exe'))
    dxr = args.shader == 'dxr'
    options = {} if dxr else dict(ray_only=True, variant='roomprofile', batches=40,
                                  panels=args.shader!='roomprofile', openings=args.shader=='roomopenings')
    if args.shader in ("warp","duo","lean"):
        from room_beams import path
        options.update(openings=True, fast_openings=True, stereo=False, offsets=path, tiles="duo" if args.shader=="duo" else "warp", room_lean=args.shader=="lean", workers=2048)
    if args.shader in ("roomwave", "openingsfast", "roomglobal", "roomwide"):
        from room_beams import path
        options.update(openings=True, fast_openings=True, stereo=False, offsets=path, wave=args.shader=="roomwave", global_room=args.shader=="roomglobal", wide=args.shader=="roomwide")
    native(args.room, 'dxr' if dxr else 'vulkan', 'roomhq', 128 if dxr else 6,
           still=args.shader!='roomprofile', **options,
           trace=lambda cmd: capture(cmd, ngfx.resolve(), args.room+'-'+args.shader, args.compact_ids, args.ada_set))
