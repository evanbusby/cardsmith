PY ?= python

.PHONY: install test demo serve clean

install:
	$(PY) -m pip install -r requirements.txt

test:
	$(PY) -m unittest discover -s tests -t .

# Offline demo: build the sample deck with the replay provider and open the stats.
demo:
	$(PY) -m recall build examples/sample_source.txt --provider replay
	$(PY) -m recall stats

serve:
	$(PY) -m recall serve

clean:
	rm -rf .recall
