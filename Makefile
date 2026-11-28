IMAGE := eptakode-perl-extractor

.PHONY: docker-build docker-shell docker-extract-dir docker-extract-file extract-image extract-test

docker-build:
	docker build -t $(IMAGE) .

docker-shell:
	docker run --rm -it --entrypoint /bin/bash -v ${PWD}:/extractor $(IMAGE)

docker-extract-dir:
	docker run --rm \
		-v ${PWD}:/extractor \
		$(IMAGE) \
		/extractor/ppi_to_json.pl --input $(DIR) --output /extractor/output

docker-extract-file:
	docker run --rm \
		-v ${PWD}:/extractor \
		$(IMAGE) \
		/extractor/ppi_to_json.pl --input $(FILE) --output /extractor/output

# ---- agent-friendly Docker extraction (host needs only docker) ----
# make extract-image                                   (once; Perl + PPI + the CLI)
# make extract-detect PROJECT=/path/to/perl/project PACK=/path/to/out
# make extract-init   PROJECT=... PACK=...             (writes PACK/eptakode-extract.toml)
# make extract-run    PROJECT=... PACK=...             (extract + verify; last stdout line is a JSON verdict)
# make extract-verify PROJECT=... PACK=...
PERL_VERSION ?= 5.40
EXTRACT_IMAGE ?= eptakode-extract-perl:perl$(PERL_VERSION)

extract-image:
	docker build -f docker/Dockerfile --build-arg PERL_VERSION=$(PERL_VERSION) -t $(EXTRACT_IMAGE) .

extract-test:
	cd extract && python3 -m unittest discover -s tests

extract-%:
	@test -n "$(PROJECT)" -a -n "$(PACK)" || { echo "usage: make extract-$* PROJECT=/path/to/perl/project PACK=/path/for/output   (both are real folders you choose; see AGENTS.md)"; exit 4; }
	@PERL_VERSION=$(PERL_VERSION) EPTAKODE_IMAGE=$(EXTRACT_IMAGE) docker/extract.sh $* "$(PROJECT)" "$(PACK)" $(ARGS)
