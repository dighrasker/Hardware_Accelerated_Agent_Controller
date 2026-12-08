# Software baseline (CPU parser + dispatcher)
#
#   make                 native build (host CPU) -- for testing the flow
#   make gem5 GEM5=~/gem5
#                        static AArch64 build with gem5 timing (m5_rpns), for
#                        gem5's ARM CPU models. Needs the AArch64 cross g++
#                        (aarch64-linux-gnu-g++) and gem5's libm5 built with:
#                          cd $GEM5/util/m5 && scons build/arm64/out/m5
#   make metrics         run every trace natively and grade it (host timings!)
#   make metrics-gem5 GEM5=~/gem5     run every trace on gem5 and grade it
CXX      ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Iinclude
SOURCES  := main.cpp trace_loader.cpp token_decoder.cpp tool_call_detector.cpp \
            tool_validator.cpp peripheral_dispatcher.cpp
HEADERS  := $(wildcard *.h)

GEM5 ?= $(HOME)/eecs573/gem5
ARM_CXX ?= g++
CPU_GHZ  ?= 2
CPU_TYPE ?= TimingSimpleCPU
JOBS     ?= 2

TARGET      := controller_test
TARGET_GEM5 := controller_test.arm64.gem5

.PHONY: all gem5 metrics metrics-gem5 clean

all: $(TARGET)

$(TARGET): $(SOURCES) $(HEADERS)
	$(CXX) $(CXXFLAGS) $(SOURCES) -o $@

gem5: $(TARGET_GEM5)

$(TARGET_GEM5): $(SOURCES) $(HEADERS)
	$(ARM_CXX) -std=c++17 -O2 -static \
	  -DHAC_GEM5 -DGEM5_BENCHMARK \
	  -Iinclude -I$(GEM5)/include \
	  $(SOURCES) $(GEM5)/util/m5/build/arm64/out/libm5.a -o $@

metrics: $(TARGET)
	python3 -I run_baseline.py --mode native

metrics-gem5: $(TARGET_GEM5)
	python3 -I run_baseline.py --mode gem5 --gem5 $(GEM5) --cpu-ghz $(CPU_GHZ) \
	  --cpu-type $(CPU_TYPE) -j $(JOBS)

clean:
	rm -f $(TARGET) $(TARGET_GEM5)
