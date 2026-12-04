#pragma once
#include <stdint.h>

// Logic only: digital infrared presence, clearance delay and motion latch.
class ProximityGuard {
 public:
  bool valid = false;
  bool blocked = true;
  bool latched = true;
  uint32_t sampledAt = 0;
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
    if (presence) {
      blocked = latched = true;
      digitalClearing = false;
    } else if (blocked) {
      if (!digitalClearing) {
        digitalClearSince = nowMs;
        digitalClearing = true;
      }
      if (clearRemainingMs(nowMs) == 0) blocked = false;
    }
  }

  void tick(uint32_t nowMs) {
    if (!valid || static_cast<uint32_t>(nowMs - sampledAt) > 150) {
      valid = false;
      blocked = latched = true;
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
