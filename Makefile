.PHONY: run test check install

MANAGE = python inuinouta/manage.py

install:
	pip install -r requirements.txt

run:
	$(MANAGE) runserver

test:
	$(MANAGE) test

check:
	$(MANAGE) check
	$(MANAGE) migrate --check
