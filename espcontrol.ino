#include <ESP32Servo.h>
#include <esp_arduino_version.h>
#include "proximity_guard.h"

// Opt in only after installing the HC-SR04 with a safe 3.3 V ECHO interface.
#ifndef ULTRASONIC_ENABLED
#define ULTRASONIC_ENABLED 0
#endif
#ifndef PROX_DIAGNOSTICS
#define PROX_DIAGNOSTICS 0
#endif
#ifndef INFRARED_ENABLED
#define INFRARED_ENABLED 0
#endif
#if ULTRASONIC_ENABLED && INFRARED_ENABLED
#error Select only one proximity sensor
#endif
#define PROXIMITY_ENABLED (ULTRASONIC_ENABLED || INFRARED_ENABLED)

#if INFRARED_ENABLED
const int IR_PIN = 14;
ProximityGuard proximity;
bool gripperAttached = false;
uint32_t lastIrSample = 0;
bool irSampled = false;
void updateProximity() {
  const uint32_t now = millis();
  proximity.tick(now);
  // Assert presence every loop; require 2 continuous seconds clear to release.
  if (digitalRead(IR_PIN) == LOW) {
    proximity.sampleDigital(true, now);
    lastIrSample = now;
    irSampled = true;
  } else if (!irSampled || static_cast<uint32_t>(now - lastIrSample) >= 20) {
    proximity.sampleDigital(false, now);
    lastIrSample = now;
    irSampled = true;
  }
}
#endif

#if ULTRASONIC_ENABLED
const int TRIG_PIN = 13;
const int ECHO_PIN = 14;
ProximityGuard proximity;
portMUX_TYPE echoMux = portMUX_INITIALIZER_UNLOCKED;
volatile uint32_t echoRiseUs = 0, echoWidthUs = 0;
volatile bool echoRisen = false, echoReady = false, echoListening = false;
uint32_t pingStartedUs = 0, lastPingUs = 0;
bool triggerHigh = false, awaitingEcho = false, pingStarted = false;
bool gripperAttached = false;
#if PROX_DIAGNOSTICS
volatile uint32_t debugRises = 0, debugFalls = 0, debugRiseUs = 0, debugPulseUs = 0;
volatile bool debugHasRise = false;
uint32_t debugPings = 0, debugTimeouts = 0, debugMaxTriggerUs = 0, debugReportedAt = 0;
#endif

void IRAM_ATTR echoEdge() {
  const uint32_t now = micros();
  const bool high = digitalRead(ECHO_PIN) == HIGH;
  portENTER_CRITICAL_ISR(&echoMux);
#if PROX_DIAGNOSTICS
  if (high) { ++debugRises; debugRiseUs = now; debugHasRise = true; }
  else { ++debugFalls; if (debugHasRise) debugPulseUs = static_cast<uint32_t>(now - debugRiseUs); debugHasRise = false; }
#endif
  if (echoListening) {
    if (high) { echoRiseUs = now; echoRisen = true; }
    else if (echoRisen) {
      echoWidthUs = static_cast<uint32_t>(now - echoRiseUs);
      echoReady = true;
      echoRisen = echoListening = false;
    }
  }
  portEXIT_CRITICAL_ISR(&echoMux);
}

void updateProximity() {
  const uint32_t now = micros();
  if (triggerHigh && static_cast<uint32_t>(now - pingStartedUs) >= 10) {
#if PROX_DIAGNOSTICS
    if (static_cast<uint32_t>(now - pingStartedUs) > debugMaxTriggerUs) debugMaxTriggerUs = static_cast<uint32_t>(now - pingStartedUs);
#endif
    digitalWrite(TRIG_PIN, LOW);
    triggerHigh = false;
  }
  bool ready;
  uint32_t width;
  portENTER_CRITICAL(&echoMux);
  ready = echoReady;
  width = echoWidthUs;
  echoReady = false;
  portEXIT_CRITICAL(&echoMux);
  if (awaitingEcho && ready) {
    proximity.sample(width, millis());
    awaitingEcho = false;
  } else if (awaitingEcho && static_cast<uint32_t>(now - pingStartedUs) > 26000) {
#if PROX_DIAGNOSTICS
    ++debugTimeouts;
#endif
    portENTER_CRITICAL(&echoMux);
    echoListening = echoRisen = false;
    portEXIT_CRITICAL(&echoMux);
    proximity.sample(0, millis()); // No echo is unknown, not proof of clearance.
    awaitingEcho = false;
  }
  proximity.tick(millis());
  if (!awaitingEcho && (!pingStarted || static_cast<uint32_t>(now - lastPingUs) >= 60000)) {
    portENTER_CRITICAL(&echoMux);
    echoReady = echoRisen = false;
    echoListening = true;
    portEXIT_CRITICAL(&echoMux);
    pingStarted = awaitingEcho = triggerHigh = true;
    lastPingUs = pingStartedUs = now;
    digitalWrite(TRIG_PIN, HIGH);
#if PROX_DIAGNOSTICS
    ++debugPings;
#endif
  }
#if PROX_DIAGNOSTICS
  if (static_cast<uint32_t>(millis() - debugReportedAt) >= 1000) {
    debugReportedAt = millis();
    portENTER_CRITICAL(&echoMux);
    const uint32_t rises = debugRises, falls = debugFalls, pulse = debugPulseUs;
    portEXIT_CRITICAL(&echoMux);
    Serial.printf("PROXD1,%lu,%lu,%lu,%lu,%lu,%lu,%d\n",
      static_cast<unsigned long>(debugPings), static_cast<unsigned long>(rises),
      static_cast<unsigned long>(falls), static_cast<unsigned long>(debugTimeouts),
      static_cast<unsigned long>(pulse), static_cast<unsigned long>(debugMaxTriggerUs), digitalRead(ECHO_PIN));
  }
#endif
}
#endif

bool proximityPermitsMotion() {
#if PROXIMITY_ENABLED
  return proximity.permitsMotion();
#else
  return true;
#endif
}

Servo servo;
const int SERVO_PIN = 21;
const int GRIPPER_CLOSED_DEG = 65;
const int GRIPPER_OPEN_DEG = 140;
const int IN1[] = {23, 19, 25};
const int IN2[] = {22, 18, 26};
const int EN[]  = {17, 16, 27};
const int POT[] = {32, 35, 34};
const int PWM_MIN = 60;
const unsigned long COMMAND_TIMEOUT_MS = 250;
const unsigned long FRAME_TIMEOUT_MS = 50;

int commands[] = {0, 0, 0};
int applied[] = {0, 0, 0};
bool servoState = false;
bool armed = false;
unsigned long lastCommand = 0;
unsigned long lastFeedback = 0;
unsigned long frameStarted = 0;
uint32_t commandId = 0;
uint32_t sequence = 0;
char frame[96];
size_t frameLength = 0;

void writePWM(int motor, int value) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(EN[motor], value);
#else
  ledcWrite(motor + 4, value);
#endif
}

void setMotor(int motor, int value) {
  value = constrain(value, -255, 255);
  if (!value) {
    digitalWrite(IN1[motor], LOW);
    digitalWrite(IN2[motor], LOW);
    writePWM(motor, 0);
    applied[motor] = 0;
    return;
  }
  int pwm = constrain(abs(value), PWM_MIN, 255);
  digitalWrite(IN1[motor], value > 0 ? HIGH : LOW);
  digitalWrite(IN2[motor], value < 0 ? HIGH : LOW);
  writePWM(motor, pwm);
  applied[motor] = value > 0 ? pwm : -pwm;
}

void stopMotors() {
  armed = false;
  for (int i = 0; i < 3; i++) {
    commands[i] = 0;
    setMotor(i, 0);
  }
}

void processFrame(const char* line) {
  unsigned long id;
  int a, b, c, consumed = 0;
#if PROXIMITY_ENABLED
  if (strcmp(line, "REARM") == 0) {
    // Clear only the proximity latch, never start motion or restore old PWM.
    stopMotors();
    proximity.rearm();
    return;
  }
#endif
  if (sscanf(line, "CMD2,%lu,%d,%d,%d%n", &id, &a, &b, &c, &consumed) == 4 && line[consumed] == '\0') {
    if (!proximityPermitsMotion()) { stopMotors(); return; }
    commands[0] = constrain(a, -255, 255);
    commands[1] = constrain(b, -255, 255);
    commands[2] = constrain(c, -255, 255);
    commandId = static_cast<uint32_t>(id);
    lastCommand = millis();
    armed = true;
    return;
  }
  consumed = 0;
  if (sscanf(line, "SERVO,%d%n", &a, &consumed) == 1 && line[consumed] == '\0' && (a == 0 || a == 1)) {
    if (!proximityPermitsMotion() || !armed || millis() - lastCommand > COMMAND_TIMEOUT_MS) return;
#if PROXIMITY_ENABLED
    if (!gripperAttached) {
      servo.setPeriodHertz(50);
      servo.attach(SERVO_PIN, 500, 2500);
      gripperAttached = true;
    }
#endif
    servoState = a == 1;
    servo.write(servoState ? GRIPPER_CLOSED_DEG : GRIPPER_OPEN_DEG);
    Serial.println(servoState ? "SERVO,1" : "SERVO,0");
    return;
  }
  if (strcmp(line, "STOP") == 0) stopMotors();
}

void readCommands() {
  if (frameLength && millis() - frameStarted > FRAME_TIMEOUT_MS) {
    frameLength = 0;
    stopMotors();
  }
  // Bound work per iteration; watchdog/feedback always get CPU time.
  for (int budget = 0; budget < 128 && Serial.available(); budget++) {
    char value = Serial.read();
    if (value == '\r') continue;
    if (!frameLength) frameStarted = millis();
    if (value == '\n') {
      frame[frameLength] = '\0';
      processFrame(frame);
      frameLength = 0;
    } else if (frameLength + 1 < sizeof(frame)) {
      frame[frameLength++] = value;
    } else {
      frameLength = 0;
      stopMotors();
    }
  }
}

void setup() {
  Serial.begin(115200);
#if !PROXIMITY_ENABLED
  servo.setPeriodHertz(50);
  servo.attach(SERVO_PIN, 500, 2500);
  servo.write(GRIPPER_OPEN_DEG);
#endif
  for (int i = 0; i < 3; i++) {
    pinMode(IN1[i], OUTPUT);
    pinMode(IN2[i], OUTPUT);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcAttach(EN[i], 1000, 8);
#else
    ledcSetup(i + 4, 1000, 8);
    ledcAttachPin(EN[i], i + 4);
#endif
  }
  analogReadResolution(12);
#if INFRARED_ENABLED
  // Pull-down makes a disconnected OUT inhibit motion; not a wire-fault diagnosis.
  pinMode(IR_PIN, INPUT_PULLDOWN);
#endif
#if ULTRASONIC_ENABLED
  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT);
  attachInterrupt(digitalPinToInterrupt(ECHO_PIN), echoEdge, CHANGE);
#endif
  stopMotors();
  Serial.printf("READY,DT2,1.2,%s\n", ESP.getSketchMD5().c_str());
#if !PROXIMITY_ENABLED
  Serial.println("SERVO,0");
#endif
}

void loop() {
#if PROXIMITY_ENABLED
  updateProximity();
  if (!proximityPermitsMotion()) stopMotors();
#endif
  if (armed && millis() - lastCommand > COMMAND_TIMEOUT_MS) stopMotors();
  readCommands();
  for (int i = 0; i < 3; i++) setMotor(i, commands[i]);
  if (millis() - lastFeedback >= 10) {
    lastFeedback = millis();
    Serial.printf("FB2,%lu,%lu,%d,%d,%d,%lu,%d,%d,%d,%d\n",
      static_cast<unsigned long>(++sequence), lastFeedback,
      analogRead(POT[0]), analogRead(POT[1]), analogRead(POT[2]),
       static_cast<unsigned long>(commandId), applied[0], applied[1], applied[2], 0);
#if PROXIMITY_ENABLED
    // Additive telemetry: FB2 remains unchanged. State 0=unknown,1=clear,2=presence.
#if INFRARED_ENABLED
    Serial.printf("IR1,%d,%d,-1,%lu,%lu\n", proximity.valid ? (proximity.blocked ? 2 : 1) : 0,
      proximity.latched ? 1 : 0, static_cast<unsigned long>(millis() - proximity.sampledAt),
      static_cast<unsigned long>(proximity.clearRemainingMs(millis())));
#else
    Serial.printf("PROX1,%d,%d,%d,%lu\n", proximity.valid ? (proximity.blocked ? 2 : 1) : 0,
      proximity.latched ? 1 : 0, proximity.distanceMm,
       static_cast<unsigned long>(millis() - proximity.sampledAt));
#endif
#endif
  }
}
