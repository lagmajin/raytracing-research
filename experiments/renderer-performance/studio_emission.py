"""Optional diffuse continuation proposals from textured emitters."""
import numpy as np


class EmissionGuides:
    def __init__(self, local=False, contribution=False):
        self.local = local
        self.contribution = contribution
        self.maps = {}
        self.points = []

    def register(self, tag, emission):
        self.maps[tag] = emission.clip(0, 1) @ np.array([.2126,.7152,.0722], dtype='f')

    def triangle(self, tag, vertices, uv):
        image = self.maps[tag]
        x = int(sum(p.x for p in uv)/3 % 1 * image.shape[1])
        y = int(sum(p.y for p in uv)/3 % 1 * image.shape[0])
        luminance = float(image[y, x])
        if luminance > 0:
            a,b,c = vertices
            area = (b-a).cross(c-a).length/2
            self.points.append((*((a+b+c)/3), area*luminance, area))

    def pack(self, path):
        # Preserve lens data on source 0. Source 1 carries a version and count.
        # Two subsequent sources supply four unused axis.w lanes per sphere.
        lines = path.read_text().splitlines()
        count = int(lines[0].split()[0])
        stride = 3 if self.contribution else 2
        limit = min(8 if self.contribution else 16, (count-2)//stride)
        if not self.points or limit < 1:
            return
        rows = [row.split() for row in lines[1:]]
        groups = [np.asarray(self.points)]
        while len(groups) < limit:
            idx = max(range(len(groups)), key=lambda j:
                      groups[j][:,3].sum() if len(groups[j])>1 else 0)
            if len(groups[idx])<2:
                break
            pts = groups.pop(idx)
            axis = np.ptp(pts[:,:3], axis=0).argmax()
            pts = pts[pts[:,axis].argsort(kind='stable')]
            prefix = np.cumsum(pts[:,3])
            cut = min(len(pts)-1, 1+prefix.searchsorted(prefix[-1]*.5))
            groups.extend((pts[:cut],pts[cut:]))
        marker = '-1703' if self.contribution else '-1702' if self.local else '-1701'
        rows[1][7],rows[1][11] = marker,str(len(groups))
        for j,pts in enumerate(groups):
            center = np.average(pts[:,:3], weights=pts[:,3], axis=0)
            radius = np.sqrt(np.average(((pts[:,:3]-center)**2).sum(1)+pts[:,4]/np.pi,
                                        weights=pts[:,3]))
            values = [*center,radius]
            if self.contribution:
                # Studio emission is stored at one quarter radiance in the atlas.
                values.extend([4*pts[:,3].sum()/pts[:,4].sum(), pts[:,4].sum()])
            for k,v in enumerate(values):
                rows[2+j*stride+k//2][7+4*(k%2)] = str(float(v))
        path.write_text(lines[0]+'\n'+''.join(' '.join(row)+'\n' for row in rows))
        print('emission proposals',len(groups),'from',len(self.points),'triangle centroids')
