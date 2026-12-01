
CXX = g++
CXXFLAGS = -std=c++17 -O2 -Wall -Wextra -Iinclude

TARGET = controller_test

SOURCES = main.cpp \
          trace_loader.cpp \
          token_decoder.cpp \
          tool_call_detector.cpp \
          tool_validator.cpp \
          peripheral_dispatcher.cpp

all:
	$(CXX) $(CXXFLAGS) $(SOURCES) -o $(TARGET)

clean:
	rm -f $(TARGET)
