"""Medit import and CPU/DXR rendering."""
from pathlib import Path
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().parents[1]/'tools/medit_to_rt.py'
MESH = '''MeshVersionFormatted 2
Dimension 3
Vertices 4
-1 -1 0 1
1 -1 0 1
1 1 0 1
-1 1 0 1
Quadrilaterals 1
1 2 3 4 2
End
'''

def main():
    exe = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        source, scene = d/'a.mesh', d/'a.rt'
        source.write_text(MESH)
        cmd = [sys.executable, TOOL, source, scene, '--size', '16', '16']
        result = subprocess.run(cmd, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert 'labels' in result.stderr
        assert scene.read_text().count('triangle medit_mesh ') == 2
        out = d/'out.pfm'
        flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
        result = subprocess.run([exe, scene, out, '2', '42', '3', *flags], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert out.read_bytes().startswith(b'PF\n16 16\n')
        before = scene.read_bytes()
        for bad in (MESH.replace('Quadrilaterals', 'Tetrahedra'), MESH.replace('1 2 3 4 2', '1 2 3 9 2'), MESH.replace('Dimension 3', 'Dimension 2'), MESH.replace('End', '')):
            source.write_text(bad)
            result = subprocess.run(cmd+['--force'], capture_output=True, text=True)
            assert result.returncode != 0
            assert scene.read_bytes() == before

if __name__ == '__main__': main()
