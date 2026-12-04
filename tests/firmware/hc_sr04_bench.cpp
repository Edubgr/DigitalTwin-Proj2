// BENCH ONLY: no motion protocol, no gripper PWM, motor enables held low.
// pulseIn/delays are intentionally isolated from production control code.
#include <Arduino.h>

void setup() {
  const int disabled[] = {23, 22, 19, 18, 25, 26, 17, 16, 27};
  for (int pin : disabled) { pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
  pinMode(13, OUTPUT);
  digitalWrite(13, LOW);
  pinMode(14, INPUT);
  Serial.begin(115200);
  Serial.println("ULTRABENCH1,TRIG13,ECHO14,MOTORS_DISABLED");
}

void loop() {
  digitalWrite(13, LOW);
  delayMicroseconds(3);
  digitalWrite(13, HIGH);
  delayMicroseconds(10);
  digitalWrite(13, LOW);
  const unsigned long width = pulseIn(14, HIGH, 26000);
  Serial.printf("ULTRABENCH1,%lu,%lu,%d\n", millis(), width, digitalRead(14));
  delay(60);
}
