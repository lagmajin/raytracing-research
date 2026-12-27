// Fixed 2x2 port of the mass/CDF construction in
// include/environment_distribution.hpp. This exercises the math only; the
// production vector/exception API remains on the C++ side.

import Cpp library "<cmath>";
import Cpp library "<cstdio>";

fn CellSolidAngle(y: i32) -> f64 {
  let pi: f64 = 3.14159265358979323846264338327950288;
  let width: f64 = 2.0;
  let height: f64 = 2.0;
  return ((2.0 as f64) * pi / width) * (2.0 as f64) *
      Cpp.std.sin(pi * ((y as f64) + (0.5 as f64)) / height) *
      Cpp.std.sin(pi / ((2.0 as f64) * height));
}

fn Near(a: f64, b: f64) -> bool {
  var difference: f64 = a - b;
  if (difference < (0.0 as f64)) {
    difference = -difference;
  }
  return difference < (1.0e-12 as f64);
}

fn BuildCdfMatches(rgb: array(f64, 12), e0: f64, e1: f64, e2: f64, e3: f64) -> bool {
  var luminance: array(f64, 4) = (0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64);
  var cdf: array(f64, 4) = (0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64);
  var maximum: f64 = 0.0 as f64;
  var i: i32 = 0;
  while (i < 4) {
    let value: f64 = (0.2126 as f64) * rgb[i * 3] + (0.7152 as f64) * rgb[i * 3 + 1] +
        (0.0722 as f64) * rgb[i * 3 + 2];
    luminance[i] = value;
    if (value > maximum) {
      maximum = value;
    }
    i = i + 1;
  }

  var total: f64 = 0.0 as f64;
  var j: i32 = 0;
  while (j < 4) {
    let solid_angle: f64 = CellSolidAngle(j / 2);
    var mass: f64 = solid_angle;
    if (maximum > (0.0 as f64)) {
      mass = (luminance[j] / maximum) * solid_angle;
    }
    total += mass;
    cdf[j] = total;
    j = j + 1;
  }
  var k: i32 = 0;
  while (k < 4) {
    cdf[k] = cdf[k] / total;
    k = k + 1;
  }
  cdf[3] = 1.0 as f64;
  return Near(cdf[0], e0) and Near(cdf[1], e1) and Near(cdf[2], e2) and
      Near(cdf[3], e3);
}

fn Run() {
  let black: array(f64, 12) = (0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64,
      0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64,
      0.0 as f64, 0.0 as f64, 0.0 as f64);
  let bright: array(f64, 12) = (0.0 as f64, 0.0 as f64, 0.0 as f64, 0.0 as f64,
      0.0 as f64, 0.0 as f64, 20.0 as f64, 0.0 as f64, 0.0 as f64,
      0.0 as f64, 0.0 as f64, 0.0 as f64);
  if (BuildCdfMatches(black, 0.25 as f64, 0.5 as f64, 0.75 as f64,
      1.0 as f64)) {
    Cpp.putchar(80);
  } else {
    Cpp.putchar(70);
  }
  if (BuildCdfMatches(bright, 0.0 as f64, 0.0 as f64, 1.0 as f64,
      1.0 as f64)) {
    Cpp.putchar(80);
  } else {
    Cpp.putchar(70);
  }
  Cpp.putchar(10);
}
