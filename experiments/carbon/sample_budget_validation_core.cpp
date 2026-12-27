// Semantically matched C++ fragment for the Carbon compile-time probe.
bool ValidateBudget(const unsigned char values[4], int mean) {
  int total = 0;
  for (int i = 0; i < 4; ++i) {
    const unsigned char value = values[i];
    if (value == 0) {
      return false;
    }
    total += value;
  }
  return total == mean * 4;
}
