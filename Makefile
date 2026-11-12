CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -lm -O2
CPPFLAGS += -Isrc/app/include -MMD -MP

# Detect Raylib using pkg-config, with fallback flags for Linux
RAYLIB_CFLAGS := $(shell pkg-config --cflags raylib 2>/dev/null)
RAYLIB_LIBS := -lraylib -lGL -lm -lpthread -ldl -lrt -lX11

CFLAGS += $(RAYLIB_CFLAGS)
LDLIBS += $(RAYLIB_LIBS)

BIN_DIR := bin
BUILD_DIR := src/app/build
SRC_DIR := src/app

SRCS := $(wildcard $(SRC_DIR)/*.c)
SRCS := $(filter-out $(SRC_DIR)/test_%.c, $(SRCS))  # exclude any test_*.c
OBJS := $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/%.o,$(SRCS))
DEPS := $(OBJS:.o=.d)

TARGET := $(BIN_DIR)/app

.PHONY: all run clean debug

all: $(TARGET)

$(TARGET): $(OBJS) | $(BIN_DIR)
	$(CC) $(OBJS) -o $@ $(LDLIBS)

$(BUILD_DIR)/%.o: $(SRC_DIR)/%.c | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BIN_DIR) $(BUILD_DIR):
	mkdir -p $@

# Execution target: builds binary and starts Python engine
run: $(TARGET)
	uv run dm4llm

debug: CFLAGS += -g -DDEBUG -O0
debug: $(TARGET)

demo: $(TARGET)
	PYTHONBREAKPOINT=0 uv run dm4llm -s data/scenario/hide_and_seek.json

clean:
	rm -rf $(BUILD_DIR) $(BIN_DIR)

-include $(DEPS)