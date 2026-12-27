// Experimental Carbon translation of the small validation loop in
// include/sample_budget.hpp. This fixed-size smoke test intentionally avoids
// replacing the renderer's production C++ reader or its file I/O.

import Cpp library "<cstdio>";

fn ValidateBudget(values: array(u8, 4), mean: i32) -> bool {
  var total: i32 = 0;
  for (n: u8 in values) {
    if (n == 0) {
      return false;
    }
    total += n as i32;
  }
  return total == mean * 4;
}

fn PrintPass(passed: bool) {
  if (passed) {
    Cpp.putchar(80);
  } else {
    Cpp.putchar(70);
  }
}

fn Run() {
  let valid: array(u8, 4) = (1 as u8, 2 as u8, 3 as u8, 2 as u8);
  let zero: array(u8, 4) = (1 as u8, 0 as u8, 3 as u8, 4 as u8);

  PrintPass(ValidateBudget(valid, 2));
  PrintPass(not ValidateBudget(zero, 2));
  PrintPass(not ValidateBudget(valid, 3));
  Cpp.putchar(10);
}
