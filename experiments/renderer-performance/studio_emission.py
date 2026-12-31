"""Optional diffuse continuation proposals from textured emitters."""
import numpy as np


def power_table(weights):
    """Pack a 9-bit cutoff and 3-bit alternate per uniform column."""
    n = len(weights)
    w = np.asarray(weights, dtype=float)
    if not 1 <= n <= 8 or not np.all(np.isfinite(w)) or np.any(w < 0) or w.sum() <= 0:
        raise ValueError("invalid emission powers")
    scaled = w*n/w.sum()
    small = list(np.flatnonzero(scaled < 1))
    large = list(np.flatnonzero(scaled >= 1))
    table = [i*512+511 for i in range(n)]
    while small and large:
        i, j = small.pop(), large.pop()
        table[i] = int(j)*512+round(float(scaled[i])*511)
        scaled[j] -= 1-scaled[i]
        (small if scaled[j] < 1 else large).append(j)
    return table


def packed_area(area, entry):
    value = int(np.float32(area).view(np.uint32))
    return float(np.uint32((value & 0xfffff000) | entry).view(np.float32))


class EmissionGuides:
    def __init__(self, local=False, contribution=False, power=False, receiver=False):
        self.local = local
        self.contribution = contribution or power or receiver
        self.receiver = receiver
        self.power = power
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
        if self.receiver:
            marker = '-1705'
        if self.power:
            marker = '-1704'
            table = power_table([g[:,3].sum() for g in groups])
        rows[1][7],rows[1][11] = marker,str(len(groups))
        for j,pts in enumerate(groups):
            center = np.average(pts[:,:3], weights=pts[:,3], axis=0)
            radius = np.sqrt(np.average(((pts[:,:3]-center)**2).sum(1)+pts[:,4]/np.pi,
                                        weights=pts[:,3]))
            values = [*center,radius]
            if self.contribution:
                # Studio emission is stored at one quarter radiance in the atlas.
                values.extend([4*pts[:,3].sum()/pts[:,4].sum(), pts[:,4].sum()])
                if self.power:
                    values[-1] = packed_area(values[-1], table[j])
            for k,v in enumerate(values):
                rows[2+j*stride+k//2][7+4*(k%2)] = str(float(v))
        path.write_text(lines[0]+'\n'+''.join(' '.join(row)+'\n' for row in rows))
        print('emission proposals',len(groups),'from',len(self.points),'triangle centroids')
