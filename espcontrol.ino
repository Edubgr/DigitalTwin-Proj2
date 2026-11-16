#include <ESP32Servo.h>
#include <esp_arduino_version.h>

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
  if (sscanf(line, "CMD2,%lu,%d,%d,%d%n", &id, &a, &b, &c, &consumed) == 4 && line[consumed] == '\0') {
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
    if (!armed || millis() - lastCommand > COMMAND_TIMEOUT_MS) return;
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
  servo.setPeriodHertz(50);
  servo.attach(SERVO_PIN, 500, 2500);
  servo.write(GRIPPER_OPEN_DEG);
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
  stopMotors();
  Serial.printf("READY,DT2,1.1,%s\n", ESP.getSketchMD5().c_str());
  Serial.println("SERVO,0");
}

void loop() {
  if (armed && millis() - lastCommand > COMMAND_TIMEOUT_MS) stopMotors();
  readCommands();
  for (int i = 0; i < 3; i++) setMotor(i, commands[i]);
  if (millis() - lastFeedback >= 10) {
    lastFeedback = millis();
    Serial.printf("FB2,%lu,%lu,%d,%d,%d,%lu,%d,%d,%d,%d\n",
      static_cast<unsigned long>(++sequence), lastFeedback,
      analogRead(POT[0]), analogRead(POT[1]), analogRead(POT[2]),
      static_cast<unsigned long>(commandId), applied[0], applied[1], applied[2], 0);
  }
}
