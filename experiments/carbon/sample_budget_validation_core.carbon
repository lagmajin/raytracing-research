// Fixed-size compilation probe for a fragment of include/sample_budget.hpp.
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
