"""Build the independent fixed-fanout auxiliary shadow variants."""
from pathlib import Path
import grid_wave as grid

root=Path('out/aux-frames')
root.mkdir(exist_ok=True)
grid.root=root
if __name__=='__main__':
    grid.build('native')
    grid.build('fixed',['-DWF_SHADOW8=1','-DWF_S8_FAST=1'])
    grid.build('oriented',['-DWF_SHADOW8=1','-DWF_S8_FAST=1','-DWF_DOBB=1'])
