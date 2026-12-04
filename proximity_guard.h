#pragma once
#include <stdint.h>

// Logic only: the sketch captures ECHO edges without blocking the control loop.
class ProximityGuard {
 public:
  bool valid = false;
  bool blocked = true;
  bool latched = true;
  int distanceMm = -1;
  uint32_t sampledAt = 0;
  unsigned clearSamples = 0;
  bool digitalClearing = false;
  uint32_t digitalClearSince = 0;

  uint32_t clearRemainingMs(uint32_t nowMs) const {
    if (!blocked) return 0;
    if (!digitalClearing) return 2000;
    const uint32_t elapsed = static_cast<uint32_t>(nowMs - digitalClearSince);
    return elapsed >= 2000 ? 0 : 2000 - elapsed;
  }

  void sampleDigital(bool presence, uint32_t nowMs) {
    sampledAt = nowMs;
    valid = true;
    distanceMm = -1; // Digital presence sensor does not measure distance.
    if (presence) {
      blocked = latched = true;
      clearSamples = 0;
      digitalClearing = false;
    } else if (blocked) {
      if (!digitalClearing) {
        digitalClearSince = nowMs;
        digitalClearing = true;
      }
      if (clearRemainingMs(nowMs) == 0) blocked = false;
    }
  }

  void sample(uint32_t pulseUs, uint32_t nowMs) {
    sampledAt = nowMs;
    valid = pulseUs >= 116 && pulseUs <= 25000;
    distanceMm = valid ? static_cast<int>(pulseUs * 343UL / 2000UL) : -1;
    if (!valid || distanceMm <= 200) {
      blocked = latched = true;
      clearSamples = 0;
      digitalClearing = false;
    } else if (blocked) {
      clearSamples = distanceMm >= 250 ? clearSamples + 1 : 0;
      if (clearSamples >= 3) blocked = false;
    }
  }

  void tick(uint32_t nowMs) {
    if (!valid || static_cast<uint32_t>(nowMs - sampledAt) > 150) {
      valid = false;
      blocked = latched = true;
      distanceMm = -1;
      clearSamples = 0;
      digitalClearing = false;
    }
  }

  bool rearm() {
    if (!valid || blocked) return false;
    latched = false;
    return true;
  }

  bool permitsMotion() const { return valid && !blocked && !latched; }
};
