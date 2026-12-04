// Host test: g++ -std=c++17 tests/firmware/test_proximity.cpp -o test-proximity
#include <cassert>
#include "../../proximity_guard.h"

int main() {
  ProximityGuard ir;
  ir.sampleDigital(false, 0);
  ir.sampleDigital(false, 20);
  assert(ir.blocked && !ir.rearm());
  ir.sampleDigital(false, 1999);
  assert(ir.blocked && !ir.rearm());
  ir.sampleDigital(false, 2000);
  assert(!ir.blocked && ir.latched && ir.distanceMm == -1);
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
  ProximityGuard guard;
  assert(!guard.permitsMotion() && !guard.rearm());
  guard.sample(2000, 60); // About 343 mm, clear but not yet stable.
  guard.sample(2000, 120);
  assert(guard.blocked);
  guard.sample(2000, 180);
  assert(!guard.blocked && guard.latched && !guard.permitsMotion());
  assert(guard.rearm() && guard.permitsMotion());
  guard.sample(1300, 240); // 222 mm: preserve clear state in hysteresis band.
  assert(guard.permitsMotion());
  guard.sample(1000, 300); // 171 mm: block on first near sample.
  assert(guard.blocked && guard.latched && !guard.rearm());
  guard.sample(1300, 360);
  assert(guard.blocked);
  guard.sample(2000, 420);
  guard.sample(2000, 480);
  guard.sample(2000, 540);
  assert(!guard.blocked && !guard.permitsMotion()); // No automatic restart.
  assert(guard.rearm());
  guard.tick(691); // Stale sensor is not clearance.
  assert(!guard.valid && !guard.permitsMotion());
  guard.sample(0, 720);
  assert(!guard.valid && guard.distanceMm == -1);
  guard.sample(50000, 780);
  assert(!guard.valid);
  guard.sample(50, 840); // Invalid/too close also inhibits.
  assert(!guard.valid && !guard.rearm());
  guard.sample(2000, 0xFFFFFFF0U);
  guard.tick(20); // Clock wrap is handled by unsigned subtraction.
  assert(guard.valid);
  guard.tick(200);
  assert(!guard.valid);
}
