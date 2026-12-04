// BENCH ONLY: digital sensor capture; no motion commands or gripper PWM.
#include <Arduino.h>

void setup() {
  const int disabled[] = {23, 22, 19, 18, 25, 26, 17, 16, 27, 13};
  for (int pin : disabled) { pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
  pinMode(14, INPUT);
  Serial.begin(115200);
}

void loop() {
  Serial.printf("IRBENCH1,%lu,%d\n", millis(), digitalRead(14));
  delay(50);
}
