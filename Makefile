# A LittleBit Of Hermes — install and task entry points.
#
#   make setup     create .venv and confirm the interpreter is new enough
#   make doctor    print exactly what is present and what is missing
#   make model     download Qwen3-0.6B Q4_K_M (378 MiB) and verify its SHA-256
#   make runtime   build llama-server from runtime/ with Vulkan
#   make start     boot Mission Control + local OpenAI API
#   make demo      watch the gate refuse, then watch a trained skill execute
#   make test      run the test suite (stdlib only, no GPU needed)
#   make ci        everything a stranger's first clone is judged on
#
# Override the interpreter with: make PYTHON=/path/to/python test

SHELL := /bin/bash
ROOT  := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
VENV  := $(ROOT)/.venv
PYTHON ?= $(shell [ -x "$(VENV)/bin/python" ] && echo "$(VENV)/bin/python" || command -v python3.12 || command -v python3.11 || command -v python3)
# Parallel compile jobs: the heaviest translation units peak at 1.87 GiB
# (mul_mm.comp.cpp) and 1.02 GiB (ggml-vulkan.cpp); all five heaviest overlapping
# is ~3.4 GiB. Cap concurrency by installed memory as well as core count.
# Captured with /usr/bin/time -v in
# scripts/bench/captures/runtime-build-peak-rss-3060ti.txt.
JOBS ?= $(shell n=$$(nproc 2>/dev/null || echo 4); \
          m=$$(awk '/MemTotal/{printf "%d", $$2/1048576}' /proc/meminfo 2>/dev/null || echo 8); \
          c=$$((m/3)); [ $$c -lt 2 ] && c=2; \
          if [ $$n -lt $$c ]; then echo $$n; else echo $$c; fi)
DIST  := $(ROOT)/dist/linux-x86_64

# Vulkan offload needs the shaderc compiler (glslc). It is not installed by
# default on most distros; the Android NDK ships a working one.
GLSLC ?= $(shell command -v glslc 2>/dev/null || ls -1 $$HOME/Android/Sdk/ndk/*/shader-tools/linux-x86_64/glslc 2>/dev/null | tail -1)
BACKEND := $(if $(GLSLC),vk,cpu)
BUILD := $(ROOT)/runtime/build-linux-$(BACKEND)

# ggml-vulkan needs SPIRV-Headers' CMake config. Most distros do not ship it,
# so it is fetched and installed locally, never system-wide.
SPIRV_SRC    := $(ROOT)/runtime/third_party/SPIRV-Headers
SPIRV_PREFIX := $(ROOT)/runtime/third_party/spirv-prefix
SPIRV_REV    := 7944ae8
SPIRV_DIR    := $(SPIRV_PREFIX)/share/cmake/SPIRV-Headers

.PHONY: help setup doctor model runtime runtime-vulkan runtime-cpu spirv-headers start ui test ci packs demo clean

help:
	@sed -n '2,15p' $(MAKEFILE_LIST) | sed 's/^# \{0,1\}//'

setup:
	@$(PYTHON) -c 'import sys; assert sys.version_info >= (3,10), f"need Python 3.10+, found {sys.version.split()[0]}"' \
		|| { echo "Python 3.10+ required."; exit 1; }
	@[ -d "$(VENV)" ] || $(PYTHON) -m venv "$(VENV)"
	@echo "core runtime needs zero third-party packages; $(VENV)/bin/python is ready."
	@echo "optional GPU training stack: $(VENV)/bin/pip install -r requirements-train.txt"
	@$(PYTHON) $(ROOT)/scripts/doctor.py || echo ""
	@echo "setup complete. next: make model, make runtime, then make start."

doctor:
	@$(PYTHON) $(ROOT)/scripts/doctor.py

model:
	@bash $(ROOT)/scripts/get-model.sh

spirv-headers:
	@if [ -d "$(SPIRV_DIR)" ]; then echo "SPIRV-Headers already installed at $(SPIRV_PREFIX)"; exit 0; fi; \
	[ -d "$(SPIRV_SRC)/.git" ] || git clone --quiet https://github.com/KhronosGroup/SPIRV-Headers "$(SPIRV_SRC)"; \
	git -C "$(SPIRV_SRC)" checkout --quiet $(SPIRV_REV); \
	cmake -S "$(SPIRV_SRC)" -B "$(ROOT)/runtime/third_party/SPIRV-Headers-build" -DCMAKE_INSTALL_PREFIX="$(SPIRV_PREFIX)" -DSPIRV_HEADERS_SKIP_EXAMPLES=ON >/dev/null; \
	cmake --install "$(ROOT)/runtime/third_party/SPIRV-Headers-build" >/dev/null; \
	echo "installed SPIRV-Headers $(SPIRV_REV) into $(SPIRV_PREFIX)"

runtime: $(if $(filter vk,$(BACKEND)),spirv-headers)
	@command -v cmake >/dev/null || { echo "cmake required (apt install cmake)"; exit 1; }
	@command -v git   >/dev/null || { echo "git required (apt install git)"; exit 1; }
ifeq ($(BACKEND),cpu)
	@echo "glslc not found — building CPU-only. For GPU offload: apt install glslc, then make runtime-vulkan"
	cmake -S $(ROOT)/runtime -B $(BUILD) -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=OFF
else
	@echo "glslc: $(GLSLC)"
	cmake -S $(ROOT)/runtime -B $(BUILD) -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON \
		-DVulkan_GLSLC_EXECUTABLE=$(GLSLC) \
		-DCMAKE_PREFIX_PATH=$(SPIRV_PREFIX) -DSPIRV-Headers_DIR=$(SPIRV_DIR) \
		-DCMAKE_CXX_FLAGS="-I$(SPIRV_PREFIX)/include" -DCMAKE_C_FLAGS="-I$(SPIRV_PREFIX)/include"
endif
	cmake --build $(BUILD) --target llama-server llama-quantize -j $(JOBS)
	@mkdir -p $(DIST)
	@for b in llama-server llama-quantize; do \
	  cp "$(BUILD)/bin/$$b" "$(DIST)/.$$b.new"; \
	  chmod 755 "$(DIST)/.$$b.new"; \
	  mv -f "$(DIST)/.$$b.new" "$(DIST)/$$b"; \
	done
	@echo "installed: $(DIST)/llama-server ($(BACKEND))"

runtime-vulkan:
	@[ -n "$(GLSLC)" ] || { echo "glslc not found. Install it: apt install glslc   (or set GLSLC=/path/to/glslc)"; exit 1; }
	@$(MAKE) --no-print-directory runtime BACKEND=vk GLSLC="$(GLSLC)" BUILD="$(ROOT)/runtime/build-linux-vk"

runtime-cpu:
	@$(MAKE) --no-print-directory runtime BACKEND=cpu BUILD="$(ROOT)/runtime/build-linux-cpu"

start:
	@bash $(ROOT)/start.sh

ui:
	@bash $(ROOT)/start.sh --ui-only

demo:
	@$(PYTHON) $(ROOT)/scripts/demo.py

test:
	@$(PYTHON) -m unittest discover -s $(ROOT)/tests -p "test_*.py" -v

packs:
	@$(PYTHON) -c "import glob, json; [json.load(open(p)) for p in glob.glob('$(ROOT)/packs/*.json')]; print('all packs valid JSON')"

ci: test packs
	@$(PYTHON) -m compileall -q $(ROOT)/hub $(ROOT)/littlebit3 $(ROOT)/reflex $(ROOT)/hermes-plugin $(ROOT)/packs $(ROOT)/tests $(ROOT)/scripts
	@$(PYTHON) $(ROOT)/scripts/fold_wordcount.py --max 370
	@$(PYTHON) $(ROOT)/scripts/bench/extract_benchmarks.py --check-ledger
	@echo "ci: compile + tests + packs + fold + ledger labels OK"

clean:
	rm -rf $(VENV) $(BUILD) $(ROOT)/__pycache__
