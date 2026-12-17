.PHONY: start test doctor sync packs status

PY := $(shell [ -x /home/hunter/.venvs/diffusion/bin/python ] && echo /home/hunter/.venvs/diffusion/bin/python || command -v python3.12 || command -v python3)

start:
	bash start.sh

test:
	$(PY) -m unittest discover -s tests -p "test_*.py" -v

doctor:
	hermes plugins doctor ./hermes-plugin/littlebit-runtime --ci

sync:
	$(PY) reflex/hotload.py sync

status:
	curl -sf http://127.0.0.1:11437/api/status | $(PY) -m json.tool
