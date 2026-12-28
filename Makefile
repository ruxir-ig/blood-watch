BLOOD ?= blood
PYTHON ?= python3
export BLOOD_JOBS ?= 2

.PHONY: build test clean

build:
	$(BLOOD) build blood_watch.main --release -o blood-watch

test: build
	$(BLOOD) test
	$(PYTHON) -B -m unittest discover -s tests

clean:
	rm -f blood-watch
