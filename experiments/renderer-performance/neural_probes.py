"""Small reproducible neural rendering probes. NumPy only, linear RGB."""
import numpy as np


def fit(x, y, width, seed=123):
    rng = np.random.default_rng(seed)
    w = rng.standard_normal((x.shape[1], width))
    b = -(x[rng.integers(len(x), size=width)].T * w).sum(0)

    def features(z):
        return np.column_stack((np.ones(len(z)), np.maximum(z @ w + b, 0)))

    h = features(x)
    a = np.linalg.solve(h.T @ h + 1e-5*np.eye(width+1), h.T @ y)
    return lambda z: features(z) @ a, (w, b, a)


def guide():
    # Approximate two-layer Fresnel energy split under uniform illumination.
    x = np.random.default_rng(9).random((32768, 3))
    mu, color, alpha = x.T
    edge = (1-mu)**5
    trans = .96*(1-edge)
    coat = (.04+.96*edge+trans*.96*(.018+.982*edge))*(1-.5*alpha)
    body = color*trans*.96*.965
    target = np.clip(coat/(coat+body), .08, .75)
    predict, (w,b,a) = fit(x[:24000], target[:24000], 12)
    print("guide MAE fixed / fitted", np.mean(abs(target[24000:]-.25)),
          np.mean(abs(target[24000:]-predict(x[24000:]).clip(.08,.75))))
    print(f"    float q={a[0]:.9f};")
    for v,d,k in zip(w.T,b,a[1:]):
        print(f"    q+={k:.9f}*max(0.0,dot(x,V({v[0]:.9f},{v[1]:.9f},{v[2]:.9f}))+({d:.9f}));")

def probes():
    rng = np.random.default_rng(513)
    count = 8192
    uv = rng.uniform(-1, 1, (count, 2))

    def probe(name, x, y, binary=False):
        train = np.arange(count) < 6144
        model, params = fit(x[train], y[train], 96)
        truth = y[~train]
        z = model(x[~train])
        if binary:
            pred = z >= .5
            print(name, "FP/FN", np.sum(pred & ~truth), np.sum(~pred & truth),
                  "positive", truth.sum(), "total", len(z))
        else:
            print(name, "mean predictor / neural MAE",
                  np.mean(abs(y[train].mean(axis=0)-truth)), np.mean(abs(z-truth)))
        return params

    # Shadow segment from floor z=0 to square emitter z=1.
    light = rng.uniform(-.4, .4, uv.shape)
    d = np.column_stack((light-uv, np.ones(count)))
    p = np.column_stack((uv, np.full(count, -.5)))
    t = -(p*d).sum(1)/(d*d).sum(1)
    disc = .24**2 - ((p+d*t[:, None])**2).sum(1)
    blocked = disc >= 0
    x = np.column_stack((uv, light))
    probe("visibility", x, ~blocked, True)
    # Learn first-hit distance only for known hits (no miss rejection).
    depth = t[blocked]-np.sqrt(disc[blocked]/(d[blocked]**2).sum(1))
    assert np.all((depth > 0) & (depth < 1))
    rays = x[blocked]
    cut = len(depth)*3//4
    predict, _ = fit(rays[:cut], depth[:cut], 96)
    print("intersection t MAE", np.mean(abs(predict(rays[cut:])-depth[cut:])),
          "hits tested", len(depth)-cut)

    # Procedural RGB texture at texel centers with periodic coordinate lifting.
    grid = (np.arange(128)+.5)/64-1
    u,v = (a.ravel() for a in np.meshgrid(grid, grid))
    grain = np.sin(14*np.pi*u+1.4*np.sin(2*np.pi*v))
    rgb = np.round(255*(.65+.25*grain[:, None])*[.87,.59,.35])/255
    features = np.column_stack((u,v,np.sin(14*np.pi*u),np.cos(14*np.pi*u),
                                np.sin(2*np.pi*v)))
    decode, params = fit(features, rgb, 96)
    w,b,a = [h.astype(np.float16).astype(float) for h in params]
    decoded = (np.maximum(features@w+b,0)@a[1:]+a[0]).clip(0,1)
    print("texture RGB8 / FP16 model bytes", rgb.size, sum(h.size*2 for h in params),
          "texel MAE", np.mean(abs(rgb-decoded)))
    # Cloth multiple-scatter body from wfResponse, scalar channel.
    c, warp, weft = rng.random((3,count))
    weave = 1-.32*(2*warp-1)+.12*(2*weft-1)
    probe("cloth body", np.column_stack((c,warp,weft)),
          .94*.68*c*(weave+.32*c/(1-.32*c)))

    # Unit-albedo receiver facing a diffuse patch at height one.
    # Midpoint quadrature of cos(theta1)*cos(theta2)/(pi*r^2).
    axis = (np.arange(20)+.5)/10-1
    patch = np.stack(np.meshgrid(axis, axis), axis=-1).reshape(-1,2)
    source = rng.uniform(-1,1,uv.shape)
    def transport(center):
        albedo = .5+.3*patch[:,0]
        illumination = 1/(1+((patch-center[:,None,:])**2).sum(2))**2
        return (kernel*illumination*albedo).sum(1)*.01/np.pi

    kernel = 1/(1+((uv[:,None,:]-patch)**2).sum(2))**2
    probe("radiance cache", uv, transport(np.zeros_like(uv)))
    probe("relighting", np.column_stack((uv,source)), transport(source))


if __name__ == "__main__":
    guide()
    probes()
