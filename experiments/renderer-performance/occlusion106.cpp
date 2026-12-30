#define BVH114_LIBRARY
#include "bvh114.cpp"
V scaled(V v, double k) {
  for (double &x : v)
    x *= k;
  return v;
}
int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  auto start = chrono::steady_clock::now();
  load(argv[1]);
  ids.resize(tris.size());
  iota(ids.begin(), ids.end(), 0);
  build(0, ids.size());
  auto ready = chrono::steady_clock::now();
  ifstream f(argv[1]);
  string line;
  V a{}, u{}, v{};
  while (getline(f, line)) {
    istringstream s(line);
    string kind, name;
    s >> kind >> name;
    if (kind == "quad" && name == "lamp295") {
      for (V *w : {&a, &u, &v})
        for (double &x : *w)
          s >> x;
      break;
    }
  }
  if (dot(u, u) < 2 || dot(v, v) < 4)
    return 2;
  int visible[16][4] = {}, total[16] = {}, overflow = 0;
  V camera = eye;
  for (int y = 0; y < 90; y++)
    for (int x = 0; x < 160; x++) {
      eye = camera;
      V d = {(x - 79.5) / 80. - .438, (44.5 - y) / 80. - .04167, -.89796};
      double z = walk<0>(d, overflow);
      if (z >= 1e29)
        continue;
      V p = camera + scaled(d, z), r = p - a;
      if (r[2] < .001)
        continue;
      int cell = clamp(int(floor(r[0] + 1.25)), 0, 3) +
                 4 * clamp(int(floor(r[2])), 0, 3);
      total[cell]++;
      eye = p - scaled(d, 1.e-5);
      for (int k = 0; k < 4; k++) {
        V target =
            a + scaled(u, (k & 1) ? .85 : .15) + scaled(v, (k & 2) ? .85 : .15);
        visible[cell][k] += walk<0>(target - eye, overflow) >= .99999;
      }
    }
  auto end = chrono::steady_clock::now();
  cerr << "load_build_ms "
       << chrono::duration<double, milli>(ready - start).count() << " pilot_ms "
       << chrono::duration<double, milli>(end - ready).count() << endl;
  for (int i = 0; i < 16; i++) {
    unsigned w = 0;
    for (int k = 0; k < 4; k++)
      w |= unsigned(round(255. * (visible[i][k] + 2) / (total[i] + 4)))
           << (8 * k);
    cout << w << " " << total[i];
    for (int n : visible[i])
      cout << " " << n;
    cout << endl;
  }
}
