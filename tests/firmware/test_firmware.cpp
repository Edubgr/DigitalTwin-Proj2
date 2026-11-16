// Execute the actual sketch against deterministic GPIO/serial/clock stubs.
#include <algorithm>
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <deque>
#include <iostream>
#include <string>

constexpr int LOW = 0, HIGH = 1, OUTPUT = 2;
unsigned long clockMs = 0;
unsigned long millis() { return clockMs; }
template <typename T> T constrain(T value, T minimum, T maximum) { return std::max(minimum, std::min(maximum, value)); }
void digitalWrite(int, int) {}
void pinMode(int, int) {}
void ledcWrite(int, int) {}
void ledcSetup(int, int, int) {}
void ledcAttachPin(int, int) {}
void ledcAttach(int, int, int) {}
void analogReadResolution(int) {}
int analogRead(int) { return 2048; }

struct SerialStub {
  std::deque<char> input;
  std::string output;
  void begin(int) {}
  int available() { return static_cast<int>(input.size()); }
  char read() { char value = input.front(); input.pop_front(); return value; }
  void feed(const std::string& value) { input.insert(input.end(), value.begin(), value.end()); }
  void println(const char* value) { output += std::string(value) + "\n"; }
  void printf(const char* format, ...) {
    char buffer[256]; va_list arguments; va_start(arguments, format);
    vsnprintf(buffer, sizeof(buffer), format, arguments); va_end(arguments); output += buffer;
  }
} Serial;
struct EspStub { std::string getSketchMD5() { return "firmware-test-hash"; } } ESP;

#include "../../espcontrol.ino"

int main() {
  setup();
  assert(applied[0] == 0 && !armed);
  assert(!servoState && servo.position == 140);
  Serial.feed("SERVO,1\n"); loop();
  assert(!servoState && servo.position == 140); // RUN is required.
  Serial.feed("CMD2,1,10,-255,0\n"); loop();
  assert(armed && commandId == 1 && applied[0] == 60 && applied[1] == -255);
  clockMs = 10; loop();
  assert(Serial.output.find("FB2,1,10,2048,2048,2048,1,60,-255,0,0") != std::string::npos);
  Serial.feed("SERVO,1\n"); loop();
  assert(servoState && servo.position == 65);
  Serial.feed("SERVO,0\n"); loop();
  assert(!servoState && servo.position == 140);
  Serial.feed("SERVO,1\n"); loop();
  clockMs = 251; loop();
  assert(!armed && applied[0] == 0 && applied[1] == 0);
  Serial.feed("SERVO,0\n"); loop();
  assert(servoState && servo.position == 65); // A stopped board holds its last position.
  Serial.feed("CMD2,2,255,255,255\n"); loop();
  assert(armed && applied[0] == 255); // Valid commands recover without a reset.
  Serial.feed("CMD2,3,0,0,0\n"); loop();
  assert(armed && applied[0] == 0);
  Serial.feed("CMD2,4,100,0,0garbage\n"); loop();
  assert(commandId == 3 && applied[0] == 0);
  Serial.feed("CMD2,4,100,0,0\n"); loop();
  assert(applied[0] == 100);
  Serial.feed("CMD2,5,255,"); loop();
  clockMs += 51; loop();
  assert(!armed && applied[0] == 0);
  Serial.feed("STOP\n"); loop();
  assert(!armed && applied[0] == 0);
  Serial.feed("CMD2,6,120,0,0\n"); loop();
  clockMs += 251; loop();
  assert(!armed && applied[0] == 0);
  std::cout << "PASS: watchdog, partial frames, strict parser, actual PWM and servo gating\n";
}
