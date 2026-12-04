// Host test: g++ -std=c++17 tests/firmware/test_proximity.cpp -o test-proximity
#include <cassert>
#include "../../proximity_guard.h"

int main() {
  ProximityGuard ir;
  assert(!ir.valid && ir.blocked && ir.latched && !ir.rearm() && !ir.permitsMotion());
  ir.sampleDigital(false, 0);
  ir.sampleDigital(false, 20);
  assert(ir.blocked && !ir.rearm());
  ir.sampleDigital(false, 1999);
  assert(ir.blocked && !ir.rearm());
  ir.sampleDigital(false, 2000);
  assert(!ir.blocked && ir.latched);
  assert(ir.rearm() && ir.permitsMotion());
  ir.sampleDigital(true, 2001);
  assert(ir.blocked && ir.latched && !ir.permitsMotion());
  ir.sampleDigital(false, 2020);
  ir.sampleDigital(true, 3000); // A new obstacle restarts the entire delay.
  ir.sampleDigital(false, 3020);
  ir.sampleDigital(false, 5019);
  assert(ir.blocked && ir.clearRemainingMs(5019) == 1);
  ir.sampleDigital(false, 5020);
  assert(!ir.blocked && !ir.permitsMotion());
  assert(ir.rearm());
  ir.tick(5171);
  assert(!ir.valid && ir.latched && !ir.permitsMotion());
  ir.sampleDigital(false, 5200);
  assert(ir.blocked && ir.clearRemainingMs(5200) == 2000);
  ProximityGuard wrap;
  wrap.sampleDigital(false, 0xFFFFFF00U);
  wrap.sampleDigital(false, 1743);
  assert(wrap.blocked);
  wrap.sampleDigital(false, 1744);
  assert(!wrap.blocked && wrap.latched);
}
