#pragma once
class Servo {
public:
  int position = 0;
  void setPeriodHertz(int) {}
  void attach(int, int, int) {}
  void write(int value) { position = value; }
};
